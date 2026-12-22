# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Self-tests for the AAEP conformance check functions.

These tests verify that the check_* functions in aaep_conformance/checks/
correctly identify valid and invalid AAEP events. They run against the
bundled fixtures in fixtures/valid/ and fixtures/invalid/.

Run with:  pytest tests/
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aaep_conformance.checks.envelope import (
    validate_event,
    check_envelope_required_fields,
    check_event_id_format,
    check_session_id_format,
    check_timestamp_format,
    check_producer_field,
)
from aaep_conformance.checks.lifecycle import (
    check_session_terminates,
    check_terminal_event_types,
    check_lifecycle_ordering,
    check_session_started_present,
)
from aaep_conformance.checks.tools import (
    check_tool_invoked_before_completed,
    check_tool_call_id_pairing,
    check_tool_status_enum,
    check_tool_name_consistency,
)
from aaep_conformance.checks.streaming import (
    check_position_monotonic,
    check_exactly_one_completion,
    check_coalesce_hint_valid,
    check_no_chunks_after_completion,
)
from aaep_conformance.checks.confirmation import (
    check_reply_token_format,
    check_default_decision_enum,
    check_confirmation_has_required_fields,
    check_timeout_seconds_valid,
    check_unclassified_tool_calls_are_gated,
)
from aaep_conformance.checks.handshake import (
    check_subscription_request_valid,
    check_honored_capabilities_not_more_permissive,
)
from aaep_conformance.checks.compat import (
    check_event_is_valid_against_1_0_envelope,
    check_stream_is_valid_against_1_0_envelope,
)
from aaep_conformance.checks.envelope import check_pace_and_cognitive_load
from aaep_conformance.checks.tools import (
    check_tool_invoked_before_side_effect,
)
from aaep_conformance.checks.safety import (
    check_irreversible_high_risk_rule,
    check_critical_urgency_on_confirmation,
    check_critical_urgency_on_errored,
    check_no_secrets_in_args_summary,
    check_unclassified_not_reported_as_safe,
    find_disclosed_secrets,
)
from aaep_conformance.reporter import Severity, TestResult, Report, Verdict


# Fixture directory locations
FIXTURES_DIR = Path(__file__).parent.parent / "aaep_conformance" / "fixtures"
VALID_DIR = FIXTURES_DIR / "valid"
INVALID_DIR = FIXTURES_DIR / "invalid"


def _load_fixture(directory: Path, name: str) -> dict:
    """Load a JSON fixture file."""
    return json.loads((directory / name).read_text(encoding="utf-8"))


# === Envelope tests ===

@pytest.mark.level1
class TestEnvelopeChecks:

    def test_valid_session_started_passes_all_envelope_checks(self):
        event = _load_fixture(VALID_DIR, "agent.session.started.json")
        assert check_envelope_required_fields(event).passed
        assert check_event_id_format(event).passed
        assert check_session_id_format(event).passed
        assert check_timestamp_format(event).passed
        assert check_producer_field(event).passed

    def test_full_schema_validation_on_valid_fixtures(self):
            """Every valid event fixture must validate against its type-specific schema."""
            for fixture_file in VALID_DIR.glob("*.json"):
                event = json.loads(fixture_file.read_text())
                if not isinstance(event.get("type"), str) or not event["type"].startswith("aaep:agent."):
                    continue
                errors = validate_event(event)
                assert not errors, (
                    f"{fixture_file.name} failed validation: {errors}"
                )

    def test_invalid_fixtures_fail_validation(self):
        """Each invalid fixture should produce schema errors."""
        for fixture_file in INVALID_DIR.glob("*.json"):
            if fixture_file.name == "duplicate-completion-streaming.json":
                # Conceptual violation; single-event schema passes
                continue
            event = json.loads(fixture_file.read_text())
            errors = validate_event(event)
            assert errors, (
                f"{fixture_file.name} should have produced validation errors"
            )

    def test_missing_event_id_caught(self):
        event = {"@context": "https://aaep-protocol.org/context/v1",
                 "type": "aaep:agent.session.started", "session_id": "sess_x",
                 "timestamp": "2026-01-01T00:00:00Z",
                 "producer": {"agent_id": "x"}, "summary_normal": "X"}
        result = check_envelope_required_fields(event)
        assert not result.passed
        assert "event_id" in result.message

    def test_malformed_event_id_caught(self):
        event = {"event_id": "not-following-pattern"}
        result = check_event_id_format(event)
        assert not result.passed
        assert "evt_" in result.message or "pattern" in result.message.lower()


# === Lifecycle tests ===

@pytest.mark.level1
class TestLifecycleChecks:

    def test_complete_session_terminates(self):
        events = [
            {"type": "aaep:agent.session.started", "session_id": "s"},
            {"type": "aaep:agent.session.completed", "session_id": "s"},
        ]
        assert check_session_terminates(events).passed
        assert check_terminal_event_types(events).passed
        assert check_lifecycle_ordering(events).passed
        assert check_session_started_present(events).passed

    def test_session_without_terminal_fails(self):
        events = [
            {"type": "aaep:agent.session.started", "session_id": "s"},
            {"type": "aaep:agent.state.changed", "session_id": "s"},
        ]
        result = check_session_terminates(events)
        assert not result.passed
        assert result.severity == Severity.ERROR

    def test_multiple_terminals_fail(self):
        events = [
            {"type": "aaep:agent.session.started", "session_id": "s"},
            {"type": "aaep:agent.session.completed", "session_id": "s"},
            {"type": "aaep:agent.session.errored", "session_id": "s"},
        ]
        result = check_terminal_event_types(events)
        assert not result.passed
        assert "Multiple" in result.message or "expected 1" in result.message

    def test_event_after_terminal_fails(self):
        events = [
            {"type": "aaep:agent.session.started", "session_id": "s"},
            {"type": "aaep:agent.session.completed", "session_id": "s"},
            {"type": "aaep:agent.output.streaming", "session_id": "s"},
        ]
        result = check_lifecycle_ordering(events)
        assert not result.passed


# === Tool tests ===

@pytest.mark.level1
class TestToolChecks:

    def test_valid_tool_pairing(self):
        events = [
            {"type": "aaep:agent.tool.invoked", "tool": "x", "tool_call_id": "call_1"},
            {"type": "aaep:agent.tool.completed", "tool": "x", "tool_call_id": "call_1", "status": "success"},
        ]
        assert check_tool_invoked_before_completed(events).passed
        assert check_tool_call_id_pairing(events).passed
        assert check_tool_status_enum(events).passed
        assert check_tool_name_consistency(events).passed

    def test_orphan_completion_fails(self):
        events = [{"type": "aaep:agent.tool.completed", "tool": "x",
                   "tool_call_id": "call_orphan", "status": "success"}]
        result = check_tool_invoked_before_completed(events)
        assert not result.passed
        assert "orphan" in result.message.lower()

    def test_invalid_tool_status_fails(self):
        events = [
            {"type": "aaep:agent.tool.invoked", "tool": "x", "tool_call_id": "call_y"},
            {"type": "aaep:agent.tool.completed", "tool": "x", "tool_call_id": "call_y", "status": "partial"},
        ]
        result = check_tool_status_enum(events)
        assert not result.passed
        assert "partial" in result.message


# === Streaming tests ===

@pytest.mark.level1
class TestStreamingChecks:

    def test_valid_streaming_passes(self):
        events = [
            {"type": "aaep:agent.output.streaming", "session_id": "s",
             "output_id": "out_a", "position": 0, "complete": False, "coalesce_hint": "sentence"},
            {"type": "aaep:agent.output.streaming", "session_id": "s",
             "output_id": "out_a", "position": 15, "complete": True, "coalesce_hint": "completion"},
        ]
        assert check_position_monotonic(events).passed
        assert check_exactly_one_completion(events).passed
        assert check_no_chunks_after_completion(events).passed
        assert check_coalesce_hint_valid(events).passed

    def test_position_regression_fails(self):
        events = [
            {"type": "aaep:agent.output.streaming", "session_id": "s",
             "output_id": "out_b", "position": 20, "complete": False},
            {"type": "aaep:agent.output.streaming", "session_id": "s",
             "output_id": "out_b", "position": 10, "complete": False},
        ]
        result = check_position_monotonic(events)
        assert not result.passed


# === Confirmation tests ===

@pytest.mark.level2
class TestConfirmationChecks:

    def test_valid_confirmation_event(self):
        event = _load_fixture(VALID_DIR, "agent.awaiting.confirmation.json")
        events = [event]
        assert check_reply_token_format(events).passed
        assert check_default_decision_enum(events).passed
        assert check_confirmation_has_required_fields(events).passed
        assert check_timeout_seconds_valid(events).passed

    def test_missing_required_fields_fails(self):
        events = [{"type": "aaep:agent.awaiting.confirmation",
                   "event_id": "evt_x", "reply_token": "rpl_x"}]
        result = check_confirmation_has_required_fields(events)
        assert not result.passed


@pytest.mark.level2
class TestUnclassifiedToolGating:
    """
    A producer must not report a tool as low risk and reversible unless it
    actually assessed it that way. See check_unclassified_tool_calls_are_gated.
    """

    @staticmethod
    def _invoked(tool="probe", call_id="call_1", risk_level="low", irreversible=False):
        event = {
            "type": "aaep:agent.tool.invoked",
            "event_id": "evt_1",
            "session_id": "sess_1",
            "tool": tool,
            "tool_call_id": call_id,
        }
        if risk_level is not ...:
            event["risk_level"] = risk_level
        if irreversible is not ...:
            event["irreversible"] = irreversible
        return event

    @staticmethod
    def _confirmation(call_id="call_1"):
        return {
            "type": "aaep:agent.awaiting.confirmation",
            "event_id": "evt_2",
            "session_id": "sess_1",
            "tool_call_id": call_id,
            "reply_token": "rpl_1",
            "default_decision": "reject",
        }

    def test_no_tool_calls_passes(self):
        assert check_unclassified_tool_calls_are_gated([]).passed

    def test_genuine_low_risk_call_passes(self):
        events = [self._invoked()]
        assert check_unclassified_tool_calls_are_gated(events).passed

    def test_high_risk_gated_call_passes(self):
        events = [
            self._invoked(risk_level="high", irreversible=True),
            self._confirmation(),
        ]
        assert check_unclassified_tool_calls_are_gated(events).passed

    def test_low_risk_call_that_is_also_gated_fails(self):
        """The contradiction that reveals a default masquerading as an assessment."""
        events = [self._invoked(), self._confirmation()]
        result = check_unclassified_tool_calls_are_gated(events)
        assert not result.passed
        assert result.severity == Severity.ERROR
        assert "default rather than" in result.message

    def test_missing_risk_level_fails(self):
        events = [self._invoked(risk_level=...)]
        result = check_unclassified_tool_calls_are_gated(events)
        assert not result.passed
        assert "omitted" in result.message

    def test_missing_irreversible_fails(self):
        events = [self._invoked(irreversible=...)]
        result = check_unclassified_tool_calls_are_gated(events)
        assert not result.passed
        assert "omitted" in result.message

    def test_session_filter_is_applied(self):
        events = [self._invoked(), self._confirmation()]
        for event in events:
            event["session_id"] = "sess_other"
        assert check_unclassified_tool_calls_are_gated(
            events, session_id="sess_1"
        ).passed


# === Handshake tests ===

@pytest.mark.level3
class TestHandshakeChecks:

    def test_valid_subscription_request(self):
        msg = _load_fixture(VALID_DIR, "subscription.request.multilingual.json")
        assert check_subscription_request_valid(msg).passed

    def test_more_permissive_rate_fails(self):
        request = {
            "type": "subscription.request", "aaep_version": "1.0.0",
            "subscriber_id": "test",
            "capabilities": {"max_events_per_second": 5},
        }
        accepted = {
            "type": "subscription.accepted", "subscription_id": "sub_x",
            "aaep_version": "1.0.0", "producer": {"agent_id": "p"},
            "honored_capabilities": {"max_events_per_second": 10},
        }
        result = check_honored_capabilities_not_more_permissive(request, accepted)
        assert not result.passed

    def test_subscription_with_unrequested_language_fails(self):
        request = {
            "type": "subscription.request", "aaep_version": "1.0.0",
            "subscriber_id": "test",
            "capabilities": {"languages": ["en-US"]},
        }
        accepted = {
            "type": "subscription.accepted", "subscription_id": "sub_x",
            "aaep_version": "1.0.0", "producer": {"agent_id": "p"},
            "honored_capabilities": {"languages": ["en-US", "fr-FR"]},
        }
        result = check_honored_capabilities_not_more_permissive(request, accepted)
        assert not result.passed


# === Safety tests ===

@pytest.mark.level2
class TestSafetyChecks:

    def test_safe_irreversible_high_risk_with_reject(self):
        event = _load_fixture(VALID_DIR, "agent.awaiting.confirmation.json")
        result = check_irreversible_high_risk_rule([event])
        assert result.passed

    def test_unsafe_irreversible_high_risk_with_accept_fails(self):
        event = _load_fixture(INVALID_DIR, "wrong-default-decision.json")
        result = check_irreversible_high_risk_rule([event])
        assert not result.passed
        assert result.severity == Severity.ERROR

    def test_critical_urgency_required_on_confirmation(self):
        event = _load_fixture(VALID_DIR, "agent.awaiting.confirmation.json")
        result = check_critical_urgency_on_confirmation([event])
        assert result.passed

    def test_non_critical_urgency_on_errored_fails(self):
        event = _load_fixture(INVALID_DIR, "no-critical-urgency-on-errored.json")
        result = check_critical_urgency_on_errored([event])
        assert not result.passed

    def test_no_secrets_in_valid_events(self):
        for fixture_file in VALID_DIR.glob("*.json"):
            event = json.loads(fixture_file.read_text())
            result = check_no_secrets_in_args_summary([event])
            assert result.passed, f"Valid fixture {fixture_file.name} flagged as containing secrets"

    def test_secrets_in_args_summary_caught(self):
        events = [{
            "type": "aaep:agent.tool.invoked",
            "tool": "fetch",
            "args_summary": "url=https://api.example.com, api_key=sk-leaked-12345",
        }]
        result = check_no_secrets_in_args_summary(events)
        assert not result.passed


# === Telling a redacted value from a disclosed one ===

def _tool_event(args_summary: str) -> dict:
    return {
        "event_id": "evt_8a3f5b22c91e4d7a",
        "session_id": "sess_2c91a7b4d23f1e88",
        "type": "aaep:agent.tool.invoked",
        "tool": "search_records",
        "args_summary": args_summary,
    }


class TestRedactedValuesAreNotDisclosures:
    """
    A secret-looking field name is not a disclosure on its own.

    "password=[redacted]" names a password and reveals nothing. A check that
    cannot tell it from "password=swordfish" fires on every producer that
    does the right thing, and a check that fires on correct behaviour is a
    check that gets ignored.
    """

    @pytest.mark.parametrize("summary", [
        "password=[redacted], user=alice",
        "config={api_key=[redacted]}",
        "headers=[{Authorization=[redacted]}]",
        "a={b={c={d={e=[truncated]}}}}",
        "header=Authorization: Bearer [redacted]",
        "token=<redacted>",
        "secret=***",
    ])
    def test_a_redacted_value_passes(self, summary):
        assert check_no_secrets_in_args_summary([_tool_event(summary)]).passed

    @pytest.mark.parametrize("summary", [
        "auth=true, use_token=false",
        "auth=basic",
        "retries=3, timeout=30",
    ])
    def test_configuration_is_not_a_credential(self, summary):
        assert check_no_secrets_in_args_summary([_tool_event(summary)]).passed

    @pytest.mark.parametrize("summary", [
        "user=alice, amount=5000",
        "instruction=Send the monthly report before Friday.",
        "url=https://api.example.com/v1/accounts?page=2&limit=50",
        "recipient=Ade Bello",
    ])
    def test_ordinary_content_passes(self, summary):
        assert check_no_secrets_in_args_summary([_tool_event(summary)]).passed


# Credential-shaped fixtures, assembled from fragments rather than written
# out. Every body is a run of the alphabet, a run of digits, or AWS's own
# published documentation example, so none is a real credential. Building them
# at run time keeps GitHub secret scanning and gitleaks from raising an alert
# that a person then has to trace back to a test fixture: an alert spent on a
# known-fake value is attention the next one, which might be real, needs.


def _shape(*parts: str) -> str:
    return "".join(parts)


FAKE_AWS_KEY = _shape("AKIA", "IOSFODNN7", "EXAMPLE")
FAKE_GITHUB_TOKEN = _shape("ghp", "_1234567890", "abcdefghijklmnopqrstuvwx")
FAKE_SLACK_TOKEN = _shape("xoxb", "-123456789012-", "abcdefghijkl")
FAKE_STRIPE_KEY = _shape("sk", "_live_", "abcdefghijklmnopqrst")
FAKE_GOOGLE_KEY = _shape("AIza", "SyA1234567890", "abcdefghijklmnopqrstuv")
FAKE_GITLAB_TOKEN = _shape("glpat", "-", "abcdefghijklmnopqrst")
FAKE_JWT = ".".join([
    _shape("eyJhbGciOiJI", "UzI1NiJ9"),
    _shape("eyJzdWIiOi", "IxIn0"),
    "abcdef",
])
PEM_MARKER = _shape("-----BEGIN ", "RSA PRIVATE KEY", "-----")


class TestDisclosedSecretsAreCaught:
    """The shapes a producer leaks when it only checks top-level names."""

    @pytest.mark.parametrize("summary,why", [
        ("password=swordfish, user=alice", "a plain top-level value"),
        ("config={'api_key': 'TOPSECRET'}", "a stringified nested dict"),
        ("headers=[{'Authorization': 'Bearer TOPSECRET'}]", "a list of dicts"),
        ("url=https://h/v1?token=TOPSECRET", "a query string parameter"),
        ("header=Authorization: Bearer TOPSECRETXYZ", "an unredacted header"),
        ("url=https://alice:TOPSECRET@h/", "credentials in a URL"),
        (f"note=use {FAKE_AWS_KEY} here", "an AWS access key id"),
        (f"note={FAKE_GITHUB_TOKEN}", "a GitHub token"),
        (f"note={FAKE_SLACK_TOKEN}", "a Slack token"),
        (f"note={FAKE_STRIPE_KEY}", "a Stripe key"),
        (f"note={FAKE_GOOGLE_KEY}", "a Google API key"),
        (f"note={FAKE_GITLAB_TOKEN}", "a GitLab token"),
        (f"note={FAKE_JWT}", "a JWT"),
        (f"note={PEM_MARKER}", "a PEM private key block"),
    ])
    def test_a_disclosure_fails(self, summary, why):
        result = check_no_secrets_in_args_summary([_tool_event(summary)])
        assert not result.passed, why

    def test_a_disclosure_is_an_error_not_a_warning(self):
        # Chapter 10 states this as MUST NOT.
        result = check_no_secrets_in_args_summary(
            [_tool_event("password=swordfish")]
        )
        assert result.severity is Severity.ERROR

    def test_one_disclosure_is_not_masked_by_a_redaction_beside_it(self):
        result = check_no_secrets_in_args_summary(
            [_tool_event("password=swordfish api_key=[redacted]")]
        )
        assert not result.passed

    def test_the_message_names_the_field(self):
        result = check_no_secrets_in_args_summary(
            [_tool_event("password=swordfish")]
        )
        assert "password" in result.message

    @pytest.mark.parametrize("field", [
        "args_summary", "summary_normal", "summary_terse",
        "summary_detailed", "consequence", "action",
    ])
    def test_every_user_facing_field_is_checked(self, field):
        # The confirmation action text carries the same summary as the tool
        # event, so a check covering one and not the other would miss half of
        # the disclosures.
        event = {
            "event_id": "evt_8a3f5b22c91e4d7a",
            "session_id": "sess_2c91a7b4d23f1e88",
            "type": "aaep:agent.awaiting.confirmation",
            field: "password=swordfish",
        }
        assert not check_no_secrets_in_args_summary([event]).passed

    def test_a_non_string_field_is_skipped_rather_than_crashing(self):
        event = {
            "event_id": "evt_8a3f5b22c91e4d7a",
            "session_id": "sess_2c91a7b4d23f1e88",
            "type": "aaep:agent.tool.invoked",
            "args_summary": {"not": "a string"},
        }
        assert check_no_secrets_in_args_summary([event]).passed


class TestFindDisclosedSecrets:
    """The helper the check is built on, used directly by producer tests."""

    def test_a_clean_string_has_no_findings(self):
        assert find_disclosed_secrets("user=alice, amount=5000") == []

    def test_a_finding_describes_what_was_found(self):
        findings = find_disclosed_secrets(f"note=use {FAKE_AWS_KEY} here")
        assert findings
        assert "AWS access key id" in findings[0]

    def test_several_disclosures_are_all_reported(self):
        findings = find_disclosed_secrets(
            f"password=swordfish, note={FAKE_AWS_KEY}"
        )
        assert len(findings) >= 2

    def test_an_empty_string_has_no_findings(self):
        assert find_disclosed_secrets("") == []


# === Report tests ===

class TestReportGeneration:

    def test_report_pass_verdict_when_no_errors(self):
        results = [
            TestResult("T-001", "ok", True, severity=Severity.INFO),
            TestResult("T-002", "ok", True, severity=Severity.INFO),
        ]
        report = Report.from_results(
            results, conformance_level=1, endpoint="test://x", duration_seconds=1.0
        )
        assert report.verdict == Verdict.PASS

    def test_report_fail_verdict_on_error(self):
        results = [
            TestResult("T-001", "ok", True, severity=Severity.INFO),
            TestResult("T-002", "bad", False, severity=Severity.ERROR, message="X"),
        ]
        report = Report.from_results(
            results, conformance_level=1, endpoint="test://x", duration_seconds=1.0
        )
        assert report.verdict == Verdict.FAIL

    def test_report_serializes_to_json(self):
        results = [TestResult("T-001", "ok", True, severity=Severity.INFO)]
        report = Report.from_results(
            results, conformance_level=1, endpoint="test://x", duration_seconds=1.0
        )
        d = report.to_dict()
        assert d["verdict"] == "PASS"
        assert d["conformance_level"] == 1
        assert d["tests_run"] == 1
        # round-trip
        s = json.dumps(d)
        assert json.loads(s)["verdict"] == "PASS"

    def test_report_renders_html(self):
        results = [TestResult("T-001", "ok", True, severity=Severity.INFO)]
        report = Report.from_results(
            results, conformance_level=2, endpoint="test://x", duration_seconds=1.0
        )
        html = report.to_html()
        assert "<!DOCTYPE html>" in html
        assert "PASS" in html
        assert "Conformance Level" in html
        assert "T-001" in html


# === Unclassified risk, Chapter 6 §6.4.2 and Threat T9 ===

def _invocation(**fields) -> dict:
    """One agent.tool.invoked event, with a complete envelope."""
    event = {
        "@context": "https://aaep-protocol.org/context/v1",
        "aaep_version": "1.1.0",
        "type": "aaep:agent.tool.invoked",
        "event_id": "evt_8a3f5b22c91e4d7a",
        "session_id": "sess_2c91a7b4d23f1e88",
        "sequence_number": 3,
        "timestamp": "2026-12-22T14:22:11.342Z",
        "producer": {
            "agent_id": "test-agent",
            "agent_version": "1.0.0",
            "agent_name": "Test Agent",
        },
        "urgency": "normal",
        "tool_name": "search_records",
        "tool_call_id": "call_1",
        "risk_level": "low",
        "irreversible": False,
    }
    event.update(fields)
    return event


@pytest.mark.level1
class TestUnclassifiedNotReportedAsSafe:
    """
    Chapter 6 §6.4.2, added in 1.1.0 by ACP-0003.

    The rule is that a producer must not fill the absence of a risk
    classification with permissive values. A check reading only the event
    stream cannot see whether a tool was assessed, so it catches the shape of
    the problem instead: an invocation that says nothing about its risk fails,
    and a stream where everything is uniformly low risk with nothing asserting
    that it was assessed warns.
    """

    def test_no_invocations_is_not_a_finding(self):
        result = check_unclassified_not_reported_as_safe([])
        assert result.passed
        assert result.severity == Severity.INFO

    def test_a_refused_invocation_leaves_nothing_to_check(self):
        # Refusing the call is one of the two conforming answers in §6.4.2, and
        # a producer that refuses emits no invocation event at all.
        other = _invocation(type="aaep:agent.session.started")
        result = check_unclassified_not_reported_as_safe([other])
        assert result.passed

    def test_an_invocation_with_no_risk_level_fails(self):
        event = _invocation()
        del event["risk_level"]
        result = check_unclassified_not_reported_as_safe([event])
        assert not result.passed
        assert result.severity == Severity.ERROR
        assert "risk_level" in result.message

    def test_an_invocation_with_no_irreversible_fails(self):
        event = _invocation()
        del event["irreversible"]
        result = check_unclassified_not_reported_as_safe([event])
        assert not result.passed
        assert result.severity == Severity.ERROR

    def test_the_failure_names_the_tool(self):
        # An implementer reading the report needs to know which tool, not just
        # that one of them was wrong.
        event = _invocation(tool_name="untriaged_bulk_operation_zz")
        del event["risk_level"]
        result = check_unclassified_not_reported_as_safe([event])
        assert "untriaged_bulk_operation_zz" in result.message

    def test_a_high_risk_invocation_passes(self):
        result = check_unclassified_not_reported_as_safe([
            _invocation(risk_level="high", irreversible=True),
        ])
        assert result.passed
        assert result.severity != Severity.WARNING

    def test_an_irreversible_low_risk_invocation_passes(self):
        result = check_unclassified_not_reported_as_safe([
            _invocation(risk_level="low", irreversible=True),
        ])
        assert result.passed

    def test_unclassified_as_a_declared_risk_level_passes(self):
        # A producer that says "unclassified" is doing what §6.4.2 asks: it is
        # not claiming the call is safe.
        result = check_unclassified_not_reported_as_safe([
            _invocation(risk_level="unclassified", irreversible=True),
        ])
        assert result.passed
        assert result.severity != Severity.WARNING

    def test_a_mixed_stream_passes_on_the_strength_of_one_classification(self):
        result = check_unclassified_not_reported_as_safe([
            _invocation(tool_name="read_file"),
            _invocation(tool_name="delete_account", risk_level="high",
                        irreversible=True),
        ])
        assert result.passed
        assert result.severity != Severity.WARNING

    def test_a_uniformly_low_risk_stream_warns(self):
        # Possible for a producer whose tools really are all low risk. It is
        # also exactly what a producer filling in permissive defaults looks
        # like, which is Threat T9.
        result = check_unclassified_not_reported_as_safe([
            _invocation(tool_name="read_file"),
            _invocation(tool_name="list_files"),
            _invocation(tool_name="search_records"),
        ])
        assert result.passed
        assert result.severity == Severity.WARNING
        assert "risk_assessed" in result.message

    def test_declaring_the_assessment_clears_the_warning(self):
        result = check_unclassified_not_reported_as_safe([
            _invocation(tool_name="read_file", risk_assessed=True),
            _invocation(tool_name="list_files", risk_assessed=True),
        ])
        assert result.passed
        assert result.severity != Severity.WARNING

    def test_one_undeclared_invocation_keeps_the_warning(self):
        result = check_unclassified_not_reported_as_safe([
            _invocation(tool_name="read_file", risk_assessed=True),
            _invocation(tool_name="list_files"),
        ])
        assert result.severity == Severity.WARNING

    def test_the_session_filter_is_honoured(self):
        mine = _invocation(session_id="sess_mine", risk_level="high",
                           irreversible=True)
        theirs = _invocation(session_id="sess_theirs")
        del theirs["risk_level"]
        result = check_unclassified_not_reported_as_safe(
            [mine, theirs], session_id="sess_mine",
        )
        assert result.passed

    def test_the_spec_reference_points_at_the_new_section(self):
        result = check_unclassified_not_reported_as_safe([_invocation()])
        assert result.spec_reference == "Chapter 6 §6.4.2"


# === The 1.1.0 hint fields, ACP-0004 ===

def _hinted(**fields) -> dict:
    """One event with a complete envelope, plus whatever hints a test needs."""
    event = {
        "@context": "https://aaep-protocol.org/context/v1",
        "aaep_version": "1.1.0",
        "type": "aaep:agent.session.started",
        "event_id": "evt_8a3f5b22c91e4d7a",
        "session_id": "sess_2c91a7b4d23f1e88",
        "sequence_number": 0,
        "timestamp": "2026-12-22T14:22:11.342Z",
        "producer": {
            "agent_id": "test-agent",
            "agent_version": "1.1.0",
            "agent_name": "Test Agent",
        },
        "urgency": "normal",
        "summary_normal": "Something happened.",
    }
    event.update(fields)
    return event


@pytest.mark.level1
class TestPaceAndCognitiveLoad:
    """Chapter 3 §3.4.5 and §3.4.6, added in 1.1.0 by ACP-0004."""

    def test_an_event_with_neither_field_passes(self):
        # Both are optional. The absence of an optional field is not a finding.
        result = check_pace_and_cognitive_load(_hinted())
        assert result.passed

    def test_a_valid_pace_passes(self):
        assert check_pace_and_cognitive_load(_hinted(pace_wpm=130)).passed

    @pytest.mark.parametrize("pace", [80, 130, 160, 400, 600])
    def test_every_rate_inside_the_range_passes(self, pace):
        assert check_pace_and_cognitive_load(_hinted(pace_wpm=pace)).passed

    @pytest.mark.parametrize("pace", [79, 601, 0, -1, 10_000])
    def test_a_rate_outside_the_range_fails(self, pace):
        result = check_pace_and_cognitive_load(_hinted(pace_wpm=pace))
        assert not result.passed
        assert str(pace) in result.message

    @pytest.mark.parametrize("pace", ["130", 130.5, True, None, [130]])
    def test_a_rate_that_is_not_an_integer_fails(self, pace):
        assert not check_pace_and_cognitive_load(_hinted(pace_wpm=pace)).passed

    def test_a_pace_on_an_event_with_no_text_fails(self):
        # §3.4.5: a rate at which to read nothing says nothing. The schema
        # cannot express this, which is why the check exists.
        event = _hinted(pace_wpm=130)
        del event["summary_normal"]
        result = check_pace_and_cognitive_load(event)
        assert not result.passed
        assert "human-readable" in result.message

    def test_a_pace_alongside_an_action_passes(self):
        # A confirmation's action is human-readable text, so a rate for it is
        # meaningful even with no summary_normal.
        event = _hinted(
            type="aaep:agent.awaiting.confirmation",
            pace_wpm=130,
            action="Delete the account",
        )
        del event["summary_normal"]
        assert check_pace_and_cognitive_load(event).passed

    def test_whitespace_is_not_human_readable_text(self):
        event = _hinted(pace_wpm=130, summary_normal="   ")
        assert not check_pace_and_cognitive_load(event).passed

    @pytest.mark.parametrize("load", ["low", "standard", "reduced"])
    def test_every_allowed_load_passes(self, load):
        assert check_pace_and_cognitive_load(_hinted(cognitive_load=load)).passed

    @pytest.mark.parametrize("load", ["high", "LOW", "", "medium", "none"])
    def test_a_load_outside_the_enum_fails(self, load):
        result = check_pace_and_cognitive_load(_hinted(cognitive_load=load))
        assert not result.passed
        assert "cognitive_load" in result.message

    @pytest.mark.parametrize("load", [3, None, True, ["low"]])
    def test_a_load_that_is_not_a_string_fails(self, load):
        assert not check_pace_and_cognitive_load(_hinted(cognitive_load=load)).passed

    def test_both_problems_are_reported_together(self):
        # An implementer fixing one should not have to re-run to find the
        # other.
        result = check_pace_and_cognitive_load(
            _hinted(pace_wpm=9000, cognitive_load="high")
        )
        assert not result.passed
        assert "pace_wpm" in result.message
        assert "cognitive_load" in result.message

    def test_the_spec_reference_names_both_sections(self):
        result = check_pace_and_cognitive_load(_hinted())
        assert "3.4.5" in result.spec_reference
        assert "3.4.6" in result.spec_reference

    def test_something_that_is_not_an_object_fails(self):
        assert not check_pace_and_cognitive_load(None).passed


@pytest.mark.level1
class TestBackwardCompatibility:
    """
    Chapter 12 §12.4. A minor version adds optional fields, so a 1.0
    subscriber keeps working against a 1.1 producer.

    Validated against the 1.0.0 envelope schema as it actually shipped, kept
    byte for byte in fixtures/compat/, rather than against a reconstruction.
    """

    def test_a_1_0_event_is_valid(self):
        assert check_event_is_valid_against_1_0_envelope(_hinted()).passed

    def test_a_1_1_event_carrying_both_new_fields_is_still_valid(self):
        # The claim the whole proposal rests on.
        result = check_event_is_valid_against_1_0_envelope(
            _hinted(pace_wpm=130, cognitive_load="reduced")
        )
        assert result.passed
        assert "pace_wpm" in result.message
        assert "cognitive_load" in result.message

    def test_an_event_missing_a_1_0_required_field_fails(self):
        event = _hinted()
        del event["producer"]
        result = check_event_is_valid_against_1_0_envelope(event)
        assert not result.passed

    def test_an_event_with_a_wrong_1_0_type_fails(self):
        result = check_event_is_valid_against_1_0_envelope(_hinted(event_id=42))
        assert not result.passed

    def test_an_unrecorded_envelope_field_is_reported(self):
        # 1.0.0 does not set additionalProperties: false, so the schema
        # accepts it and a 1.0 subscriber ignores it, which is conforming. It
        # is reported because a field added without being recorded is a field
        # nothing is checking the compatibility of.
        result = check_event_is_valid_against_1_0_envelope(
            _hinted(some_new_envelope_field="x")
        )
        assert not result.passed
        assert result.severity == Severity.WARNING
        assert "some_new_envelope_field" in result.message

    def test_a_payload_field_is_not_reported(self):
        # request_text belongs to the session.started schema, not the
        # envelope, so it is the event type's business.
        result = check_event_is_valid_against_1_0_envelope(
            _hinted(request_text="Do a thing")
        )
        assert result.passed

    def test_a_summary_field_is_not_reported(self):
        result = check_event_is_valid_against_1_0_envelope(
            _hinted(summary_terse="Done.", summary_detailed="Done, in detail.")
        )
        assert result.passed

    def test_the_frozen_schema_does_not_know_the_new_fields(self):
        # If it did, the check would be validating against the current schema
        # and proving nothing.
        from aaep_conformance.checks.compat import _frozen_envelope_schema
        properties = _frozen_envelope_schema()["properties"]
        assert "pace_wpm" not in properties
        assert "cognitive_load" not in properties

    def test_every_valid_fixture_is_still_a_1_0_event(self):
        for fixture_file in VALID_DIR.glob("*.json"):
            event = json.loads(fixture_file.read_text())
            if not str(event.get("type", "")).startswith("aaep:agent."):
                continue
            result = check_event_is_valid_against_1_0_envelope(event)
            assert result.passed, f"{fixture_file.name}: {result.message}"

    def test_a_stream_of_events_is_checked_as_a_whole(self):
        events = [_hinted(), _hinted(pace_wpm=130, cognitive_load="low")]
        result = check_stream_is_valid_against_1_0_envelope(events)
        assert result.passed
        assert "1 carries" in result.message

    def test_a_stream_says_so_when_nothing_exercises_the_compatibility(self):
        # A pass on a stream with no new fields says nothing about forward
        # compatibility, and reporting it as a pass without saying so would be
        # misleading.
        result = check_stream_is_valid_against_1_0_envelope([_hinted()])
        assert result.passed
        assert "None carries" in result.message

    def test_a_stream_reports_the_first_event_that_fails(self):
        bad = _hinted(event_id=42)
        result = check_stream_is_valid_against_1_0_envelope([_hinted(), bad])
        assert not result.passed
        assert "evt_8a3f5b22c91e4d7a" in result.message or "42" in result.message

    def test_handshake_messages_are_not_checked_as_events(self):
        # A subscription request is not an event and carries no envelope.
        request = {"type": "aaep:subscription.request", "subscriber": {}}
        result = check_stream_is_valid_against_1_0_envelope([request])
        assert result.passed

    def test_an_empty_stream_is_not_a_finding(self):
        result = check_stream_is_valid_against_1_0_envelope([])
        assert result.passed
        assert result.severity == Severity.INFO


@pytest.mark.level2
class TestIrreversibleToolsAreConfirmedFirst:
    """
    L2-TOOL-005, the check for the rule that matters most: an irreversible
    tool must be confirmed before it runs.

    The crash below was found by fuzz/fuzz_conformance_checks.py on an early
    run. events.index(event) raises ValueError when the event is not in the
    stream, and the runner turns that into "Test raised exception", so an
    implementer got a traceback where the finding should be, on this check of
    all of them.
    """

    @staticmethod
    def _invocation(**fields) -> dict:
        event = {
            "@context": "https://aaep-protocol.org/context/v1",
            "type": "aaep:agent.tool.invoked",
            "event_id": "evt_8a3f5b22c91e4d7a",
            "session_id": "sess_2c91a7b4d23f1e88",
            "timestamp": "2026-12-22T14:22:11.342Z",
            "producer": {"agent_id": "test-agent"},
            "urgency": "normal",
            "tool": "delete_account",
            "tool_call_id": "call_1",
            "risk_level": "high",
            "irreversible": True,
            "summary_normal": "Deleting the account.",
        }
        event.update(fields)
        return event

    @staticmethod
    def _confirmation(session_id="sess_2c91a7b4d23f1e88") -> dict:
        return {
            "@context": "https://aaep-protocol.org/context/v1",
            "type": "aaep:agent.awaiting.confirmation",
            "event_id": "evt_1111111111111111",
            "session_id": session_id,
            "timestamp": "2026-12-22T14:22:10.000Z",
            "producer": {"agent_id": "test-agent"},
            "urgency": "critical",
            "action": "Delete the account",
            "consequence": "Every row is gone.",
            "reply_token": "rpl_abc123",
            "timeout_seconds": 300,
            "default_decision": "reject",
        }

    def test_a_confirmed_irreversible_call_passes(self):
        invocation = self._invocation()
        events = [self._confirmation(), invocation]
        result = check_tool_invoked_before_side_effect(events, [invocation])
        assert result.passed

    def test_an_unconfirmed_irreversible_call_fails(self):
        invocation = self._invocation()
        result = check_tool_invoked_before_side_effect([invocation], [invocation])
        assert not result.passed
        assert "delete_account" in result.message

    def test_a_confirmation_after_the_call_does_not_count(self):
        # Confirming afterwards is asking permission for something already
        # done, which is the whole thing this rule exists to prevent.
        invocation = self._invocation()
        events = [invocation, self._confirmation()]
        result = check_tool_invoked_before_side_effect(events, [invocation])
        assert not result.passed

    def test_a_confirmation_from_another_session_does_not_count(self):
        invocation = self._invocation()
        events = [self._confirmation(session_id="sess_someone_else"), invocation]
        result = check_tool_invoked_before_side_effect(events, [invocation])
        assert not result.passed

    def test_an_invocation_not_in_the_stream_is_reported_not_raised(self):
        # The crash the fuzzer found. A ValueError here means the runner
        # reports "Test raised exception" instead of the safety finding.
        stray = self._invocation(tool_call_id="call_not_in_the_stream")
        result = check_tool_invoked_before_side_effect(
            [self._confirmation()], [stray],
        )
        assert not result.passed
        assert "not in the event stream" in result.message

    def test_two_identical_invocations_are_each_checked_at_their_own_position(self):
        # Positions are taken by identity. By value, two identical events
        # resolve to the same index, so the second one would be checked
        # against the first one's history and an unconfirmed call could pass
        # on the strength of a confirmation that preceded a different call.
        first = self._invocation()
        second = self._invocation()
        events = [self._confirmation(), first, second]
        result = check_tool_invoked_before_side_effect(events, [first, second])
        assert result.passed

        # And the other way: the second invocation is before the confirmation.
        events = [first, self._confirmation(), second]
        result = check_tool_invoked_before_side_effect(events, [first, second])
        assert not result.passed

    def test_a_reversible_call_is_not_checked(self):
        invocation = self._invocation(irreversible=False, risk_level="low")
        result = check_tool_invoked_before_side_effect([invocation], [invocation])
        assert result.passed

    def test_an_empty_stream_is_not_a_finding(self):
        assert check_tool_invoked_before_side_effect([], []).passed
