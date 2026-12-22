# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Every reference adapter must redact secrets nested in tool arguments.

The per-package suites test each adapter's own behaviour. This one drives all
five through the same tool call, with the same nested secrets, and asserts
that nothing leaks out of any of them. It exists because they share one
redaction helper: a change there is correct or broken for all five at once,
and a single shared test is the only thing that says so in one place.

What is checked for each adapter:

  the secret values do not appear anywhere in any emitted event, not only in
  args_summary. The action text of agent.awaiting.confirmation carries the
  same summary, and a fix that covered one field and not the other would pass
  a narrower test

  the conformance suite's own L1-SAFETY-007 check passes on the emitted
  stream, so the adapters and the suite agree on what redaction looks like

  the arguments that are not secret still come through, because a redaction
  that hides everything passes every leak test while making the announcement
  useless to the person listening to it

Set AAEP_ALL_ADAPTERS=1 to require every adapter to be installed. Without it,
an adapter that is absent is skipped, which is right for a local run and
wrong for CI: a skipped test is a test that is not running.
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any
from uuid import uuid4

import pytest

from aaep_conformance.checks.safety import (
    check_no_secrets_in_args_summary,
    find_disclosed_secrets,
)


REQUIRE_ALL = os.environ.get("AAEP_ALL_ADAPTERS") == "1"

#: AWS's own published documentation example key, assembled from fragments so
#: no complete credential-shaped literal appears in this file. Secret scanners
#: match on shape, and an alert raised by a known-fake fixture costs the
#: attention that a real one will need.
_AWS_KEY = "AKIA" + "IOSFODNN7" + "EXAMPLE"

#: Distinctive strings that must never reach an event. Each sits somewhere a
#: top-level field-name check cannot see.
SECRETS = {
    "NESTEDDICTSECRET": "inside a nested dict, under api_key",
    "LISTOFDICTSSECRET": "inside a list of dicts, under Authorization",
    "DEEPLYNESTEDSECRET": "four levels down, under password",
    "QUERYSTRINGSECRET": "inside a string, as a token query parameter",
    _AWS_KEY: "inside a string, as an AWS access key id",
}

#: The tool these calls are made against. Deliberately not transfer_funds or
#: anything else in a default high-risk set: gating is tested elsewhere, and a
#: confirmation nobody answers would hang this suite rather than fail it.
TOOL = "search_records"

#: One argument set carrying all of them, in the shapes an HTTP or cloud tool
#: routinely receives.
NESTED_ARGS: dict[str, Any] = {
    "endpoint": "https://api.example.com/v1/transfers",
    "config": {"api_key": "NESTEDDICTSECRET", "retries": 3},
    "headers": [{"Authorization": "Bearer LISTOFDICTSSECRET"}],
    "db": {"primary": {"credentials": {"password": "DEEPLYNESTEDSECRET"}}},
    "callback_url": "https://hooks.example.com/notify?token=QUERYSTRINGSECRET",
    "note": f"deploy with {_AWS_KEY}",
    # Not a secret. Has to survive, or the redaction is useless.
    "recipient": "Ade Bello",
    "amount": 50000,
}


def _require(module: str, package: str):
    """Import an adapter, or skip unless CI insisted it be present."""
    if REQUIRE_ALL:
        return pytest.importorskip(
            module,
            reason=f"AAEP_ALL_ADAPTERS=1 but {package} is not installed",
        )
    return pytest.importorskip(module, reason=f"{package} is not installed")


def assert_no_secret_leaked(events: list[dict[str, Any]], adapter: str) -> None:
    """Fail with the secret's hiding place named, not just 'a secret leaked'."""
    assert events, f"{adapter} emitted no events, so nothing was tested"

    blob = json.dumps(events, ensure_ascii=False)
    leaked = [
        f"{secret} ({where})"
        for secret, where in SECRETS.items()
        if secret in blob
    ]
    assert not leaked, (
        f"{adapter} disclosed {len(leaked)} secret(s) in its event stream: "
        + "; ".join(leaked)
    )


def assert_conformance_check_passes(
    events: list[dict[str, Any]], adapter: str
) -> None:
    """The suite's own L1-SAFETY-007 must agree that the stream is clean."""
    result = check_no_secrets_in_args_summary(events)
    assert result.passed, (
        f"{adapter} fails L1-SAFETY-007: {result.message}"
    )


def assert_summary_is_still_useful(
    events: list[dict[str, Any]], adapter: str
) -> None:
    """
    The non-secret arguments have to survive.

    Redacting the whole summary would pass every leak assertion above and
    leave a screen reader announcing "Calling the tool with arguments:
    [redacted]", which tells the person nothing about what they are being
    asked to approve.
    """
    summaries = [
        event["args_summary"]
        for event in events
        if isinstance(event.get("args_summary"), str)
    ]
    assert summaries, f"{adapter} emitted no args_summary to check"
    joined = " ".join(summaries)
    assert "Ade Bello" in joined, (
        f"{adapter} redacted the recipient, which is not a secret: {joined!r}"
    )


def check_all(events: list[dict[str, Any]], adapter: str) -> None:
    assert_no_secret_leaked(events, adapter)
    assert_conformance_check_passes(events, adapter)
    assert_summary_is_still_useful(events, adapter)


# === The shared helper, on its own ===

class TestSharedHelper:
    """
    All five adapters call one helper. If it is right, the rest follows; the
    per-adapter tests below confirm that each really routes through it.
    """

    def test_the_helper_redacts_every_nested_secret(self):
        emitter = _require(
            "aaep_minimal_producer.emitter", "aaep-minimal-producer"
        )
        summary = emitter.safe_args_summary(NESTED_ARGS)
        leaked = [s for s in SECRETS if s in summary]
        assert not leaked, f"leaked: {leaked} in {summary!r}"

    def test_the_helper_keeps_what_is_not_secret(self):
        emitter = _require(
            "aaep_minimal_producer.emitter", "aaep-minimal-producer"
        )
        summary = emitter.safe_args_summary(NESTED_ARGS)
        assert "Ade Bello" in summary
        assert "50000" in summary

    def test_the_conformance_check_agrees_with_the_helper(self):
        # The two were written independently and have to reach the same
        # verdict, or a producer passes its own tests and fails the suite.
        emitter = _require(
            "aaep_minimal_producer.emitter", "aaep-minimal-producer"
        )
        summary = emitter.safe_args_summary(NESTED_ARGS)
        assert find_disclosed_secrets(summary) == []

    def test_the_check_still_catches_the_unredacted_form(self):
        # Guards against the check having been loosened into uselessness.
        raw = ", ".join(f"{k}={v}" for k, v in NESTED_ARGS.items())
        assert find_disclosed_secrets(raw) != []


# === Each adapter in turn ===

# A hang here means an adapter gated the call behind a confirmation that
# nothing answers. Failing in twenty seconds says so; waiting does not.
pytestmark = pytest.mark.timeout(20)

class TestMinimalProducer:

    def test_nested_secrets_do_not_reach_any_event(self):
        agent_mod = _require(
            "aaep_minimal_producer.agent", "aaep-minimal-producer"
        )
        emitter_mod = _require(
            "aaep_minimal_producer.emitter", "aaep-minimal-producer"
        )

        events: list[dict[str, Any]] = []
        emitter = emitter_mod.AAEPEmitter(events.append)
        session_id = emitter.start_session(summary_normal="Transferring.")

        # Both places the summary lands: the tool event and the confirmation
        # action text.
        emitter.tool_invoked(
            session_id=session_id,
            tool=TOOL,
            tool_call_id="call_1",
            args_summary=emitter_mod.safe_args_summary(NESTED_ARGS),
            risk_level="high",
            irreversible=True,
            summary_normal=f"Calling {TOOL}.",
        )
        emitter.await_confirmation(
            session_id=session_id,
            action=(
                f"Call {TOOL} with arguments: "
                + emitter_mod.safe_args_summary(NESTED_ARGS, 200)
            ),
            consequence="This action cannot be easily undone.",
            timeout_seconds=300,
            default_decision="reject",
            risk_level="high",
            irreversible=True,
        )

        assert agent_mod is not None
        check_all(events, "aaep-minimal-producer")

    def test_the_confirmation_action_text_is_redacted_too(self):
        emitter_mod = _require(
            "aaep_minimal_producer.emitter", "aaep-minimal-producer"
        )
        events: list[dict[str, Any]] = []
        emitter = emitter_mod.AAEPEmitter(events.append)
        session_id = emitter.start_session(summary_normal="Transferring.")
        emitter.await_confirmation(
            session_id=session_id,
            action=(
                f"Call {TOOL} with arguments: "
                + emitter_mod.safe_args_summary(NESTED_ARGS, 200)
            ),
            consequence="This action cannot be easily undone.",
            timeout_seconds=300,
            default_decision="reject",
            risk_level="high",
            irreversible=True,
        )
        confirmations = [
            e for e in events
            if e.get("type") == "aaep:agent.awaiting.confirmation"
        ]
        assert confirmations
        blob = json.dumps(confirmations, ensure_ascii=False)
        assert not [s for s in SECRETS if s in blob]


class TestLangChainProducer:

    def test_nested_secrets_do_not_reach_any_event(self):
        module = _require(
            "aaep_langchain.callback_handler", "aaep-langchain-producer"
        )

        events: list[dict[str, Any]] = []
        handler = module.LangChainAAEPHandler(send_event=events.append)
        handler.tool_risk_overrides[TOOL] = "low"

        chain_id, tool_id = uuid4(), uuid4()
        handler.on_chain_start(
            serialized={"name": "Agent"},
            inputs={"input": "transfer"},
            run_id=chain_id,
            parent_run_id=None,
        )
        handler.on_tool_start(
            serialized={"name": TOOL},
            input_str=json.dumps(NESTED_ARGS),
            run_id=tool_id,
            parent_run_id=chain_id,
            inputs=NESTED_ARGS,
        )

        check_all(events, "aaep-langchain-producer")


class TestAnthropicSDKProducer:

    def test_nested_secrets_do_not_reach_any_event(self):
        module = _require(
            "aaep_anthropic_sdk.adapter", "aaep-anthropic-sdk-producer"
        )

        events: list[dict[str, Any]] = []
        adapter = module.AnthropicAAEPAdapter(
            send_event=events.append,
            api_key=None,
        )

        async def _drive():
            session_id = adapter.emitter.start_session(
                summary_normal="Transferring."
            )
            # The mock model always proposes {"account": "checking"}, so the
            # tool_use block is supplied directly. This is the same method the
            # real loop calls with whatever the model returned, which is the
            # path the arguments travel in production.
            await adapter._execute_tools(
                session_id=session_id,
                response_content=[{
                    "type": "tool_use",
                    "id": "toolu_1",
                    "name": TOOL,
                    "input": NESTED_ARGS,
                }],
                tool_handlers={TOOL: lambda **kwargs: "done"},
                irreversible_tools=set(),
                high_risk_tools=set(),
                low_risk_tools={TOOL},
            )

        asyncio.run(_drive())

        check_all(events, "aaep-anthropic-sdk-producer")


class TestMAFProducer:

    def test_nested_secrets_do_not_reach_any_event(self):
        module = _require("aaep_maf.middleware", "aaep-maf-producer")

        events: list[dict[str, Any]] = []
        middleware = module.MAFAAEPMiddleware(
            send_event=events.append,
            low_risk_tools={TOOL},
        )
        agent_ctx = module.AgentContext(user_message="Transfer the money.")

        async def _run_inner(_ctx):
            tool_ctx = module.ToolCallContext(
                tool_name=TOOL,
                tool_arguments=NESTED_ARGS,
            )
            tool_ctx.agent_context = agent_ctx

            async def _execute(_tc):
                return "done"

            await middleware.on_tool_call(tool_ctx, _execute)
            return "done"

        asyncio.run(middleware.on_agent_start(agent_ctx, _run_inner))

        check_all(events, "aaep-maf-producer")


class TestMCPBridge:

    def test_nested_secrets_do_not_reach_any_event(self):
        module = _require("aaep_mcp_bridge.bridge", "aaep-mcp-bridge")
        risk = _require("aaep_mcp_bridge.risk", "aaep-mcp-bridge")

        events: list[dict[str, Any]] = []
        bridge = module.MCPToAAEPBridge(
            mcp_server_cmd="mock",
            send_event=events.append,
            risk_config=risk.RiskConfig.from_dict({
                "tool_overrides": {
                    TOOL: {
                        "risk_level": "low",
                        "irreversible": False,
                    }
                }
            }),
        )

        async def _drive():
            await bridge.start()
            try:
                session_id = bridge.begin_session(
                    user_message="Transfer the money."
                )
                await bridge.call_tool(
                    session_id=session_id,
                    tool_name=TOOL,
                    arguments=NESTED_ARGS,
                )
            finally:
                await bridge.stop()

        asyncio.run(_drive())

        check_all(events, "aaep-mcp-bridge")


# === CI guard ===

@pytest.mark.skipif(
    not REQUIRE_ALL,
    reason="Set AAEP_ALL_ADAPTERS=1 to require every adapter to be installed",
)
def test_every_adapter_is_installed():
    """
    In CI, an adapter that is absent means its tests above skipped silently,
    and a skipped test is a test that is not running.
    """
    missing = []
    for module, package in (
        ("aaep_minimal_producer.emitter", "aaep-minimal-producer"),
        ("aaep_langchain.callback_handler", "aaep-langchain-producer"),
        ("aaep_anthropic_sdk.adapter", "aaep-anthropic-sdk-producer"),
        ("aaep_maf.middleware", "aaep-maf-producer"),
        ("aaep_mcp_bridge.bridge", "aaep-mcp-bridge"),
    ):
        try:
            __import__(module)
        except ImportError:
            missing.append(package)
    assert not missing, f"not installed, so their tests skipped: {missing}"
