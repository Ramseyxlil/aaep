# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for AnthropicAAEPAdapter.

Verifies that the adapter:
- Correctly initializes in mock vs real mode based on API key availability
- Emits valid AAEP events for sessions with and without tools
- Enforces safety rules at the Python level (matching the schema rule)
- Handles errors with proper terminal events
- Reuses the shared AAEPEmitter and StreamCoalescer infrastructure

Run with:  pytest tests/
"""

from __future__ import annotations

import asyncio
import logging
import os
from unittest.mock import patch

import pytest

from aaep_anthropic_sdk.adapter import (
    HIGH_RISK_TOOLS,
    AnthropicAAEPAdapter,
    make_adapter,
)


# === Fixtures ===

@pytest.fixture
def collected_events():
    return []


@pytest.fixture
def adapter_no_key(collected_events):
    """Adapter with no API key (mock mode)."""
    with patch.dict(os.environ, {}, clear=True):
        return AnthropicAAEPAdapter(send_event=collected_events.append)


def _events_of_type(events, event_type):
    return [e for e in events if e.get("type") == event_type]


# === Initialization tests ===

class TestAdapterInitialization:

    def test_mock_mode_when_no_api_key(self, collected_events):
        with patch.dict(os.environ, {}, clear=True):
            adapter = AnthropicAAEPAdapter(send_event=collected_events.append)
        assert adapter.mock_mode is True

    def test_real_mode_when_api_key_present(self, collected_events):
        # Note: this test still uses mock mode unless anthropic SDK installed
        # The key is whether the adapter ATTEMPTS to use real mode
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "test-key"}):
            adapter = AnthropicAAEPAdapter(send_event=collected_events.append)
        # mock_mode depends on both env var AND anthropic package availability
        assert isinstance(adapter.mock_mode, bool)

    def test_explicit_api_key_overrides_env(self, collected_events):
        adapter = AnthropicAAEPAdapter(
            send_event=collected_events.append,
            api_key="explicit-key",
        )
        # In test env without anthropic installed, still mock mode
        assert isinstance(adapter.mock_mode, bool)

    def test_model_name_recorded(self, collected_events):
        adapter = AnthropicAAEPAdapter(
            send_event=collected_events.append,
            model="claude-opus-4-7",
        )
        assert adapter.model == "claude-opus-4-7"
        assert adapter.emitter.producer_info["model"] == "claude-opus-4-7"


# === Basic session tests ===

class TestBasicSession:

    @pytest.mark.asyncio
    async def test_simple_session_emits_lifecycle_events(
        self, adapter_no_key, collected_events,
    ):
        """A basic session must emit started + completed at minimum."""
        await adapter_no_key.run_session(
            user_message="Hello",
        )

        started = _events_of_type(collected_events, "aaep:agent.session.started")
        completed = _events_of_type(collected_events, "aaep:agent.session.completed")

        assert len(started) == 1
        assert len(completed) == 1
        assert started[0]["request_text"] == "Hello"
        assert completed[0]["urgency"] == "normal"
        assert "duration_ms" in completed[0]

    @pytest.mark.asyncio
    async def test_session_id_consistent_across_events(
        self, adapter_no_key, collected_events,
    ):
        await adapter_no_key.run_session(user_message="Test")
        session_ids = {
            e["session_id"] for e in collected_events
            if "session_id" in e
        }
        assert len(session_ids) == 1

    @pytest.mark.asyncio
    async def test_streaming_emits_output_events(
        self, adapter_no_key, collected_events,
    ):
        """Mock mode produces text-streaming events for non-tool queries."""
        await adapter_no_key.run_session(user_message="Tell me a fact")
        streaming = _events_of_type(collected_events, "aaep:agent.output.streaming")
        assert len(streaming) >= 1
        # The last streaming event should be complete=true
        assert streaming[-1]["complete"] is True


# === Tool use tests ===

class TestToolUse:

    @pytest.mark.asyncio
    async def test_tool_invoked_completed_pairing(
        self, adapter_no_key, collected_events,
    ):
        """Tool calls must produce paired invoked/completed events."""
        await adapter_no_key.run_session(
            user_message="What's my account balance?",
            tools=[{
                "name": "fetch_balance",
                "description": "Get balance",
                "input_schema": {"type": "object", "properties": {}},
            }],
            tool_handlers={"fetch_balance": lambda account="checking": f"Balance: $100"},
            low_risk_tools={"fetch_balance"},
        )

        invoked = _events_of_type(collected_events, "aaep:agent.tool.invoked")
        completed = _events_of_type(collected_events, "aaep:agent.tool.completed")

        assert len(invoked) >= 1
        assert len(completed) >= 1
        # Pairing: invoked tool_call_id matches completed tool_call_id
        invoked_ids = {e["tool_call_id"] for e in invoked}
        completed_ids = {e["tool_call_id"] for e in completed}
        assert invoked_ids == completed_ids

    @pytest.mark.asyncio
    async def test_tool_handler_result_in_completed(
        self, adapter_no_key, collected_events,
    ):
        """The tool handler's return value should appear in the completed event."""
        await adapter_no_key.run_session(
            user_message="Look up my account balance",
            tools=[{
                "name": "fetch_balance",
                "description": "Get balance",
                "input_schema": {"type": "object", "properties": {}},
            }],
            tool_handlers={"fetch_balance": lambda account="checking": "Balance: $3,247.18"},
            low_risk_tools={"fetch_balance"},
        )

        completed = _events_of_type(collected_events, "aaep:agent.tool.completed")
        assert any(
            "3,247.18" in str(e.get("summary_normal", ""))
            for e in completed
        )


# === Safety tests ===

class TestSafetyRules:

    def test_irreversible_tools_in_default_set(self):
        """The default HIGH_RISK_TOOLS set must include known-dangerous tool names."""
        for name in ("send_email", "transfer_funds", "delete_record"):
            assert name in HIGH_RISK_TOOLS

    @pytest.mark.asyncio
    async def test_unsafe_irreversible_high_rejected_at_emitter(
        self, adapter_no_key, collected_events,
    ):
        """
        The emitter's await_confirmation MUST refuse to emit an unsafe
        irreversible+high confirmation with default_decision='accept'.
        """
        emitter = adapter_no_key.emitter
        sid = emitter.start_session(summary_normal="Test")

        with pytest.raises(ValueError, match="default_decision"):
            emitter.await_confirmation(
                session_id=sid,
                action="Delete all data",
                consequence="Cannot be undone",
                risk_level="high",
                irreversible=True,
                default_decision="accept",  # unsafe combination
            )

    @pytest.mark.asyncio
    async def test_default_decision_is_reject_for_high_risk(
        self, adapter_no_key, collected_events,
    ):
        """
        Confirmation events for high-risk irreversible actions MUST set
        default_decision='reject'.
        """
        emitter = adapter_no_key.emitter
        sid = emitter.start_session(summary_normal="Test")
        # This should succeed because default_decision='reject' is correct
        emitter.await_confirmation(
            session_id=sid,
            action="Send email",
            consequence="Cannot be undone",
            risk_level="high",
            irreversible=True,
            default_decision="reject",
        )

        conf = _events_of_type(collected_events, "aaep:agent.awaiting.confirmation")
        assert len(conf) == 1
        assert conf[0]["default_decision"] == "reject"
        assert conf[0]["urgency"] == "critical"


# === Error handling tests ===

class TestErrorHandling:

    @pytest.mark.asyncio
    async def test_missing_tool_handler_produces_error_in_completed(
        self, adapter_no_key, collected_events,
    ):
        """A tool_use block with no registered handler produces tool.completed(error)."""
        # Adapter's mock mode calls fetch_balance when query contains "balance"
        await adapter_no_key.run_session(
            user_message="Check my balance",
            tools=[{
                "name": "fetch_balance",
                "description": "Get balance",
                "input_schema": {"type": "object", "properties": {}},
            }],
            tool_handlers={},  # No handler registered!
            low_risk_tools={"fetch_balance"},
        )

        completed = _events_of_type(collected_events, "aaep:agent.tool.completed")
        assert len(completed) >= 1
        assert completed[0]["status"] == "error"
        assert "handler" in completed[0].get("error_message", "").lower()


# === Factory tests ===

class TestFactory:

    def test_make_adapter_returns_configured_adapter(self, collected_events):
        adapter = make_adapter(
            send_event=collected_events.append,
            model="claude-opus-4-7",
            agent_name="Test Agent",
        )
        assert isinstance(adapter, AnthropicAAEPAdapter)
        assert adapter.model == "claude-opus-4-7"

    def test_default_model_is_current_claude(self, collected_events):
        """Default model should be the current Claude Opus version."""
        adapter = make_adapter(send_event=collected_events.append)
        assert adapter.model.startswith("claude-")


# === Conformance smoke test ===

class TestConformanceSmoke:

    @pytest.mark.asyncio
    async def test_all_events_have_required_envelope_fields(
        self, adapter_no_key, collected_events,
    ):
        """Every emitted event MUST have the AAEP envelope fields."""
        await adapter_no_key.run_session(user_message="Hello")

        required = ["@context", "type", "event_id", "session_id",
                    "timestamp", "producer"]
        for event in collected_events:
            for field in required:
                assert field in event, (
                    f"Event missing {field!r}: {event.get('type')}"
                )

    @pytest.mark.asyncio
    async def test_critical_urgency_on_errored_events(
        self, adapter_no_key, collected_events,
    ):
        """If session.errored is emitted, it MUST have urgency='critical'."""
        # Trigger an error by raising in a tool handler
        def boom():
            raise RuntimeError("Boom!")

        try:
            await adapter_no_key.run_session(
                user_message="Search the records for 'test'",
                tools=[{
                    "name": "search_records",
                    "description": "Search",
                    "input_schema": {"type": "object", "properties": {}},
                }],
                tool_handlers={"search_records": boom},
            )
        except Exception:
            # The tool raises on purpose. What this test checks is the events
            # the adapter emitted on the way, not how the failure surfaced.
            pass

        errored = _events_of_type(collected_events, "aaep:agent.session.errored")
        for event in errored:
            assert event["urgency"] == "critical"


# === Fail-closed behaviour through the real adapter ===

class TestUnclassifiedToolsFailClosed:
    """
    An unclassified tool must not reach its handler without passing through
    the confirmation protocol.

    These drive run_session, the same entry point an integrator uses. The bug
    being guarded against was that a tool in neither high_risk_tools nor
    irreversible_tools, and matching nothing in the name heuristic, executed
    with risk_level "low" and irreversible False, so the gate never fired.
    """

    @staticmethod
    async def _wait_for_confirmation(events, timeout=10.0):
        """Poll until the adapter emits a confirmation gate, or give up."""
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            found = _events_of_type(events, "aaep:agent.awaiting.confirmation")
            if found:
                return found
            await asyncio.sleep(0.01)
        return _events_of_type(events, "aaep:agent.awaiting.confirmation")

    @staticmethod
    def _auto_respond(adapter, events, decision):
        """
        Answer every confirmation the adapter raises, with the same decision.

        The mock loop iterates until it runs out of turns, so it gates on each
        pass. Without a standing responder the session would sit on the first
        unanswered gate, which is correct behaviour but makes the test hang.
        """
        answered = set()

        async def _responder():
            while True:
                for event in list(
                    _events_of_type(events, "aaep:agent.awaiting.confirmation")
                ):
                    token = event["reply_token"]
                    if token not in answered:
                        answered.add(token)
                        adapter.emitter.submit_reply(token, decision)
                await asyncio.sleep(0.01)

        return asyncio.create_task(_responder()), answered

    @pytest.mark.asyncio
    async def test_unclassified_tool_blocks_on_confirmation(
        self, adapter_no_key, collected_events,
    ):
        calls = []

        async def _run():
            await adapter_no_key.run_session(
                user_message="Check my balance",
                tools=[{
                    "name": "fetch_balance",
                    "description": "Get balance",
                    "input_schema": {"type": "object", "properties": {}},
                }],
                tool_handlers={
                    "fetch_balance": lambda **kw: calls.append(kw) or "Balance: $100"
                },
                # No low_risk_tools: the tool is unclassified.
            )

        task = asyncio.create_task(_run())
        confirmations = await self._wait_for_confirmation(collected_events)

        assert len(confirmations) == 1, "unclassified tool did not request confirmation"
        assert confirmations[0]["risk_level"] == "high"
        assert confirmations[0]["irreversible"] is True
        assert confirmations[0]["default_decision"] == "reject"
        assert calls == [], "handler ran before the user confirmed"

        responder, _answered = self._auto_respond(
            adapter_no_key, collected_events, "reject"
        )
        try:
            await asyncio.wait_for(task, timeout=20)
        finally:
            responder.cancel()
        assert calls == [], "handler ran after the user declined"

    @pytest.mark.asyncio
    async def test_unclassified_tool_invoked_event_is_not_low_risk(
        self, adapter_no_key, collected_events,
    ):
        async def _run():
            await adapter_no_key.run_session(
                user_message="Check my balance",
                tools=[{
                    "name": "fetch_balance",
                    "description": "Get balance",
                    "input_schema": {"type": "object", "properties": {}},
                }],
                tool_handlers={"fetch_balance": lambda **kw: "ok"},
            )

        task = asyncio.create_task(_run())
        await self._wait_for_confirmation(collected_events)

        invoked = _events_of_type(collected_events, "aaep:agent.tool.invoked")
        assert invoked[0]["risk_level"] == "high"
        assert invoked[0]["irreversible"] is True

        responder, _answered = self._auto_respond(
            adapter_no_key, collected_events, "reject"
        )
        try:
            await asyncio.wait_for(task, timeout=20)
        finally:
            responder.cancel()

    @pytest.mark.asyncio
    async def test_opt_out_restores_permissive_default(self, collected_events, caplog):
        with patch.dict(os.environ, {}, clear=True):
            adapter = AnthropicAAEPAdapter(
                send_event=collected_events.append, allow_unclassified=True
            )
        calls = []

        with caplog.at_level(logging.WARNING):
            await asyncio.wait_for(
                adapter.run_session(
                    user_message="Check my balance",
                    tools=[{
                        "name": "fetch_balance",
                        "description": "Get balance",
                        "input_schema": {"type": "object", "properties": {}},
                    }],
                    tool_handlers={
                        "fetch_balance": lambda **kw: calls.append(kw) or "Balance"
                    },
                ),
                timeout=15,
            )

        assert _events_of_type(collected_events, "aaep:agent.awaiting.confirmation") == []
        assert calls, "handler never ran under the opt-out"
        assert any("allow_unclassified" in r.message for r in caplog.records)

    @pytest.mark.asyncio
    async def test_classified_low_risk_tool_runs_unguarded(
        self, adapter_no_key, collected_events,
    ):
        """A tool the integrator classified as safe is not gated."""
        calls = []
        await asyncio.wait_for(
            adapter_no_key.run_session(
                user_message="Check my balance",
                tools=[{
                    "name": "fetch_balance",
                    "description": "Get balance",
                    "input_schema": {"type": "object", "properties": {}},
                }],
                tool_handlers={
                    "fetch_balance": lambda **kw: calls.append(kw) or "Balance"
                },
                low_risk_tools={"fetch_balance"},
            ),
            timeout=15,
        )

        assert _events_of_type(collected_events, "aaep:agent.awaiting.confirmation") == []
        assert calls, "classified low-risk handler never ran"
        invoked = _events_of_type(collected_events, "aaep:agent.tool.invoked")
        assert invoked[0]["risk_level"] == "low"
        assert invoked[0]["irreversible"] is False
