# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the AAEP to OpenTelemetry translator.

Two properties matter more than the span shape:

  no text content reaches the trace. An AAEP stream carries what a user
  asked, what the agent is saying back and what a tool was called with. A
  trace is shipped to a third party observability backend and kept for
  months, so the translator forwards lengths, hashes and counts instead

  an unclassified risk is recorded as unclassified, never as low or
  reversible. An operator reading the trace must not come away believing
  somebody assessed an action as safe when nobody did

The tests use a recording tracer rather than the OpenTelemetry SDK, so they
run with or without it installed and can assert on exactly what was set.
"""

from __future__ import annotations

import pytest

from aaep_otel_bridge import translator as translator_module
from aaep_otel_bridge.translator import AAEPToOTELTranslator, _short_hash


# === A tracer that records instead of exporting ===

class RecordingSpan:
    def __init__(self, name):
        self.name = name
        self.attributes = {}
        self.events = []
        self.status = None
        self.ended = False

    def set_attribute(self, key, value):
        self.attributes[key] = value

    def add_event(self, name, attributes=None):
        self.events.append((name, attributes or {}))

    def set_status(self, status):
        self.status = status

    def end(self):
        self.ended = True

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.end()

    def event_named(self, name):
        for event_name, attributes in self.events:
            if event_name == name:
                return attributes
        raise AssertionError(f"no span event named {name!r} in {self.events}")


class RecordingTracer:
    def __init__(self):
        self.spans = []

    def start_span(self, name, **kwargs):
        span = RecordingSpan(name)
        self.spans.append(span)
        return span

    def start_as_current_span(self, name, **kwargs):
        return self.start_span(name)

    def span_named(self, name):
        for span in self.spans:
            if span.name == name:
                return span
        raise AssertionError(f"no span named {name!r} in {[s.name for s in self.spans]}")


@pytest.fixture
def tracer():
    return RecordingTracer()


@pytest.fixture
def translator(tracer):
    return AAEPToOTELTranslator(tracer=tracer)


SESSION = "sess_2c91a7b4d23f1e88"


def make_event(event_type, **fields):
    event = {
        "@context": "https://aaep-protocol.org/context/v1",
        "aaep_version": "1.0.0",
        "type": event_type,
        "event_id": "evt_8a3f5b22c91e4d7a",
        "session_id": SESSION,
        "sequence_number": 0,
        "timestamp": "2026-06-30T14:22:11.342Z",
        # Required by the envelope schema, so required by the structural
        # check every subscriber now runs before dispatch. A fixture that
        # omits it is not an AAEP event.
        "producer": {
            "agent_id": "test-agent",
            "agent_version": "1.0.0",
            "agent_name": "Test Agent",
        },
        "urgency": "normal",
        "summary_normal": "Something happened.",
    }
    event.update(fields)
    return event


def start(translator, **fields):
    translator.translate(make_event("aaep:agent.session.started", **fields))


CORE_EVENT_TYPES = [
    "aaep:agent.session.started",
    "aaep:agent.session.completed",
    "aaep:agent.session.errored",
    "aaep:agent.session.cancelled",
    "aaep:agent.state.changed",
    "aaep:agent.progress.updated",
    "aaep:agent.tool.invoked",
    "aaep:agent.tool.completed",
    "aaep:agent.output.streaming",
    "aaep:agent.awaiting.confirmation",
    "aaep:agent.awaiting.clarification",
    "aaep:agent.handoff.requested",
]


# === Dispatch ===

class TestDispatch:

    def test_every_core_event_type_is_handled(self):
        assert set(CORE_EVENT_TYPES) == set(AAEPToOTELTranslator._handlers), (
            "the translator's dispatch table has drifted from the 12 core types"
        )

    @pytest.mark.parametrize("event_type", CORE_EVENT_TYPES)
    def test_no_core_event_type_raises_on_a_bare_envelope(
        self, translator, event_type
    ):
        start(translator)
        translator.translate(make_event(event_type))

    @pytest.mark.parametrize("event_type", CORE_EVENT_TYPES)
    def test_no_core_event_type_raises_without_a_session(
        self, translator, event_type
    ):
        # Events can arrive after a restart, with the session span long gone.
        translator.translate(make_event(event_type))

    def test_an_event_with_no_session_id_is_skipped(self, translator, tracer):
        translator.translate({"type": "aaep:agent.session.started"})
        assert tracer.spans == []

    def test_a_non_string_session_id_is_skipped(self, translator, tracer):
        translator.translate(make_event("aaep:agent.session.started", session_id=42))
        assert tracer.spans == []

    def test_an_unknown_event_type_is_skipped(self, translator, tracer):
        start(translator)
        translator.translate(make_event("aaep:vendor.custom.thing"))
        assert len(tracer.spans) == 1

    def test_a_handler_that_raises_does_not_escape(self, translator, tracer):
        start(translator)
        broken = tracer.span_named("aaep.session")

        def explode(key, value):
            raise RuntimeError("exporter is down")

        broken.set_attribute = explode
        translator.translate(make_event("aaep:agent.progress.updated"))


# === Session span ===

class TestSessionSpan:

    def test_a_session_span_is_opened(self, translator, tracer):
        start(translator)
        assert tracer.span_named("aaep.session").attributes["aaep.session_id"] == SESSION

    def test_producer_identity_is_recorded(self, translator, tracer):
        start(
            translator,
            producer={
                "agent_id": "retirement-planner",
                "agent_name": "Retirement Planning Assistant",
                "agent_version": "1.4.2",
                "model": "claude-opus-4-7",
            },
        )
        attributes = tracer.span_named("aaep.session").attributes
        assert attributes["aaep.agent_id"] == "retirement-planner"
        assert attributes["aaep.agent_version"] == "1.4.2"
        assert attributes["aaep.model"] == "claude-opus-4-7"

    def test_a_non_dict_producer_is_ignored(self, translator, tracer):
        start(translator, producer="retirement-planner")
        assert "aaep.agent_id" not in tracer.span_named("aaep.session").attributes

    def test_a_second_start_does_not_open_a_second_span(self, translator, tracer):
        # A duplicate would orphan the first span, and every later event would
        # attach to the wrong one.
        start(translator)
        start(translator)
        assert len(tracer.spans) == 1

    def test_completion_ends_the_span(self, translator, tracer):
        start(translator)
        translator.translate(make_event("aaep:agent.session.completed"))
        assert tracer.span_named("aaep.session").ended is True

    def test_completion_records_the_duration(self, translator, tracer):
        start(translator)
        translator.translate(
            make_event(
                "aaep:agent.session.completed",
                duration_ms=28412,
                tool_invocations_count=3,
            )
        )
        attributes = tracer.span_named("aaep.session").attributes
        assert attributes["aaep.duration_ms"] == 28412
        assert attributes["aaep.tool_invocations_count"] == 3

    def test_completion_forgets_the_session(self, translator):
        start(translator)
        translator.translate(make_event("aaep:agent.session.completed"))
        assert translator.sessions == {}

    def test_completing_an_unknown_session_is_a_no_op(self, translator, tracer):
        translator.translate(make_event("aaep:agent.session.completed"))
        assert tracer.spans == []

    def test_completing_twice_is_a_no_op(self, translator, tracer):
        start(translator)
        translator.translate(make_event("aaep:agent.session.completed"))
        translator.translate(make_event("aaep:agent.session.completed"))
        assert len(tracer.spans) == 1

    def test_two_sessions_get_two_spans(self, translator, tracer):
        start(translator)
        translator.translate(
            make_event("aaep:agent.session.started", session_id="sess_other")
        )
        assert len(tracer.spans) == 2
        assert set(translator.sessions) == {SESSION, "sess_other"}

    def test_completing_one_session_leaves_the_other_open(self, translator):
        start(translator)
        translator.translate(
            make_event("aaep:agent.session.started", session_id="sess_other")
        )
        translator.translate(make_event("aaep:agent.session.completed"))
        assert set(translator.sessions) == {"sess_other"}


# === Errors and cancellation ===

class TestErrors:

    def test_an_error_is_recorded_on_the_span(self, translator, tracer):
        start(translator)
        translator.translate(
            make_event(
                "aaep:agent.session.errored",
                error_category="upstream_unavailable",
                error_message="The bank API did not respond.",
                recoverable=True,
                remediation_hint="Try again in a few minutes.",
            )
        )
        attributes = tracer.span_named("aaep.session").attributes
        assert attributes["aaep.error_category"] == "upstream_unavailable"
        assert attributes["aaep.recoverable"] is True
        assert attributes["aaep.remediation_hint"] == "Try again in a few minutes."

    def test_an_error_with_no_category_is_recorded_as_unknown(
        self, translator, tracer
    ):
        start(translator)
        translator.translate(make_event("aaep:agent.session.errored"))
        assert (
            tracer.span_named("aaep.session").attributes["aaep.error_category"]
            == "unknown"
        )

    def test_an_error_defaults_to_unrecoverable(self, translator, tracer):
        # Claiming an error is recoverable when the producer did not say so
        # would have an operator wait for a retry that never comes.
        start(translator)
        translator.translate(make_event("aaep:agent.session.errored"))
        assert (
            tracer.span_named("aaep.session").attributes["aaep.recoverable"] is False
        )

    def test_an_error_adds_a_critical_span_event(self, translator, tracer):
        start(translator)
        translator.translate(make_event("aaep:agent.session.errored"))
        attributes = tracer.span_named("aaep.session").event_named("session.errored")
        assert attributes["aaep.severity_text"] == "CRITICAL"
        assert attributes["aaep.severity_number"] == 21

    def test_an_error_ends_the_span(self, translator, tracer):
        start(translator)
        translator.translate(make_event("aaep:agent.session.errored"))
        assert tracer.span_named("aaep.session").ended is True

    def test_a_cancellation_records_who_cancelled(self, translator, tracer):
        start(translator)
        translator.translate(
            make_event(
                "aaep:agent.session.cancelled",
                cancelled_by="user",
                cancellation_reason="Changed my mind.",
            )
        )
        attributes = tracer.span_named("aaep.session").attributes
        assert attributes["aaep.cancelled_by"] == "user"
        assert attributes["aaep.cancellation_reason"] == "Changed my mind."

    def test_a_cancellation_with_no_actor_is_attributed_to_the_system(
        self, translator, tracer
    ):
        start(translator)
        translator.translate(make_event("aaep:agent.session.cancelled"))
        assert (
            tracer.span_named("aaep.session").attributes["aaep.cancelled_by"]
            == "system"
        )

    def test_a_cancellation_ends_the_span(self, translator, tracer):
        start(translator)
        translator.translate(make_event("aaep:agent.session.cancelled"))
        assert tracer.span_named("aaep.session").ended is True


# === Tool spans ===

class TestToolSpans:

    def test_a_tool_span_is_named_after_the_tool(self, translator, tracer):
        start(translator)
        translator.translate(
            make_event(
                "aaep:agent.tool.invoked", tool="fetch_balance", tool_call_id="tc_1"
            )
        )
        assert tracer.span_named("aaep.tool.fetch_balance")

    def test_an_unnamed_tool_still_gets_a_span(self, translator, tracer):
        start(translator)
        translator.translate(make_event("aaep:agent.tool.invoked", tool_call_id="tc_1"))
        assert tracer.span_named("aaep.tool.<unknown>")

    def test_the_tool_span_closes_on_completion(self, translator, tracer):
        start(translator)
        translator.translate(
            make_event(
                "aaep:agent.tool.invoked", tool="fetch_balance", tool_call_id="tc_1"
            )
        )
        translator.translate(
            make_event(
                "aaep:agent.tool.completed", tool_call_id="tc_1", status="success"
            )
        )
        span = tracer.span_named("aaep.tool.fetch_balance")
        assert span.ended is True
        assert span.attributes["aaep.status"] == "success"

    def test_a_completion_for_an_unopened_tool_is_a_no_op(self, translator, tracer):
        start(translator)
        translator.translate(
            make_event("aaep:agent.tool.completed", tool_call_id="tc_missing")
        )
        assert len(tracer.spans) == 1

    def test_completing_the_same_tool_twice_is_a_no_op(self, translator, tracer):
        start(translator)
        translator.translate(
            make_event("aaep:agent.tool.invoked", tool="t", tool_call_id="tc_1")
        )
        translator.translate(
            make_event("aaep:agent.tool.completed", tool_call_id="tc_1")
        )
        translator.translate(
            make_event("aaep:agent.tool.completed", tool_call_id="tc_1")
        )
        assert len(tracer.spans) == 2

    def test_a_failed_tool_records_the_error(self, translator, tracer):
        start(translator)
        translator.translate(
            make_event("aaep:agent.tool.invoked", tool="transfer", tool_call_id="tc_1")
        )
        translator.translate(
            make_event(
                "aaep:agent.tool.completed",
                tool_call_id="tc_1",
                status="error",
                error_message="Insufficient funds.",
            )
        )
        attributes = tracer.span_named("aaep.tool.transfer").attributes
        assert attributes["aaep.status"] == "error"
        assert attributes["aaep.error_message"] == "Insufficient funds."

    def test_concurrent_tools_get_separate_spans(self, translator, tracer):
        start(translator)
        translator.translate(
            make_event("aaep:agent.tool.invoked", tool="a", tool_call_id="tc_1")
        )
        translator.translate(
            make_event("aaep:agent.tool.invoked", tool="b", tool_call_id="tc_2")
        )
        translator.translate(
            make_event("aaep:agent.tool.completed", tool_call_id="tc_1")
        )
        assert tracer.span_named("aaep.tool.a").ended is True
        assert tracer.span_named("aaep.tool.b").ended is False

    def test_a_tool_invoked_without_a_session_opens_nothing(
        self, translator, tracer
    ):
        translator.translate(
            make_event("aaep:agent.tool.invoked", tool="a", tool_call_id="tc_1")
        )
        assert tracer.spans == []


# === Risk classification ===

class TestRiskClassification:

    def test_a_declared_risk_level_is_recorded(self, translator, tracer):
        start(translator)
        translator.translate(
            make_event(
                "aaep:agent.tool.invoked",
                tool="transfer",
                tool_call_id="tc_1",
                risk_level="high",
                irreversible=True,
            )
        )
        attributes = tracer.span_named("aaep.tool.transfer").attributes
        assert attributes["aaep.risk_level"] == "high"
        assert attributes["aaep.irreversible"] is True

    def test_an_omitted_risk_level_is_recorded_as_unclassified(
        self, translator, tracer
    ):
        # Not "low". Nobody assessed this tool.
        start(translator)
        translator.translate(
            make_event("aaep:agent.tool.invoked", tool="transfer", tool_call_id="tc_1")
        )
        attributes = tracer.span_named("aaep.tool.transfer").attributes
        assert attributes["aaep.risk_level"] == "unclassified"
        assert attributes["aaep.irreversible"] == "unclassified"

    def test_a_declared_low_risk_is_not_confused_with_unclassified(
        self, translator, tracer
    ):
        start(translator)
        translator.translate(
            make_event(
                "aaep:agent.tool.invoked",
                tool="read_file",
                tool_call_id="tc_1",
                risk_level="low",
                irreversible=False,
            )
        )
        attributes = tracer.span_named("aaep.tool.read_file").attributes
        assert attributes["aaep.risk_level"] == "low"
        assert attributes["aaep.irreversible"] is False

    def test_an_omitted_confirmation_risk_is_recorded_as_unclassified(
        self, translator, tracer
    ):
        start(translator)
        translator.translate(make_event("aaep:agent.awaiting.confirmation"))
        attributes = tracer.span_named("aaep.session").event_named(
            "confirmation.requested"
        )
        assert attributes["aaep.risk_level"] == "unclassified"
        assert attributes["aaep.irreversible"] == "unclassified"

    def test_a_confirmation_defaults_to_reject(self, translator, tracer):
        start(translator)
        translator.translate(make_event("aaep:agent.awaiting.confirmation"))
        attributes = tracer.span_named("aaep.session").event_named(
            "confirmation.requested"
        )
        assert attributes["aaep.default_decision"] == "reject"

    def test_a_declared_default_decision_is_recorded_as_given(
        self, translator, tracer
    ):
        start(translator)
        translator.translate(
            make_event("aaep:agent.awaiting.confirmation", default_decision="accept")
        )
        attributes = tracer.span_named("aaep.session").event_named(
            "confirmation.requested"
        )
        assert attributes["aaep.default_decision"] == "accept"


# === Privacy ===

class TestPrivacy:

    def test_the_request_text_is_not_forwarded(self, translator, tracer):
        secret = "Transfer my entire pension to account 0123456789."
        start(translator, request_text=secret)
        attributes = tracer.span_named("aaep.session").attributes
        assert secret not in str(attributes)
        assert attributes["aaep.request_text_length"] == len(secret)
        assert attributes["aaep.request_text_hash"] == _short_hash(secret)

    def test_the_request_hash_is_stable(self):
        assert _short_hash("same text") == _short_hash("same text")

    def test_different_requests_hash_differently(self):
        assert _short_hash("account 0123456789") != _short_hash("account 9876543210")

    def test_the_hash_is_truncated(self):
        assert len(_short_hash("anything")) == 16

    def test_a_non_string_request_text_is_ignored(self, translator, tracer):
        start(translator, request_text=None)
        assert "aaep.request_text_length" not in tracer.span_named(
            "aaep.session"
        ).attributes

    def test_streaming_chunks_are_not_forwarded(self, translator, tracer):
        chunk = "Your balance is 2,431,000 naira."
        start(translator)
        translator.translate(
            make_event("aaep:agent.output.streaming", chunk=chunk, position=0)
        )
        attributes = tracer.span_named("aaep.session").event_named("output.chunk")
        assert chunk not in str(attributes)
        assert attributes["aaep.chunk_size_bytes"] == len(chunk.encode("utf-8"))

    def test_chunk_size_is_measured_in_bytes_not_characters(
        self, translator, tracer
    ):
        # Yoruba text with combining marks is longer in bytes than in
        # characters, and the byte count is what a backend charges for.
        chunk = "Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ"
        start(translator)
        translator.translate(make_event("aaep:agent.output.streaming", chunk=chunk))
        attributes = tracer.span_named("aaep.session").event_named("output.chunk")
        assert attributes["aaep.chunk_size_bytes"] == len(chunk.encode("utf-8"))
        assert attributes["aaep.chunk_size_bytes"] > len(chunk)

    def test_a_non_string_chunk_is_counted_as_zero(self, translator, tracer):
        start(translator)
        translator.translate(make_event("aaep:agent.output.streaming", chunk=None))
        attributes = tracer.span_named("aaep.session").event_named("output.chunk")
        assert attributes["aaep.chunk_size_bytes"] == 0

    def test_the_clarification_question_is_not_forwarded(self, translator, tracer):
        question = "Which of your accounts should I move the money from?"
        start(translator)
        translator.translate(
            make_event(
                "aaep:agent.awaiting.clarification",
                question=question,
                options=["Savings", "Current"],
            )
        )
        attributes = tracer.span_named("aaep.session").event_named(
            "clarification.requested"
        )
        assert question not in str(attributes)
        assert "Savings" not in str(attributes)
        assert attributes["aaep.question_length"] == len(question)
        assert attributes["aaep.has_options"] is True

    def test_empty_options_are_reported_as_no_options(self, translator, tracer):
        start(translator)
        translator.translate(
            make_event("aaep:agent.awaiting.clarification", options=[])
        )
        attributes = tracer.span_named("aaep.session").event_named(
            "clarification.requested"
        )
        assert attributes["aaep.has_options"] is False

    def test_the_redacted_args_summary_is_forwarded(self, translator, tracer):
        # args_summary is redacted by the producer, which is the only text the
        # translator passes through.
        start(translator)
        translator.translate(
            make_event(
                "aaep:agent.tool.invoked",
                tool="transfer",
                tool_call_id="tc_1",
                args_summary="to account ending 6789, amount 50,000 NGN",
            )
        )
        assert (
            tracer.span_named("aaep.tool.transfer").attributes["aaep.args_summary"]
            == "to account ending 6789, amount 50,000 NGN"
        )


# === Span events for the awaiting states ===

class TestAwaitingEvents:

    def test_a_confirmation_is_marked_critical(self, translator, tracer):
        start(translator)
        translator.translate(
            make_event(
                "aaep:agent.awaiting.confirmation",
                action="Transfer 50000 NGN",
                consequence="The money leaves your account.",
            )
        )
        attributes = tracer.span_named("aaep.session").event_named(
            "confirmation.requested"
        )
        assert attributes["aaep.severity_text"] == "CRITICAL"
        assert attributes["aaep.severity_number"] == 21
        assert attributes["aaep.urgency"] == "critical"

    def test_a_clarification_is_marked_critical(self, translator, tracer):
        start(translator)
        translator.translate(make_event("aaep:agent.awaiting.clarification"))
        attributes = tracer.span_named("aaep.session").event_named(
            "clarification.requested"
        )
        assert attributes["aaep.severity_number"] == 21

    def test_a_handoff_is_marked_critical(self, translator, tracer):
        start(translator)
        translator.translate(
            make_event(
                "aaep:agent.handoff.requested",
                reason="needs a human decision",
                handoff_target="support",
            )
        )
        attributes = tracer.span_named("aaep.session").event_named("handoff.requested")
        assert attributes["aaep.severity_number"] == 21
        assert attributes["aaep.handoff_target"] == "support"

    def test_every_critical_aaep_event_type_is_listed(self):
        assert translator_module._CRITICAL_EVENT_TYPES == frozenset(
            {
                "aaep:agent.session.errored",
                "aaep:agent.awaiting.confirmation",
                "aaep:agent.awaiting.clarification",
                "aaep:agent.handoff.requested",
            }
        )

    def test_a_state_change_becomes_a_span_event(self, translator, tracer):
        start(translator)
        translator.translate(
            make_event(
                "aaep:agent.state.changed", from_state="thinking", to_state="acting"
            )
        )
        attributes = tracer.span_named("aaep.session").event_named("state.changed")
        assert attributes["aaep.from_state"] == "thinking"
        assert attributes["aaep.to_state"] == "acting"

    def test_progress_becomes_a_span_event(self, translator, tracer):
        start(translator)
        translator.translate(
            make_event(
                "aaep:agent.progress.updated",
                progress_percent=37,
                estimated_remaining_ms=18000,
                progress_message="Checking the third account.",
            )
        )
        attributes = tracer.span_named("aaep.session").event_named("progress")
        assert attributes["aaep.progress_percent"] == 37
        assert attributes["aaep.estimated_remaining_ms"] == 18000

    def test_zero_progress_is_recorded(self, translator, tracer):
        start(translator)
        translator.translate(
            make_event("aaep:agent.progress.updated", progress_percent=0)
        )
        attributes = tracer.span_named("aaep.session").event_named("progress")
        assert attributes["aaep.progress_percent"] == 0


# === Tracer selection ===

class TestTracerSelection:

    def test_an_injected_tracer_is_used(self, tracer):
        assert AAEPToOTELTranslator(tracer=tracer).tracer is tracer

    def test_a_mock_tracer_is_used_when_the_sdk_is_absent(self, monkeypatch):
        monkeypatch.setattr(translator_module, "HAS_OTEL", False)
        assert isinstance(
            AAEPToOTELTranslator().tracer, translator_module._MockTracer
        )

    def test_the_absence_of_the_sdk_is_warned_about(self, monkeypatch, caplog):
        import logging

        monkeypatch.setattr(translator_module, "HAS_OTEL", False)
        with caplog.at_level(logging.WARNING):
            AAEPToOTELTranslator()
        assert any(r.levelno >= logging.WARNING for r in caplog.records)

    def test_a_full_session_runs_on_the_mock_tracer(self, monkeypatch):
        # Without the SDK the translator still has to consume a whole stream
        # rather than fall over partway through.
        monkeypatch.setattr(translator_module, "HAS_OTEL", False)
        translator = AAEPToOTELTranslator()
        start(translator, request_text="Move my savings.")
        translator.translate(
            make_event("aaep:agent.tool.invoked", tool="transfer", tool_call_id="tc_1")
        )
        translator.translate(
            make_event(
                "aaep:agent.tool.completed", tool_call_id="tc_1", status="success"
            )
        )
        translator.translate(make_event("aaep:agent.awaiting.confirmation"))
        translator.translate(make_event("aaep:agent.output.streaming", chunk="done"))
        translator.translate(make_event("aaep:agent.session.completed"))
        assert translator.sessions == {}

    def test_the_mock_span_records_what_it_was_given(self):
        span = translator_module._MockSpan("aaep.session")
        with span:
            span.set_attribute("aaep.session_id", SESSION)
            span.add_event("progress", {"aaep.progress_percent": 37})
        assert span.attributes["aaep.session_id"] == SESSION
        assert span.events == [("progress", {"aaep.progress_percent": 37})]
