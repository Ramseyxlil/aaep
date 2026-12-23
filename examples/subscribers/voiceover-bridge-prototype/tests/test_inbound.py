# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the structural checks run on every inbound event.

What these cover is the decision a subscriber has to make before it speaks an
event aloud or renders it as a question: is this an AAEP event of a type I
know, does it carry what the envelope requires, and if it is asking the user
something, can the answer get back.

The confirmation cases are the ones that matter most. A confirmation is read
to somebody who is being asked to approve an action, and their answer decides
whether an irreversible thing happens. An event that cannot carry that answer
must not be presented as though it can.

The copies of this module in the other subscribers carry the same tests, so a
change to one that is not made to the others shows up as a failure.
"""

import json
import pathlib

import pytest

from aaep_voiceover_bridge.inbound import (
    MAX_EVENT_BYTES,
    MAX_JSON_DEPTH,
    MAX_JSON_WIDTH,
    EventTooLarge,
    check_event,
    check_payload_size,
    json_depth_and_width,
)


# === Fixtures ===

def make_event(event_type="aaep:agent.session.started", **fields):
    event = {
        "@context": "https://aaep-protocol.org/context/v1",
        "aaep_version": "1.0.0",
        "type": event_type,
        "event_id": "evt_8a3f5b22c91e4d7a",
        "session_id": "sess_2c91a7b4d23f1e88",
        "sequence_number": 0,
        "timestamp": "2026-06-30T14:22:11.342Z",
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


def make_confirmation(**fields):
    event = make_event(
        "aaep:agent.awaiting.confirmation",
        urgency="critical",
        action="Transfer 50000 NGN to Ade Bello",
        consequence="The money leaves the account immediately.",
        reply_token="rpl_abc123",
        timeout_seconds=300,
        default_decision="reject",
        risk_level="high",
        irreversible=True,
    )
    event.update(fields)
    return event


def make_clarification(**fields):
    event = make_event(
        "aaep:agent.awaiting.clarification",
        urgency="critical",
        question="Which account should I use?",
        reply_token="rpl_abc123",
        timeout_seconds=120,
    )
    event.update(fields)
    return event


# === The envelope ===

class TestTheEnvelope:

    def test_a_conforming_event_passes(self):
        assert check_event(make_event()) is None

    @pytest.mark.parametrize("value", [None, 42, "a string", [1, 2, 3], True])
    def test_anything_that_is_not_an_object_is_refused(self, value):
        assert check_event(value) is not None

    @pytest.mark.parametrize(
        "field", ["@context", "type", "event_id", "session_id", "timestamp", "producer"]
    )
    def test_every_required_field_is_required(self, field):
        event = make_event()
        del event[field]
        reason = check_event(event)
        assert reason is not None
        assert field in reason or "type" in reason

    def test_sequence_number_is_not_required(self):
        # The envelope schema does not require it, so neither does this.
        event = make_event()
        del event["sequence_number"]
        assert check_event(event) is None

    def test_a_non_integer_sequence_number_is_refused(self):
        assert check_event(make_event(sequence_number="3")) is not None

    def test_a_boolean_sequence_number_is_refused(self):
        # bool is an int in Python, and a sequence number of True is not one.
        assert check_event(make_event(sequence_number=True)) is not None

    def test_a_type_outside_the_namespace_is_refused(self):
        assert check_event(make_event("agent.session.started")) is not None
        assert check_event(make_event("evil:agent.session.started")) is not None

    def test_a_type_that_is_not_a_string_is_refused(self):
        assert check_event(make_event(type=42)) is not None

    def test_an_empty_event_id_is_refused(self):
        assert check_event(make_event(event_id="")) is not None

    def test_a_producer_that_is_not_an_object_is_refused(self):
        assert check_event(make_event(producer="Test Agent")) is not None

    def test_an_extension_type_in_the_namespace_is_allowed(self):
        # An unknown aaep: type is not something to refuse. A subscriber that
        # refuses types it has not heard of cannot be forward compatible, and
        # the protocol's whole versioning story depends on that.
        assert check_event(make_event("aaep:agent.something.new")) is None


# === Depth and width ===

class TestShape:

    def test_a_deeply_nested_event_is_refused(self):
        nested = {"end": True}
        for _ in range(MAX_JSON_DEPTH + 5):
            nested = {"next": nested}
        assert check_event(make_event(extensions=nested)) is not None

    def test_nesting_inside_the_limit_is_allowed(self):
        nested = {"end": True}
        for _ in range(3):
            nested = {"next": nested}
        assert check_event(make_event(extensions=nested)) is None

    def test_a_very_wide_container_is_refused(self):
        wide = {f"k{i}": i for i in range(MAX_JSON_WIDTH + 1)}
        assert check_event(make_event(extensions=wide)) is not None

    def test_a_wide_list_is_refused_too(self):
        assert check_event(
            make_event(extensions={"items": list(range(MAX_JSON_WIDTH + 1))})
        ) is not None

    def test_an_empty_container_has_nothing_nested(self):
        assert json_depth_and_width({}) == (1, 0)
        assert json_depth_and_width([]) == (1, 0)

    def test_a_scalar_is_depth_one(self):
        assert json_depth_and_width("x") == (1, 0)


# === Payload size ===

class TestPayloadSize:

    def test_a_payload_inside_the_limit_is_accepted(self):
        check_payload_size("x" * 100)

    def test_a_payload_past_the_limit_is_refused(self):
        with pytest.raises(EventTooLarge):
            check_payload_size("x" * (MAX_EVENT_BYTES + 1))

    def test_bytes_are_measured_not_characters(self):
        # A multi-byte character counts for what it costs on the wire.
        payload = "é" * ((MAX_EVENT_BYTES // 2) + 1)
        with pytest.raises(EventTooLarge):
            check_payload_size(payload)

    def test_raw_bytes_are_accepted_too(self):
        with pytest.raises(EventTooLarge):
            check_payload_size(b"x" * (MAX_EVENT_BYTES + 1))


# === Confirmations ===

class TestConfirmations:

    def test_a_conforming_confirmation_passes(self):
        assert check_event(make_confirmation()) is None

    @pytest.mark.parametrize(
        "field",
        ["action", "consequence", "reply_token", "timeout_seconds", "default_decision"],
    )
    def test_every_confirmation_field_is_required(self, field):
        event = make_confirmation()
        del event[field]
        reason = check_event(event)
        assert reason is not None
        assert field in reason

    def test_a_confirmation_with_no_reply_token_cannot_be_answered(self):
        # The one that matters most. Without the token there is no way to send
        # the decision back, so presenting the dialog asks the user to answer a
        # question whose answer goes nowhere.
        assert check_event(make_confirmation(reply_token="")) is not None

    @pytest.mark.parametrize("token", [
        "abc123",                    # no prefix
        "tok_abc123",                # wrong prefix
        "rpl_",                      # prefix only
        "rpl_abc/../../etc/passwd",  # a path
        "rpl_abc 123",               # a space
        "rpl_" + "a" * 65,           # past the schema's length
        42,
        None,
    ])
    def test_a_token_the_schema_forbids_is_refused(self, token):
        assert check_event(make_confirmation(reply_token=token)) is not None

    def test_an_empty_action_is_refused(self):
        assert check_event(make_confirmation(action="   ")) is not None

    def test_an_empty_consequence_is_refused(self):
        # The consequence is the thing the user is deciding about.
        assert check_event(make_confirmation(consequence="")) is not None

    @pytest.mark.parametrize("timeout", [0, -1, 86401, "300", 300.5, True, None])
    def test_a_timeout_outside_the_schema_is_refused(self, timeout):
        assert check_event(make_confirmation(timeout_seconds=timeout)) is not None

    @pytest.mark.parametrize("decision", ["maybe", "", "ACCEPT", None, 1])
    def test_a_default_decision_outside_the_enum_is_refused(self, decision):
        assert check_event(make_confirmation(default_decision=decision)) is not None

    def test_an_unknown_risk_level_is_refused(self):
        # A subscriber that treats a risk level it does not recognise as
        # low-risk is a subscriber that can be told an action is safe.
        assert check_event(make_confirmation(risk_level="trivial")) is not None

    def test_unclassified_is_a_risk_level_this_subscriber_knows(self):
        assert check_event(make_confirmation(risk_level="unclassified")) is None

    def test_a_non_boolean_irreversible_is_refused(self):
        assert check_event(make_confirmation(irreversible="yes")) is not None

    def test_risk_level_and_irreversible_are_optional(self):
        event = make_confirmation()
        del event["risk_level"]
        del event["irreversible"]
        assert check_event(event) is None


# === Clarifications ===

class TestClarifications:

    def test_a_conforming_clarification_passes(self):
        assert check_event(make_clarification()) is None

    @pytest.mark.parametrize("field", ["question", "reply_token", "timeout_seconds"])
    def test_every_clarification_field_is_required(self, field):
        event = make_clarification()
        del event[field]
        assert check_event(event) is not None

    def test_an_empty_question_is_refused(self):
        assert check_event(make_clarification(question="  ")) is not None

    def test_choices_are_checked(self):
        good = make_clarification(
            accepted_response_kinds=["multiple_choice"],
            choices=[
                {"value": "savings", "label": "Savings"},
                {"value": "current", "label": "Current"},
            ],
        )
        assert check_event(good) is None

    def test_a_choice_without_a_label_is_refused(self):
        # A choice with no label is a button with nothing to read out.
        bad = make_clarification(choices=[{"value": "savings"}])
        assert check_event(bad) is not None

    def test_a_choice_without_a_value_is_refused(self):
        bad = make_clarification(choices=[{"label": "Savings"}])
        assert check_event(bad) is not None

    def test_a_choice_that_is_not_an_object_is_refused(self):
        assert check_event(make_clarification(choices=["Savings"])) is not None

    def test_a_response_kind_outside_the_enum_is_refused(self):
        assert check_event(
            make_clarification(accepted_response_kinds=["telepathy"])
        ) is not None

    def test_an_empty_response_kinds_list_is_refused(self):
        assert check_event(make_clarification(accepted_response_kinds=[])) is not None

    def test_a_multiple_choice_with_no_choices_is_refused(self):
        # A producer that says it will take a choice and offers none leaves the
        # subscriber with a question it cannot present.
        assert check_event(
            make_clarification(accepted_response_kinds=["multiple_choice"])
        ) is not None

    def test_freetext_needs_no_choices(self):
        assert check_event(
            make_clarification(accepted_response_kinds=["freetext"])
        ) is None


# === Against the schemas themselves ===

class TestAgainstTheSchemas:
    """
    Every example in every core schema has to pass.

    A structural check that rejects the specification's own examples is
    rejecting conforming events, which is worse than not checking: a
    subscriber that discards valid confirmations leaves the user hearing
    nothing at the moment they are being asked to decide something.
    """

    @staticmethod
    def _schema_dir():
        here = pathlib.Path(__file__).resolve()
        for parent in here.parents:
            candidate = parent / "schemas" / "core"
            if candidate.is_dir():
                return candidate
        return None

    def test_every_core_schema_example_passes(self):
        schema_dir = self._schema_dir()
        if schema_dir is None:
            pytest.skip("schemas/core is not reachable from here")

        checked = 0
        for path in sorted(schema_dir.glob("*.json")):
            with path.open(encoding="utf-8") as handle:
                schema = json.load(handle)
            for index, example in enumerate(schema.get("examples", [])):
                reason = check_event(example)
                assert reason is None, f"{path.name}[{index}]: {reason}"
                checked += 1
        assert checked > 0, "no examples found, so nothing was checked"
