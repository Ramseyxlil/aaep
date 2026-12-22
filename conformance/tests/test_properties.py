# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Property-based tests for AAEP envelope validation and the schema validators.

The example-based tests in test_checks.py cover the shapes the project already
thought of. These cover the shapes it did not: identifiers at the length
boundaries, timestamps with unusual offsets and fractional-second precision,
sequence numbers at the edges of the integer range, and events assembled from
arbitrary combinations of optional fields.

The properties asserted here are the ones a validator has to hold no matter
what it is handed:

- It always terminates and always returns a list of strings, rather than
  raising on malformed input. A validator that crashes on a hostile event is a
  denial-of-service path in every subscriber that calls it.
- Its verdict agrees with the identifier and timestamp patterns the
  specification defines, in both directions.
- Removing a required field never makes an invalid event valid, and
  round-tripping an event through JSON never changes the verdict.

Run with:  pytest tests/test_properties.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from aaep_conformance.checks.envelope import (
    CORE_EVENT_TYPES,
    EVENT_ID_PATTERN,
    OUTPUT_ID_PATTERN,
    REPLY_TOKEN_PATTERN,
    SESSION_ID_PATTERN,
    SUBSCRIPTION_ID_PATTERN,
    TIMESTAMP_PATTERN,
    TOOL_CALL_ID_PATTERN,
    check_envelope_required_fields,
    check_event_id_format,
    check_producer_field,
    check_session_id_format,
    check_timestamp_format,
    validate_envelope_only,
    validate_event,
)
from aaep_conformance.checks.confirmation import (
    check_default_decision_enum,
    check_reply_token_format,
    check_unclassified_tool_calls_are_gated,
)
from aaep_conformance.checks.safety import check_irreversible_high_risk_rule

FIXTURES_DIR = Path(__file__).parent.parent / "aaep_conformance" / "fixtures" / "valid"

# Hypothesis plus schema compilation is slow enough that the default deadline
# trips on the first, uncached call. The suite is still bounded by max_examples.
PROFILE = settings(
    max_examples=100,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)

ID_CHARS = st.text(
    alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd"), max_codepoint=127),
    min_size=1,
    max_size=64,
).filter(lambda s: s.isalnum() and s.isascii())


def _valid_id(prefix: str) -> st.SearchStrategy[str]:
    return ID_CHARS.map(lambda suffix: f"{prefix}_{suffix}")


@st.composite
def timestamps(draw: Any) -> str:
    """RFC 3339 timestamps with varying precision and offsets."""
    year = draw(st.integers(min_value=1000, max_value=9999))
    month = draw(st.integers(min_value=1, max_value=12))
    day = draw(st.integers(min_value=1, max_value=28))
    hour = draw(st.integers(min_value=0, max_value=23))
    minute = draw(st.integers(min_value=0, max_value=59))
    second = draw(st.integers(min_value=0, max_value=59))
    base = f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}"

    fraction = draw(st.one_of(st.none(), st.integers(min_value=0, max_value=9)))
    if fraction is not None:
        digits = draw(st.text(alphabet="0123456789", min_size=1, max_size=9))
        base += f".{digits}"

    offset = draw(
        st.one_of(
            st.just("Z"),
            st.tuples(
                st.sampled_from("+-"),
                st.integers(min_value=0, max_value=23),
                st.integers(min_value=0, max_value=59),
            ).map(lambda t: f"{t[0]}{t[1]:02d}:{t[2]:02d}"),
        )
    )
    return base + offset


@st.composite
def envelopes(draw: Any) -> dict[str, Any]:
    """A structurally plausible AAEP envelope, valid or not."""
    event: dict[str, Any] = {
        "@context": draw(
            st.sampled_from(
                [
                    "https://aaep-protocol.org/context/v1",
                    "https://example.invalid/context",
                    "",
                ]
            )
        ),
        "type": draw(
            st.one_of(
                st.sampled_from(sorted(CORE_EVENT_TYPES)),
                st.text(min_size=0, max_size=40),
            )
        ),
        "event_id": draw(st.one_of(_valid_id("evt"), st.text(max_size=80))),
        "session_id": draw(st.one_of(_valid_id("sess"), st.text(max_size=80))),
        "sequence_number": draw(
            st.one_of(
                st.integers(min_value=0, max_value=2**63 - 1),
                st.integers(min_value=-(2**63), max_value=-1),
                st.text(max_size=8),
            )
        ),
        "timestamp": draw(st.one_of(timestamps(), st.text(max_size=40))),
        "urgency": draw(
            st.sampled_from(["low", "normal", "high", "critical", "bogus"])
        ),
    }
    if draw(st.booleans()):
        event["producer"] = {
            "agent_id": draw(st.text(min_size=0, max_size=30)),
            "agent_version": draw(st.text(min_size=0, max_size=12)),
            "agent_name": draw(st.text(min_size=0, max_size=40)),
        }
    if draw(st.booleans()):
        event["summary_normal"] = draw(st.text(max_size=120))
    return event


def _load_fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


# === Identifier patterns ===

@pytest.mark.level1
class TestIdentifierPatterns:
    """
    Every generated identifier of the documented shape must be accepted, and
    the prefix must be load-bearing rather than decorative.
    """

    @PROFILE
    @given(suffix=ID_CHARS)
    def test_event_id_pattern_accepts_documented_shape(self, suffix):
        assert EVENT_ID_PATTERN.match(f"evt_{suffix}")

    @PROFILE
    @given(suffix=ID_CHARS)
    def test_session_id_pattern_accepts_documented_shape(self, suffix):
        assert SESSION_ID_PATTERN.match(f"sess_{suffix}")

    @PROFILE
    @given(suffix=ID_CHARS)
    def test_other_id_patterns_accept_documented_shape(self, suffix):
        assert REPLY_TOKEN_PATTERN.match(f"rpl_{suffix}")
        assert SUBSCRIPTION_ID_PATTERN.match(f"sub_{suffix}")
        assert TOOL_CALL_ID_PATTERN.match(f"call_{suffix}")
        assert OUTPUT_ID_PATTERN.match(f"out_{suffix}")

    @PROFILE
    @given(prefix=st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=6),
           suffix=ID_CHARS)
    def test_wrong_prefix_is_rejected(self, prefix, suffix):
        assume(prefix != "evt")
        assert not EVENT_ID_PATTERN.match(f"{prefix}_{suffix}")

    @PROFILE
    @given(suffix=st.text(alphabet="0123456789abcdef", min_size=65, max_size=200))
    def test_oversized_identifier_is_rejected(self, suffix):
        """The spec caps the suffix at 64 characters."""
        assert not EVENT_ID_PATTERN.match(f"evt_{suffix}")

    def test_empty_suffix_is_rejected(self):
        assert not EVENT_ID_PATTERN.match("evt_")

    @PROFILE
    @given(
        suffix=st.text(min_size=1, max_size=20).filter(
            lambda s: s != "" and not s.isalnum()
        )
    )
    def test_non_alphanumeric_suffix_is_rejected(self, suffix):
        assume(not re.fullmatch(r"[A-Za-z0-9]+", suffix))
        assert not EVENT_ID_PATTERN.match(f"evt_{suffix}")


# === Timestamp patterns ===

@pytest.mark.level1
class TestTimestampPattern:

    @PROFILE
    @given(ts=timestamps())
    def test_generated_rfc3339_timestamps_are_accepted(self, ts):
        assert TIMESTAMP_PATTERN.match(ts)

    @PROFILE
    @given(ts=timestamps())
    def test_check_agrees_with_the_pattern(self, ts):
        """The check and the pattern must never disagree."""
        event = {"type": "aaep:agent.state.changed", "timestamp": ts}
        assert check_timestamp_format(event).passed is bool(
            TIMESTAMP_PATTERN.match(ts)
        )

    @PROFILE
    @given(ts=st.text(max_size=40))
    def test_arbitrary_text_never_crashes_the_check(self, ts):
        event = {"type": "aaep:agent.state.changed", "timestamp": ts}
        result = check_timestamp_format(event)
        assert isinstance(result.passed, bool)

    def test_timestamp_without_timezone_is_rejected(self):
        assert not TIMESTAMP_PATTERN.match("2026-06-30T14:22:11")

    def test_date_only_is_rejected(self):
        assert not TIMESTAMP_PATTERN.match("2026-06-30")


# === Envelope validation ===

@pytest.mark.level1
class TestEnvelopeValidationProperties:

    @PROFILE
    @given(event=envelopes())
    def test_validate_event_always_returns_a_list_of_strings(self, event):
        """A validator that raises on hostile input is a denial-of-service path."""
        errors = validate_event(event)
        assert isinstance(errors, list)
        assert all(isinstance(e, str) for e in errors)

    @PROFILE
    @given(event=envelopes())
    def test_validate_envelope_only_always_returns_a_list_of_strings(self, event):
        errors = validate_envelope_only(event)
        assert isinstance(errors, list)
        assert all(isinstance(e, str) for e in errors)

    @PROFILE
    @given(event=envelopes())
    def test_envelope_errors_are_a_subset_of_full_errors(self, event):
        """
        Checking the event type as well can only add findings.

        This used to assume the type was a known core type, which is what hid
        the opposite being true for an event with no type at all: the full
        validator returned on the missing type and reported one error, while
        the envelope-only validator reported every envelope violation in the
        same event. So a full validation could report fewer problems than a
        partial one, and an implementer who fixed `type` got a fresh wall of
        errors on the next run instead of one report. The assumption is gone,
        because the case it excluded was the case that was broken.
        """
        assert len(validate_envelope_only(event)) <= len(validate_event(event))

    @PROFILE
    @given(event=envelopes())
    def test_json_round_trip_does_not_change_the_verdict(self, event):
        try:
            round_tripped = json.loads(json.dumps(event))
        except (TypeError, ValueError):
            # assume(False) raises, so nothing below runs. The return says so
            # to a reader and to a static analyser, both of which otherwise
            # see round_tripped used before it is assigned.
            assume(False)
            return
        assert validate_envelope_only(event) == validate_envelope_only(round_tripped)

    @PROFILE
    @given(
        value=st.one_of(
            st.none(),
            st.integers(),
            st.floats(allow_nan=False, allow_infinity=False),
            st.text(max_size=20),
            st.lists(st.integers(), max_size=3),
        )
    )
    def test_non_object_input_is_reported_not_raised(self, value):
        assert validate_event(value) == ["Event must be a JSON object."]
        assert validate_envelope_only(value) == ["Event must be a JSON object."]

    @PROFILE
    @given(field=st.sampled_from(["type", "event_id", "session_id", "timestamp"]))
    def test_dropping_a_required_field_never_makes_a_fixture_valid(self, field):
        event = _load_fixture("agent.session.started.json")
        assert check_envelope_required_fields(event).passed
        del event[field]
        assert not check_envelope_required_fields(event).passed

    @PROFILE
    @given(
        suffix=st.text(min_size=1, max_size=20).filter(lambda s: not s.startswith("@")),
        extra_value=st.text(max_size=20),
    )
    def test_unknown_fields_do_not_break_required_field_checks(
        self, suffix, extra_value
    ):
        """
        Extensions add fields; the envelope checks must tolerate them.

        Prefixed for the same reason as
        test_valid_fixtures_tolerate_additional_fields: the property is about
        fields the schema does not define, so the generated name must not be
        able to land on one that it does.
        """
        extra_key = f"probe_{suffix}"
        event = _load_fixture("agent.session.started.json")
        assume(extra_key not in event)
        event[extra_key] = extra_value
        assert check_envelope_required_fields(event).passed
        assert check_event_id_format(event).passed
        assert check_session_id_format(event).passed
        assert check_timestamp_format(event).passed
        assert check_producer_field(event).passed

    @PROFILE
    @given(event=envelopes())
    def test_id_checks_agree_with_their_patterns(self, event):
        event_id = event.get("event_id")
        session_id = event.get("session_id")
        assert check_event_id_format(event).passed is bool(
            isinstance(event_id, str) and EVENT_ID_PATTERN.match(event_id)
        )
        assert check_session_id_format(event).passed is bool(
            isinstance(session_id, str) and SESSION_ID_PATTERN.match(session_id)
        )


# === Safety rule properties ===

@pytest.mark.level2
class TestSafetyRuleProperties:
    """
    The irreversible plus high or medium risk rule must hold for every
    combination, and the fail-closed gating check must never crash.
    """

    @PROFILE
    @given(
        risk_level=st.sampled_from(["low", "medium", "high"]),
        irreversible=st.booleans(),
        default_decision=st.sampled_from(["accept", "reject"]),
    )
    def test_irreversible_high_risk_rule_holds_for_every_combination(
        self, risk_level, irreversible, default_decision
    ):
        event = {
            "type": "aaep:agent.awaiting.confirmation",
            "event_id": "evt_1",
            "session_id": "sess_1",
            "reply_token": "rpl_1",
            "risk_level": risk_level,
            "irreversible": irreversible,
            "default_decision": default_decision,
            "urgency": "critical",
        }
        must_reject = irreversible and risk_level in ("high", "medium")
        expected = (not must_reject) or default_decision == "reject"
        assert check_irreversible_high_risk_rule([event]).passed is expected

    @PROFILE
    @given(
        risk_level=st.one_of(
            st.sampled_from(["low", "medium", "high"]), st.text(max_size=10), st.none()
        ),
        irreversible=st.one_of(st.booleans(), st.text(max_size=5), st.none()),
        gated=st.booleans(),
    )
    def test_unclassified_gating_check_never_crashes(
        self, risk_level, irreversible, gated
    ):
        invoked = {
            "type": "aaep:agent.tool.invoked",
            "event_id": "evt_1",
            "session_id": "sess_1",
            "tool": "probe",
            "tool_call_id": "call_1",
            "risk_level": risk_level,
            "irreversible": irreversible,
        }
        events = [invoked]
        if gated:
            events.append(
                {
                    "type": "aaep:agent.awaiting.confirmation",
                    "event_id": "evt_2",
                    "session_id": "sess_1",
                    "tool_call_id": "call_1",
                    "reply_token": "rpl_1",
                    "default_decision": "reject",
                }
            )
        result = check_unclassified_tool_calls_are_gated(events)
        assert isinstance(result.passed, bool)

    @PROFILE
    @given(
        risk_level=st.sampled_from(["low", "medium", "high"]),
        irreversible=st.booleans(),
    )
    def test_a_gated_call_is_only_flagged_when_it_claimed_to_be_safe(
        self, risk_level, irreversible
    ):
        events = [
            {
                "type": "aaep:agent.tool.invoked",
                "event_id": "evt_1",
                "session_id": "sess_1",
                "tool": "probe",
                "tool_call_id": "call_1",
                "risk_level": risk_level,
                "irreversible": irreversible,
            },
            {
                "type": "aaep:agent.awaiting.confirmation",
                "event_id": "evt_2",
                "session_id": "sess_1",
                "tool_call_id": "call_1",
                "reply_token": "rpl_1",
                "default_decision": "reject",
            },
        ]
        claimed_safe = risk_level == "low" and irreversible is False
        assert check_unclassified_tool_calls_are_gated(events).passed is (
            not claimed_safe
        )

    @PROFILE
    @given(token=st.one_of(_valid_id("rpl"), st.text(max_size=40)))
    def test_reply_token_check_agrees_with_its_pattern(self, token):
        events = [
            {
                "type": "aaep:agent.awaiting.confirmation",
                "event_id": "evt_1",
                "session_id": "sess_1",
                "reply_token": token,
            }
        ]
        assert check_reply_token_format(events).passed is bool(
            REPLY_TOKEN_PATTERN.match(token)
        )

    @PROFILE
    @given(decision=st.text(max_size=20))
    def test_default_decision_enum_rejects_everything_but_the_enum(self, decision):
        events = [
            {
                "type": "aaep:agent.awaiting.confirmation",
                "event_id": "evt_1",
                "session_id": "sess_1",
                "reply_token": "rpl_1",
                "default_decision": decision,
            }
        ]
        assert check_default_decision_enum(events).passed is (
            decision in ("accept", "reject")
        )


# === Schema validator properties ===

@pytest.mark.level1
class TestSchemaValidatorProperties:
    """Every bundled fixture must stay valid, and stay valid under noise."""

    @PROFILE
    @given(
        suffix=st.text(min_size=1, max_size=24).filter(
            lambda s: s.isidentifier() and not s.startswith("_")
        ),
        extra_value=st.one_of(
            st.text(max_size=30),
            st.integers(),
            st.booleans(),
            st.none(),
        ),
    )
    def test_valid_fixtures_tolerate_additional_fields(self, suffix, extra_value):
        """
        An unknown field must not invalidate an event.

        The key is prefixed so it cannot collide with a property the schema
        already defines. Without the prefix this test asks the wrong question:
        Hypothesis eventually picks the name of a typed optional property that
        the fixture happens to omit, such as expected_duration_ms, pairs it
        with a string, and the validator correctly rejects it. That is the
        validator working, not failing, so the property being asserted here
        has to be about fields the schema has never heard of.
        """
        extra_key = f"probe_{suffix}"
        for name in (
            "agent.session.started.json",
            "agent.tool.invoked.high-risk.json",
            "agent.awaiting.confirmation.json",
        ):
            event = _load_fixture(name)
            assume(extra_key not in event)
            event[extra_key] = extra_value
            assert validate_event(event) == [], (
                f"{name} became invalid after adding {extra_key!r}"
            )

    @PROFILE
    @given(
        event_id=_valid_id("evt"),
        session_id=_valid_id("sess"),
        sequence_number=st.integers(min_value=0, max_value=2**53 - 1),
    )
    def test_identifier_and_sequence_substitution_keeps_a_fixture_valid(
        self, event_id, session_id, sequence_number
    ):
        event = _load_fixture("agent.session.started.json")
        event["event_id"] = event_id
        event["session_id"] = session_id
        event["sequence_number"] = sequence_number
        assert validate_event(event) == []

    @PROFILE
    @given(sequence_number=st.integers(min_value=-(2**63), max_value=-1))
    def test_negative_sequence_numbers_are_rejected(self, sequence_number):
        event = _load_fixture("agent.session.started.json")
        event["sequence_number"] = sequence_number
        assert validate_event(event) != []

    @PROFILE
    @given(urgency=st.text(max_size=16))
    def test_unknown_urgency_values_are_rejected(self, urgency):
        assume(urgency not in ("low", "normal", "high", "critical"))
        event = _load_fixture("agent.session.started.json")
        event["urgency"] = urgency
        assert validate_event(event) != []
