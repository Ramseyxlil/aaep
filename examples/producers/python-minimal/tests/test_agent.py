# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the python-minimal AAEP producer example.

Verifies that the emitter produces valid AAEP events, the AgentLoop runs
cleanly end-to-end, the safety rules are enforced, and terminal events
are emitted on all paths (success, error, cancellation).

Run with:  pytest tests/
"""

from __future__ import annotations

import asyncio
import logging
import re

import pytest

from aaep_minimal_producer.agent import AgentLoop, ToolDescriptor
from aaep_minimal_producer.emitter import (
    AAEPEmitter,
    StreamCoalescer,
    classify_error_category,
    classify_risk,
    is_classified,
    make_id,
    MAX_ARGS_DEPTH,
    redact_secret_patterns,
    safe_args_summary,
)


# === make_id tests ===

class TestMakeId:

    def test_event_id_format(self):
        eid = make_id("evt")
        assert re.match(r"^evt_[A-Za-z0-9]{1,64}$", eid)

    def test_session_id_format(self):
        sid = make_id("sess")
        assert re.match(r"^sess_[A-Za-z0-9]{1,64}$", sid)

    def test_reply_token_format(self):
        rt = make_id("rpl")
        assert re.match(r"^rpl_[A-Za-z0-9]{1,64}$", rt)

    def test_ids_are_unique(self):
        ids = {make_id("evt") for _ in range(100)}
        assert len(ids) == 100

    def test_invalid_prefix_rejected(self):
        with pytest.raises(ValueError):
            make_id("Evt")  # uppercase
        with pytest.raises(ValueError):
            make_id("evt_x")  # underscore
        with pytest.raises(ValueError):
            make_id("123")  # digits


# === Helper tests ===

class TestHelpers:

    def test_classify_error_category(self):
        assert classify_error_category(TimeoutError("x")) == "timeout"
        assert classify_error_category(ConnectionError("x")) == "network"
        assert classify_error_category(PermissionError("x")) == "authorization"
        assert classify_error_category(ValueError("x")) == "invalid_input"
        assert classify_error_category(RuntimeError("x")) == "unknown"

    def test_classify_risk_high_irreversible(self):
        risk, irrev = classify_risk("send_email")
        assert risk == "high"
        assert irrev is True

    def test_classify_risk_medium_reversible(self):
        risk, irrev = classify_risk("create_record")
        assert risk == "medium"
        assert irrev is False

    def test_unclassified_tool_fails_closed(self):
        """
        A tool the heuristic does not recognise must come back as high risk
        and irreversible, so the caller's confirmation gate fires. Returning
        low and reversible here is the bug this asserts against: it would
        mean an unexamined tool is assumed safe.
        """
        risk, irrev = classify_risk("frobnicate_widget")
        assert risk == "high"
        assert irrev is True

    def test_unclassified_opt_out_is_explicit_and_warns(self, caplog):
        """The permissive default is still reachable, but only on request."""
        with caplog.at_level(logging.WARNING):
            risk, irrev = classify_risk("frobnicate_widget", allow_unclassified=True)
        assert risk == "low"
        assert irrev is False
        assert any("allow_unclassified" in r.message for r in caplog.records)

    def test_is_classified_reports_heuristic_coverage(self):
        assert is_classified("send_email") is True
        assert is_classified("create_record") is True
        assert is_classified("frobnicate_widget") is False

    def test_safe_args_summary_redacts_secrets(self):
        result = safe_args_summary({
            "url": "https://api.example.com",
            "api_key": "sk-secret-12345",
            "password": "swordfish",
            "user": "alice",
        })
        assert "sk-secret-12345" not in result
        assert "swordfish" not in result
        assert "redacted" in result.lower()
        assert "alice" in result  # non-secret field preserved


# === Secret redaction in nested arguments ===

class TestSafeArgsSummaryNesting:
    """
    A secret under a telling field name has to be withheld wherever it sits,
    not only at the top level.

    This summary is written into args_summary on every tool event and into the
    action text of agent.awaiting.confirmation. Both go to every connected
    subscriber and are routinely written to disk by aaep-capture, so Chapter
    10 of the specification states that no secret may reach them. Nested
    argument shapes such as {"config": {...}}, {"headers": {...}} and
    {"auth": {...}} are ordinary for HTTP and cloud tools, which is what makes
    checking only the outermost names insufficient.
    """

    def test_a_secret_in_a_nested_dict_is_redacted(self):
        result = safe_args_summary({"config": {"api_key": "TOPSECRET"}})
        assert "TOPSECRET" not in result
        assert "redacted" in result.lower()

    def test_a_secret_in_a_list_of_dicts_is_redacted(self):
        result = safe_args_summary(
            {"headers": [{"Authorization": "Bearer TOPSECRET"}]}
        )
        assert "TOPSECRET" not in result

    def test_a_secret_in_a_tuple_of_dicts_is_redacted(self):
        result = safe_args_summary({"headers": ({"x-api-key": "TOPSECRET"},)})
        assert "TOPSECRET" not in result

    def test_a_secret_in_a_set_is_redacted(self):
        result = safe_args_summary({"values": {"Bearer TOPSECRETTOKEN"}})
        assert "TOPSECRETTOKEN" not in result

    def test_a_deeply_nested_secret_is_redacted(self):
        result = safe_args_summary(
            {"a": {"b": {"c": {"password": "TOPSECRET"}}}}
        )
        assert "TOPSECRET" not in result

    def test_a_secret_nested_in_a_list_in_a_dict_is_redacted(self):
        result = safe_args_summary(
            {"request": {"headers": [{"auth": "TOPSECRET"}]}}
        )
        assert "TOPSECRET" not in result

    def test_several_nested_secrets_are_all_redacted(self):
        result = safe_args_summary({
            "config": {"api_key": "SECRETONE"},
            "headers": [{"Authorization": "Bearer SECRETTWO"}],
            "db": {"credentials": {"password": "SECRETTHREE"}},
        })
        for secret in ("SECRETONE", "SECRETTWO", "SECRETTHREE"):
            assert secret not in result

    def test_nesting_does_not_hide_ordinary_values(self):
        # Over-redacting everything would pass every test above while making
        # the summary useless to the person listening to it.
        result = safe_args_summary(
            {"transfer": {"to": "Ade Bello", "amount": 50000}}
        )
        assert "Ade Bello" in result
        assert "50000" in result

    def test_a_nested_structure_is_still_readable(self):
        result = safe_args_summary({"transfer": {"to": "Ade Bello"}})
        assert result == "transfer={to=Ade Bello}"


class TestSafeArgsSummaryDepthLimit:
    """
    The walk stops at MAX_ARGS_DEPTH, and so does the rendering.

    Past the bound the secret-name check is no longer running, so showing the
    value anyway would reintroduce the leak at depth. [truncated] says a value
    was there without saying what it was.
    """

    def test_the_bound_is_four_levels(self):
        assert MAX_ARGS_DEPTH == 4

    def test_a_value_past_the_bound_is_not_shown(self):
        result = safe_args_summary({"a": {"b": {"c": {"d": {"e": "TOPSECRET"}}}}})
        assert "TOPSECRET" not in result
        assert "truncated" in result

    def test_a_secret_past_the_bound_is_not_shown(self):
        result = safe_args_summary(
            {"a": {"b": {"c": {"d": {"password": "TOPSECRET"}}}}}
        )
        assert "TOPSECRET" not in result

    def test_a_value_at_the_bound_is_still_shown(self):
        # The bound has to be a real boundary, not an off-by-one that hides
        # everything useful.
        result = safe_args_summary({"a": {"b": {"c": {"d": "visible"}}}})
        assert "visible" in result

    def test_a_secret_at_the_bound_is_redacted_rather_than_truncated(self):
        result = safe_args_summary({"a": {"b": {"c": {"password": "TOPSECRET"}}}})
        assert "TOPSECRET" not in result
        assert "redacted" in result.lower()

    def test_a_deep_list_is_bounded_too(self):
        result = safe_args_summary({"a": [[[["TOPSECRET"]]]]})
        assert "TOPSECRET" not in result

    def test_a_self_referencing_structure_terminates(self):
        # A framework can hand over a structure with a cycle in it. The depth
        # bound is what stops this recursing until the stack runs out.
        loop: dict[str, object] = {"name": "outer"}
        loop["self"] = loop
        result = safe_args_summary(loop)
        assert "truncated" in result


# Credential-shaped fixtures, assembled from fragments.
#
# These exist so the redaction tests have one example of each shape to strip.
# None is a real credential: every body is a run of the alphabet, a run of
# digits, or AWS's own published documentation example. They are nonetheless
# built at run time from pieces, so that no complete credential-shaped literal
# appears anywhere in the file.
#
# The reason is not secrecy, it is noise. GitHub secret scanning and gitleaks
# both match on shape, so a literal here raises an alert that a human then has
# to trace back to a test fixture. Every such alert spends attention that the
# next one, which might be real, needs. Splitting the string costs nothing and
# removes the alert at the source rather than allowlisting it afterwards.


def _shape(*parts: str) -> str:
    """Join fragments into one credential-shaped string."""
    return "".join(parts)


#: (value, label) for each vendor key shape the redaction must recognise.
VENDOR_KEY_SHAPES = [
    (_shape("AKIA", "IOSFODNN7", "EXAMPLE"), "AWS access key id"),
    (_shape("ASIA", "IOSFODNN7", "EXAMPLE"), "AWS temporary key id"),
    (_shape("ghp", "_1234567890", "abcdefghijklmnopqrstuvwx"),
     "GitHub personal token"),
    (_shape("github", "_pat_11ABCDEFG0", "abcdefghijklmnop"),
     "GitHub fine-grained token"),
    (_shape("xoxb", "-123456789012-", "abcdefghijkl"), "Slack bot token"),
    (_shape("sk", "_live_", "abcdefghijklmnopqrst"), "Stripe secret key"),
    (_shape("rk", "_live_", "abcdefghijklmnopqrst"), "Stripe restricted key"),
    (_shape("AIza", "SyA1234567890", "abcdefghijklmnopqrstuv"),
     "Google API key"),
    (_shape("sk-", "ant-api03-", "abcdefghijklmnopqrstuvwxyz"),
     "sk- style key"),
    (_shape("glpat", "-", "abcdefghijklmnopqrst"), "GitLab token"),
]

#: A JSON Web Token. Three base64url segments, which is the shape that makes
#: one recognisable.
FAKE_JWT = ".".join([
    _shape("eyJhbGciOiJIUzI1", "NiIsInR5cCI6IkpXVCJ9"),
    _shape("eyJzdWIiOiIxMjM0", "NTY3ODkwIn0"),
    _shape("dQw4w9WgXcQ", "dQw4w9WgXcQ"),
])

#: A PEM block. The marker line is what a scanner matches, so it too is built
#: rather than written out.
PEM_MARKER = _shape("-----BEGIN ", "RSA PRIVATE KEY", "-----")
PEM_END = _shape("-----END ", "RSA PRIVATE KEY", "-----")
PEM_BODY = _shape("TOPSECRET", "KEYMATERIAL")
FAKE_PEM = f"{PEM_MARKER}\n{PEM_BODY}\n{PEM_END}"

#: A Basic credential, base64 of "alice:TOPSECRET".
FAKE_BASIC = _shape("YWxpY2U6", "VE9QU0VDUkVU")


class TestSafeArgsSummaryValuePatterns:
    """
    Secrets that travel inside a string value, where no field-name check can
    see them: a token in a query string, an Authorization header value, a
    vendor key under an innocent field name.
    """

    def test_a_bearer_token_in_a_value_is_redacted(self):
        result = safe_args_summary({"header": "Authorization: Bearer TOPSECRETXYZ"})
        assert "TOPSECRETXYZ" not in result
        assert "Bearer" in result  # the shape is still legible

    def test_a_basic_credential_in_a_value_is_redacted(self):
        result = safe_args_summary({"header": f"Basic {FAKE_BASIC}"})
        assert FAKE_BASIC not in result

    def test_a_token_query_parameter_is_redacted(self):
        result = safe_args_summary(
            {"url": "https://api.example.com/v1?token=TOPSECRET&page=2"}
        )
        assert "TOPSECRET" not in result
        assert "page=2" in result  # the rest of the URL survives

    @pytest.mark.parametrize(
        "param", ["token", "key", "api_key", "apikey", "password", "secret",
                  "access_token", "auth", "credential"]
    )
    def test_every_secret_query_parameter_name_is_redacted(self, param):
        result = safe_args_summary({"url": f"https://h/v1?{param}=TOPSECRET"})
        assert "TOPSECRET" not in result

    def test_credentials_in_a_url_are_redacted(self):
        result = safe_args_summary({"url": "https://alice:TOPSECRET@api.example.com/"})
        assert "TOPSECRET" not in result
        assert "alice" in result  # the username is not the secret

    def test_a_nested_query_string_secret_is_redacted(self):
        result = safe_args_summary(
            {"request": {"url": "https://h/v1?access_token=TOPSECRET"}}
        )
        assert "TOPSECRET" not in result

    @pytest.mark.parametrize("value,label", VENDOR_KEY_SHAPES)
    def test_a_recognisable_vendor_key_is_redacted(self, value, label):
        # Under a field name that says nothing, so only the shape of the value
        # gives it away.
        result = safe_args_summary({"note": f"use {value} here"})
        assert value not in result, label

    def test_a_json_web_token_is_redacted(self):
        result = safe_args_summary({"note": FAKE_JWT})
        assert FAKE_JWT not in result
        # The payload segment on its own, in case only the header matched.
        assert FAKE_JWT.split(".")[1] not in result

    def test_a_pem_private_key_is_redacted(self):
        result = safe_args_summary({"note": FAKE_PEM})
        assert PEM_BODY not in result

    def test_ordinary_prose_is_left_alone(self):
        # The value patterns must not fire on text that merely looks technical.
        text = "Send the monthly report to the finance team before Friday."
        result = safe_args_summary({"instruction": text})
        assert text in result

    def test_an_ordinary_url_is_left_alone(self):
        url = "https://api.example.com/v1/accounts?page=2&limit=50"
        result = safe_args_summary({"url": url})
        assert url in result


class TestSafeArgsSummaryInputShapes:
    """The helper runs inside an emitter, so it must not raise on odd input."""

    def test_a_non_dict_argument_set_does_not_raise(self):
        # Adapters pass through whatever their framework handed them.
        result = safe_args_summary([{"api_key": "TOPSECRET"}])
        assert "TOPSECRET" not in result

    def test_none_does_not_raise(self):
        assert safe_args_summary(None) == "None"

    def test_a_bare_string_does_not_raise(self):
        assert "TOPSECRET" not in safe_args_summary("Bearer TOPSECRETXYZ")

    def test_empty_arguments_give_an_empty_summary(self):
        assert safe_args_summary({}) == ""

    def test_bytes_values_are_decoded_and_redacted(self):
        result = safe_args_summary({"body": b"token=TOPSECRET"})
        assert "TOPSECRET" not in result

    def test_a_non_string_key_is_still_checked(self):
        result = safe_args_summary({"outer": {1: "fine", "api_key": "TOPSECRET"}})
        assert "TOPSECRET" not in result
        assert "fine" in result

    def test_the_character_budget_is_respected(self):
        result = safe_args_summary({"note": "x" * 5000}, max_chars=50)
        assert len(result) <= 50

    def test_truncation_happens_after_redaction(self):
        # Cutting the string first could leave the front half of a secret in
        # place, which is still a leak.
        result = safe_args_summary(
            {"note": "Authorization: Bearer TOPSECRETTOKENVALUE" + "x" * 200}
        )
        assert "TOPSECRETTOKENVALUE" not in result
        assert "TOPSECRETTOKEN" not in result


# === Emitter tests ===

class TestAAEPEmitter:

    @pytest.fixture
    def collected_events(self):
        events = []

        def collect(event):
            events.append(event)

        emitter = AAEPEmitter(send_event=collect)
        return emitter, events

    def test_start_session_emits_correctly(self, collected_events):
        emitter, events = collected_events
        sid = emitter.start_session(summary_normal="Test session")

        assert re.match(r"^sess_", sid)
        assert len(events) == 1
        event = events[0]
        assert event["type"] == "aaep:agent.session.started"
        assert event["session_id"] == sid
        assert event["urgency"] == "normal"
        assert event["summary_normal"] == "Test session"
        assert "event_id" in event
        assert event["@context"] == "https://aaep-protocol.org/context/v1"

    def test_error_session_has_critical_urgency(self, collected_events):
        emitter, events = collected_events
        sid = emitter.start_session(summary_normal="Test")
        emitter.error_session(
            session_id=sid,
            error_category="timeout",
            summary_normal="Failed.",
        )
        error_event = events[-1]
        assert error_event["type"] == "aaep:agent.session.errored"
        assert error_event["urgency"] == "critical"
        assert error_event["error_category"] == "timeout"

    def test_confirmation_has_critical_urgency(self, collected_events):
        emitter, events = collected_events
        sid = emitter.start_session(summary_normal="Test")
        emitter.await_confirmation(
            session_id=sid,
            action="Test action",
            consequence="Test consequence",
            risk_level="low",
        )
        conf = events[-1]
        assert conf["type"] == "aaep:agent.awaiting.confirmation"
        assert conf["urgency"] == "critical"

    def test_safety_rule_runtime_enforcement(self, collected_events):
        """Irreversible+high+accept MUST be rejected at runtime."""
        emitter, _ = collected_events
        sid = emitter.start_session(summary_normal="Test")
        with pytest.raises(ValueError, match="default_decision"):
            emitter.await_confirmation(
                session_id=sid,
                action="Delete records",
                consequence="Permanent",
                risk_level="high",
                irreversible=True,
                default_decision="accept",  # ← unsafe combination
            )

    def test_safety_rule_allows_irreversible_low_risk(self, collected_events):
        """Irreversible+low+accept is allowed (not a safety violation)."""
        emitter, events = collected_events
        sid = emitter.start_session(summary_normal="Test")
        # Should not raise
        emitter.await_confirmation(
            session_id=sid,
            action="Mark notification as read",
            consequence="Notification will not appear again",
            risk_level="low",
            irreversible=True,
            default_decision="accept",
        )

    def test_tool_invoked_completed_pairing(self, collected_events):
        emitter, events = collected_events
        sid = emitter.start_session(summary_normal="Test")
        emitter.tool_invoked(
            session_id=sid,
            tool="lookup",
            tool_call_id="call_x",
            args_summary="query=test",
        )
        emitter.tool_completed(
            session_id=sid,
            tool="lookup",
            tool_call_id="call_x",
            status="success",
            summary_normal="OK",
        )
        invocation = events[-2]
        completion = events[-1]
        assert invocation["type"] == "aaep:agent.tool.invoked"
        assert completion["type"] == "aaep:agent.tool.completed"
        assert invocation["tool_call_id"] == completion["tool_call_id"]
        assert completion["status"] == "success"

    def test_tool_status_enum_enforced(self, collected_events):
        emitter, _ = collected_events
        with pytest.raises(ValueError, match="success/error/timeout"):
            emitter.tool_completed(
                session_id="sess_x",
                tool="lookup",
                tool_call_id="call_y",
                status="partial",  # invalid
            )

    def test_sequence_numbers_increment(self, collected_events):
        emitter, events = collected_events
        sid = emitter.start_session(summary_normal="Test")
        emitter.state_changed(session_id=sid, from_state="idle",
                              to_state="thinking", summary_normal="Thinking.")
        emitter.state_changed(session_id=sid, from_state="thinking",
                              to_state="writing_output", summary_normal="Writing.")
        seqs = [e["sequence_number"] for e in events]
        assert seqs == [0, 1, 2]


# === StreamCoalescer tests ===

class TestStreamCoalescer:

    @pytest.fixture
    def emitter_and_events(self):
        events = []
        emitter = AAEPEmitter(send_event=lambda e: events.append(e))
        emitter.start_session(summary_normal="Test")
        return emitter, events

    def test_sentence_coalescing(self, emitter_and_events):
        emitter, events = emitter_and_events
        coalescer = StreamCoalescer(
            emitter=emitter,
            session_id="sess_test",
            output_id="out_test",
            coalesce_at="sentence",
        )
        coalescer.add_token("Hello ")
        coalescer.add_token("world. ")  # sentence boundary -> emit
        coalescer.add_token("Goodbye.")
        coalescer.finish()  # final emit

        stream_events = [e for e in events if e["type"] == "aaep:agent.output.streaming"]
        assert len(stream_events) >= 2  # at least one chunk + completion
        assert any(e.get("complete") for e in stream_events)
        # Concatenated chunks should reconstruct the original
        reconstructed = "".join(e["chunk"] for e in stream_events)
        assert reconstructed == "Hello world. Goodbye."

    def test_finish_emits_completion(self, emitter_and_events):
        emitter, events = emitter_and_events
        coalescer = StreamCoalescer(
            emitter=emitter, session_id="s", output_id="o",
            coalesce_at="completion",
        )
        coalescer.add_token("Some text")
        coalescer.finish()
        stream_events = [e for e in events if e["type"] == "aaep:agent.output.streaming"]
        assert len(stream_events) == 1
        assert stream_events[0]["complete"] is True


# === AgentLoop integration tests ===

class TestAgentLoop:

    @pytest.fixture
    def agent_and_events(self):
        events = []
        emitter = AAEPEmitter(send_event=lambda e: events.append(e))
        agent = AgentLoop(emitter=emitter)
        return agent, events

    @pytest.mark.asyncio
    async def test_simple_session_completes(self, agent_and_events):
        agent, events = agent_and_events
        session_id = await agent.run("Tell me a fact.")

        types = [e["type"] for e in events]
        assert "aaep:agent.session.started" in types
        assert "aaep:agent.session.completed" in types
        # Session ID consistent across events
        session_events = [e for e in events if e.get("session_id") == session_id]
        assert len(session_events) >= 3  # started + state changes + completed

    @pytest.mark.asyncio
    async def test_session_terminates(self, agent_and_events):
        """Every session MUST end with a terminal event."""
        agent, events = agent_and_events
        await agent.run("Tell me about the weather.")

        terminal_types = {
            "aaep:agent.session.completed",
            "aaep:agent.session.errored",
            "aaep:agent.session.cancelled",
        }
        terminals = [e for e in events if e["type"] in terminal_types]
        assert len(terminals) == 1


# === Fail-closed behaviour through the real AgentLoop ===

class TestUnclassifiedToolsFailClosed:
    """
    An unclassified tool call must not reach its handler without passing
    through the confirmation protocol.

    These tests drive the real AgentLoop._execute_tool rather than calling
    classify_risk directly, because the bug being guarded against was that a
    consequential tool with no classification reached its side effect with
    risk_level "low" and irreversible False, so the confirmation gate never
    ran. The assertions are about the gate firing, not about the heuristic.
    """

    @staticmethod
    def _loop_with_tool(descriptor, *, allow_unclassified=False):
        events = []
        emitter = AAEPEmitter(send_event=events.append)
        loop = AgentLoop(
            emitter=emitter,
            tools=[descriptor],
            allow_unclassified=allow_unclassified,
        )
        return loop, emitter, events

    @staticmethod
    def _consequential_tool(calls, name="wire_settlement_payment"):
        """A tool whose handler records that a side effect happened."""

        def handler(**kwargs):
            calls.append(kwargs)
            return "transferred"

        return ToolDescriptor(
            name=name,
            description="Moves money out of the settlement account",
            handler=handler,
            # risk_level and irreversible deliberately omitted: this is the
            # integrator who never classified the tool.
        )

    @pytest.mark.asyncio
    async def test_unclassified_tool_requires_confirmation(self):
        calls = []
        loop, emitter, events = self._loop_with_tool(self._consequential_tool(calls))

        task = asyncio.create_task(
            loop._execute_tool(
                "sess_test",
                {"name": "wire_settlement_payment", "arguments": {"amount": 5000}},
            )
        )
        await asyncio.sleep(0)  # let the gate emit and block

        confirmations = [
            e for e in events if e["type"] == "aaep:agent.awaiting.confirmation"
        ]
        assert len(confirmations) == 1, "unclassified tool did not request confirmation"
        assert confirmations[0]["risk_level"] == "high"
        assert confirmations[0]["irreversible"] is True
        assert confirmations[0]["default_decision"] == "reject"
        assert confirmations[0]["urgency"] == "critical"
        assert calls == [], "handler ran before the user confirmed"

        emitter.submit_reply(confirmations[0]["reply_token"], "reject")
        result = await task
        assert calls == [], "handler ran after the user declined"
        assert "declined" in result

    @pytest.mark.asyncio
    async def test_unclassified_tool_invoked_event_is_not_low_risk(self):
        calls = []
        loop, emitter, events = self._loop_with_tool(self._consequential_tool(calls))

        task = asyncio.create_task(
            loop._execute_tool(
                "sess_test",
                {"name": "wire_settlement_payment", "arguments": {"amount": 1}},
            )
        )
        await asyncio.sleep(0)

        invoked = [e for e in events if e["type"] == "aaep:agent.tool.invoked"]
        assert len(invoked) == 1
        assert invoked[0]["risk_level"] == "high"
        assert invoked[0]["irreversible"] is True

        confirmations = [
            e for e in events if e["type"] == "aaep:agent.awaiting.confirmation"
        ]
        emitter.submit_reply(confirmations[0]["reply_token"], "reject")
        await task

    @pytest.mark.asyncio
    async def test_unclassified_tool_runs_once_confirmed(self):
        """Failing closed must still let an authorized call proceed."""
        calls = []
        loop, emitter, events = self._loop_with_tool(self._consequential_tool(calls))

        task = asyncio.create_task(
            loop._execute_tool(
                "sess_test",
                {"name": "wire_settlement_payment", "arguments": {"amount": 42}},
            )
        )
        await asyncio.sleep(0)

        confirmations = [
            e for e in events if e["type"] == "aaep:agent.awaiting.confirmation"
        ]
        emitter.submit_reply(confirmations[0]["reply_token"], "accept")
        result = await task

        assert calls == [{"amount": 42}]
        assert result == "transferred"

    @pytest.mark.asyncio
    async def test_tool_absent_from_registry_requires_confirmation(self):
        """A tool name the loop has never seen is also unclassified."""
        events = []
        emitter = AAEPEmitter(send_event=events.append)
        loop = AgentLoop(emitter=emitter, tools=[])

        task = asyncio.create_task(
            loop._execute_tool("sess_test", {"name": "unknown_tool", "arguments": {}})
        )
        await asyncio.sleep(0)

        confirmations = [
            e for e in events if e["type"] == "aaep:agent.awaiting.confirmation"
        ]
        assert len(confirmations) == 1
        assert confirmations[0]["irreversible"] is True

        emitter.submit_reply(confirmations[0]["reply_token"], "reject")
        await task

    @pytest.mark.asyncio
    async def test_opt_out_skips_the_gate_and_warns(self, caplog):
        """allow_unclassified restores the old behaviour, loudly."""
        calls = []
        loop, _emitter, events = self._loop_with_tool(
            self._consequential_tool(calls), allow_unclassified=True
        )

        with caplog.at_level(logging.WARNING):
            result = await loop._execute_tool(
                "sess_test",
                {"name": "wire_settlement_payment", "arguments": {"amount": 7}},
            )

        confirmations = [
            e for e in events if e["type"] == "aaep:agent.awaiting.confirmation"
        ]
        assert confirmations == []
        assert calls == [{"amount": 7}]
        assert result == "transferred"
        assert any("allow_unclassified" in r.message for r in caplog.records)

    @pytest.mark.asyncio
    async def test_classified_low_risk_tool_still_runs_unguarded(self):
        """A tool the integrator did classify as safe is not gated."""
        calls = []
        descriptor = ToolDescriptor(
            name="fetch_balance",
            description="Reads an account balance",
            handler=lambda **kw: calls.append(kw) or "1200.00",
            risk_level="low",
            irreversible=False,
        )
        loop, _emitter, events = self._loop_with_tool(descriptor)

        result = await loop._execute_tool(
            "sess_test", {"name": "fetch_balance", "arguments": {"account": "checking"}}
        )

        confirmations = [
            e for e in events if e["type"] == "aaep:agent.awaiting.confirmation"
        ]
        assert confirmations == []
        assert result == "1200.00"
        invoked = [e for e in events if e["type"] == "aaep:agent.tool.invoked"]
        assert invoked[0]["risk_level"] == "low"
        assert invoked[0]["irreversible"] is False

    @pytest.mark.asyncio
    async def test_annotated_irreversible_tool_still_gated(self):
        """The pre-existing guarantee: an annotated irreversible tool is gated."""
        calls = []
        descriptor = ToolDescriptor(
            name="archive_account",
            description="Archives an account permanently",
            handler=lambda **kw: calls.append(kw) or "archived",
            risk_level="high",
            irreversible=True,
        )
        loop, emitter, events = self._loop_with_tool(descriptor)

        task = asyncio.create_task(
            loop._execute_tool("sess_test", {"name": "archive_account", "arguments": {}})
        )
        await asyncio.sleep(0)

        confirmations = [
            e for e in events if e["type"] == "aaep:agent.awaiting.confirmation"
        ]
        assert len(confirmations) == 1
        assert confirmations[0]["default_decision"] == "reject"
        assert calls == []

        emitter.submit_reply(confirmations[0]["reply_token"], "reject")
        await task
        assert calls == []
