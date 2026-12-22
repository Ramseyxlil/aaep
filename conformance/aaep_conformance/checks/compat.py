# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Backward compatibility checks.

AAEP's versioning policy says a minor version adds only optional fields, and
Chapter 12 §12.4 says a subscriber ignores fields it does not recognise. Those
two together mean a 1.0 subscriber keeps working against a 1.1 producer.

"Mean that" is a deduction, not evidence. These checks produce the evidence,
and they do it by validating against the envelope schema as it actually shipped
in 1.0, kept byte for byte in fixtures/compat/, rather than against a
reconstruction. A reconstruction would be written by whoever is making the
change it is meant to catch.

The thing being protected is specific. Every subscriber that breaks is an
assistive technology that stops working for somebody, and a screen reader user
who upgrades a producer and loses their announcements has no way to tell
whether the producer broke or their screen reader did.
"""

from __future__ import annotations

import json
import pathlib
from functools import lru_cache
from typing import Any

from jsonschema import Draft202012Validator

from aaep_conformance.checks.envelope import _event_schema
from aaep_conformance.reporter import Severity, TestResult

#: Fields the 1.0.0 envelope defined. A 1.1 event may add to this set and must
#: not change what any of them means.
V1_0_ENVELOPE_FIELDS = frozenset({
    "@context", "aaep_version", "type", "event_id", "session_id",
    "sequence_number", "timestamp", "producer", "verbosity", "urgency",
    "localization_hints", "correlation_id", "extensions",
})

#: Fields 1.0.0 required.
V1_0_REQUIRED_FIELDS = (
    "@context", "type", "event_id", "session_id", "timestamp", "producer",
)

#: Fields added after 1.0.0, by the version that added them. A 1.0 subscriber
#: ignores every one of these, and this check proves the schema agrees.
FIELDS_ADDED_AFTER_1_0 = {
    "pace_wpm": "1.1.0",
    "cognitive_load": "1.1.0",
}


@lru_cache(maxsize=None)
def _payload_fields(event_type: str) -> frozenset[str]:
    """
    The top-level fields this event type's own schema defines.

    Read from the schema rather than copied into a list here. A copied list is
    wrong from the first time somebody adds a field to an event type and does
    not think to update this file, and being wrong here means reporting a
    conforming producer.
    """
    schema = _event_schema(event_type)
    if schema is None:
        return frozenset()
    fields: set[str] = set(schema.get("properties", {}))
    # A core event schema composes the envelope through allOf/$ref and adds
    # its own properties alongside, so both levels have to be collected.
    for clause in schema.get("allOf", []):
        if isinstance(clause, dict):
            fields.update(clause.get("properties", {}))
            then = clause.get("then")
            if isinstance(then, dict):
                fields.update(then.get("properties", {}))
    return frozenset(fields)


@lru_cache(maxsize=1)
def _frozen_envelope_schema() -> dict[str, Any]:
    """
    Load the 1.0.0 envelope schema.

    Deliberately not registered in the shared resolver store: its $id is the
    same as the current schema's, because it is the same schema at an earlier
    point, and registering both would make one shadow the other.
    """
    here = pathlib.Path(__file__).resolve().parent.parent
    path = here / "fixtures" / "compat" / "envelope-1.0.0.schema.json"
    if not path.is_file():
        raise FileNotFoundError(
            f"The frozen 1.0.0 envelope schema is missing from {path}. "
            "Without it the backward-compatibility check cannot answer, and "
            "answering from a reconstruction would defeat its purpose."
        )
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def check_event_is_valid_against_1_0_envelope(
    event: dict[str, Any],
    *,
    test_id: str = "L1-COMPAT-001",
) -> TestResult:
    """
    Verify a 1.1 event is still a valid 1.0 event.

    A minor version adds optional fields. An event carrying them must still
    validate against the envelope schema from the previous major-compatible
    release, because that is the schema a 1.0 subscriber is holding.

    Three things are checked, in order of how badly each would break somebody:

      1. The event validates against the frozen 1.0.0 envelope schema.
      2. Every field 1.0.0 required is present.
      3. Every field the event carries is either a 1.0.0 field, a field this
         suite knows was added later, or inside `extensions`.

    The third catches the case the schema cannot: 1.0.0 does not set
    additionalProperties: false, so a new top-level field validates fine, and
    the only way to notice that one was added without being recorded is to
    compare against the list.
    """
    description = "A 1.1 event is still valid against the 1.0.0 envelope"
    reference = "Chapter 12 §12.4"

    if not isinstance(event, dict):
        return TestResult(
            test_id=test_id,
            description=description,
            passed=False,
            severity=Severity.ERROR,
            message=f"Event is {type(event).__name__}, not a JSON object",
            spec_reference=reference,
        )

    schema = _frozen_envelope_schema()
    validator = Draft202012Validator(schema)
    errors = [
        f"{err.message} (at {'/'.join(str(p) for p in err.absolute_path) or '<root>'})"
        for err in validator.iter_errors(event)
    ]
    if errors:
        return TestResult(
            test_id=test_id,
            description=description,
            passed=False,
            severity=Severity.ERROR,
            message=(
                f"The event does not validate against the 1.0.0 envelope: "
                f"{'; '.join(errors[:3])}. A 1.0 subscriber holding that "
                "schema would reject it, and a screen reader user who "
                "upgraded their producer would stop hearing announcements "
                "with no way to tell what broke."
            ),
            expected="valid against envelope-1.0.0.schema.json",
            actual=f"{len(errors)} validation error(s)",
            spec_reference=reference,
        )

    missing = [f for f in V1_0_REQUIRED_FIELDS if f not in event]
    if missing:
        return TestResult(
            test_id=test_id,
            description=description,
            passed=False,
            severity=Severity.ERROR,
            message=f"Missing field(s) 1.0.0 required: {', '.join(missing)}",
            spec_reference=reference,
        )

    payload = _payload_fields(str(event.get("type", "")))
    unknown = sorted(
        key for key in event
        if key not in V1_0_ENVELOPE_FIELDS
        and key not in FIELDS_ADDED_AFTER_1_0
        and key not in payload
        and not key.startswith("summary_")
    )
    if unknown:
        return TestResult(
            test_id=test_id,
            description=description,
            passed=False,
            severity=Severity.WARNING,
            message=(
                f"The event carries top-level field(s) this suite does not "
                f"recognise: {', '.join(unknown)}. 1.0.0 does not set "
                "additionalProperties: false, so the schema accepts them and "
                "a 1.0 subscriber ignores them, which is conforming. They are "
                "reported because an envelope field added without being "
                "recorded in FIELDS_ADDED_AFTER_1_0 is a field nothing is "
                "checking the compatibility of. A payload field belongs in "
                "the event type's own schema."
            ),
            expected="only recorded envelope fields and event payload fields",
            actual=", ".join(unknown),
            spec_reference=reference,
        )

    added = sorted(k for k in FIELDS_ADDED_AFTER_1_0 if k in event)
    return TestResult(
        test_id=test_id,
        description=description,
        passed=True,
        message=(
            f"Valid against the 1.0.0 envelope, carrying "
            f"{len(added)} field(s) added since: {', '.join(added)}."
            if added else
            "Valid against the 1.0.0 envelope, carrying no later fields."
        ),
        spec_reference=reference,
    )


def check_stream_is_valid_against_1_0_envelope(
    events: list[dict[str, Any]],
    *,
    session_id: str | None = None,
    test_id: str = "L1-COMPAT-001",
) -> TestResult:
    """
    The same check over a whole session, which is how the runner calls it.

    Reports the first event that fails, because an implementer fixing one
    usually fixes the cause of the rest.
    """
    # Events only. A handshake message is not an event and carries no
    # envelope, so validating one against the envelope schema would report a
    # conforming subscription request as a compatibility failure.
    relevant = [
        e for e in events
        if isinstance(e, dict)
        and str(e.get("type", "")).startswith("aaep:agent.")
        and (session_id is None or e.get("session_id") == session_id)
    ]
    description = "Every event is still valid against the 1.0.0 envelope"

    if not relevant:
        return TestResult(
            test_id=test_id,
            description=description,
            passed=True,
            severity=Severity.INFO,
            message="No events to check",
            spec_reference="Chapter 12 §12.4",
        )

    worst: TestResult | None = None
    carrying_new_fields = 0
    for event in relevant:
        result = check_event_is_valid_against_1_0_envelope(event, test_id=test_id)
        if isinstance(event, dict) and any(
            k in event for k in FIELDS_ADDED_AFTER_1_0
        ):
            carrying_new_fields += 1
        if not result.passed:
            return TestResult(
                test_id=test_id,
                description=description,
                passed=False,
                severity=result.severity,
                message=(
                    f"event_id={event.get('event_id')!r}: {result.message}"
                    if isinstance(event, dict) else result.message
                ),
                expected=result.expected,
                actual=result.actual,
                spec_reference=result.spec_reference,
            )
        if result.severity == Severity.WARNING and worst is None:
            worst = result

    if worst is not None:
        return worst

    return TestResult(
        test_id=test_id,
        description=description,
        passed=True,
        message=(
            f"All {len(relevant)} events validate against the 1.0.0 envelope. "
            f"{carrying_new_fields} "
            f"{'carries' if carrying_new_fields == 1 else 'carry'} a field "
            "added since 1.0.0, so the check is exercising the "
            "compatibility rather than passing on an absence."
            if carrying_new_fields else
            f"All {len(relevant)} events validate against the 1.0.0 envelope. "
            "None carries a field added since 1.0.0, so this run says nothing "
            "about forward compatibility: the producer has not used the new "
            "fields."
        ),
        severity=Severity.INFO if not carrying_new_fields else Severity.INFO,
        spec_reference="Chapter 12 §12.4",
    )


