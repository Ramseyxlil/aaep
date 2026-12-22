# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Optional conformance dimensions.

The three conformance levels are a ladder: Level 2 includes everything in
Level 1, Level 3 includes everything in Level 2, and an implementation is at
exactly one of them. That is the right shape for the core protocol, where each
level adds capability the one below does not have.

It is the wrong shape for everything else. An implementation that handles
right-to-left text, or that redacts PHI to a HIPAA-aware pattern list, is not
at a higher level than one that does not: it is at the same level, doing
something additional. Putting those on the ladder would mean either a Level 4
that most implementations should not aim for, or a Level 2 that some
implementations cannot reach for reasons nothing to do with Level 2.

So dimensions are labels, orthogonal to the levels, and a claim reads:

    Level 2, multilingual

rather than a number that conflates the two. An implementation claims a
dimension by passing its checks; it is not ranked by how many it has.

### Why two of them and not a dozen

These are the two this repository has extensions for, so they are the two
that can be checked rather than described. A dimension nobody can run is a
dimension that means whatever the claimant says it means, which is worse than
no dimension. Chapter 9 §9.6 covers profile conformance in general; this is
the machinery for the two profiles that exist.

### What a dimension is not

It is not a certification and it is not a grade. Passing `multilingual` says
an implementation does the mechanical things a multilingual deployment needs:
it declares the language, it declares the direction, it isolates interpolated
values. It says nothing about whether the translations are any good, which no
test can answer and a native speaker can.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from aaep_conformance.reporter import Severity, TestResult

#: The dimension identifiers. Lower case with a hyphen, matching the way
#: capability names are written everywhere else in the protocol.
MULTILINGUAL = "multilingual"
MEDICAL_PROFILE = "medical-profile"

DIMENSIONS: tuple[str, ...] = (MULTILINGUAL, MEDICAL_PROFILE)


@dataclass
class DimensionResult:
    """
    Whether an implementation can claim one dimension, and why.

    `claimed` is the answer. `results` is every check that was run, so a
    report can show the working rather than a verdict.

    `not_applicable` is separate from failing, and the distinction matters. An
    implementation that never emits an event with human-readable text in a
    non-English language has not failed the multilingual dimension; it has not
    exercised it, and reporting that as a failure would push implementers
    towards claiming a dimension they have no use for.
    """

    dimension: str
    claimed: bool
    not_applicable: bool = False
    results: list[TestResult] = field(default_factory=list)
    reason: str = ""

    @property
    def failures(self) -> list[TestResult]:
        return [r for r in self.results if not r.passed]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dimension": self.dimension,
            "claimed": self.claimed,
            "not_applicable": self.not_applicable,
            "reason": self.reason,
            "checks_run": len(self.results),
            "checks_failed": len(self.failures),
        }


def _result(
    test_id: str,
    description: str,
    passed: bool,
    *,
    message: str = "",
    severity: Severity | None = None,
    reference: str = "",
) -> TestResult:
    return TestResult(
        test_id=test_id,
        description=description,
        passed=passed,
        severity=severity or (Severity.INFO if passed else Severity.ERROR),
        message=message,
        spec_reference=reference,
    )


def check_multilingual(events: list[dict[str, Any]]) -> DimensionResult:
    """
    Whether an implementation can claim the multilingual dimension.

    What is checked is what a multilingual deployment mechanically needs, and
    each of these is something a monolingual implementation gets wrong by
    omission rather than by error:

      DIM-ML-001  every event with human-readable text declares its language
      DIM-ML-002  every event that declares a language declares a direction
      DIM-ML-003  a right-to-left language is declared as rtl, not ltr
      DIM-ML-004  the producer says what other languages it can provide
      DIM-ML-005  text in a tonal language carries a pace_wpm hint

    Not applicable when no event carries text in a language other than
    English. See the note on DimensionResult.not_applicable.
    """
    from aaep_conformance.checks.envelope import HUMAN_READABLE_FIELDS

    with_text = [
        event for event in events
        if isinstance(event, dict) and any(
            isinstance(event.get(f), str) and event[f].strip()
            for f in HUMAN_READABLE_FIELDS
        )
    ]

    def declared_language(event: dict[str, Any]) -> str | None:
        hints = event.get("localization_hints")
        if isinstance(hints, dict):
            language = hints.get("primary_language")
            if isinstance(language, str) and language:
                return language
        language = event.get("language")
        return language if isinstance(language, str) and language else None

    non_english = [
        event for event in with_text
        if (declared_language(event) or "en").split("-")[0].lower() != "en"
    ]

    if not non_english:
        return DimensionResult(
            dimension=MULTILINGUAL,
            claimed=False,
            not_applicable=True,
            reason=(
                "No event carried human-readable text in a language other "
                "than English, so this dimension was not exercised. That is "
                "not a failure: an implementation serving one language has "
                "no use for it."
            ),
        )

    results: list[TestResult] = []

    missing_language = [e for e in with_text if declared_language(e) is None]
    results.append(_result(
        "DIM-ML-001",
        "Every event with human-readable text declares its language",
        not missing_language,
        message=(
            f"{len(missing_language)} of {len(with_text)} events with text "
            "declare no primary_language. A subscriber cannot select a voice "
            "for text whose language it was not told."
            if missing_language else
            f"All {len(with_text)} events with text declare a language."
        ),
        reference="Chapter 11 §11.1",
    ))

    missing_direction = []
    wrong_direction = []
    for event in non_english:
        hints = event.get("localization_hints")
        hints = hints if isinstance(hints, dict) else {}
        direction = hints.get("text_direction")
        language = (declared_language(event) or "").split("-")[0].lower()
        if not isinstance(direction, str):
            missing_direction.append(event)
        elif language in _RTL_SUBTAGS and direction == "ltr":
            wrong_direction.append(event)

    results.append(_result(
        "DIM-ML-002",
        "Every non-English event declares a text direction",
        not missing_direction,
        message=(
            f"{len(missing_direction)} events declare a language and no "
            "text_direction. The default is ltr, so a right-to-left "
            "language with no direction renders backwards."
            if missing_direction else "Every non-English event declares one."
        ),
        reference="Chapter 11 §11.4",
    ))

    results.append(_result(
        "DIM-ML-003",
        "A right-to-left language is not declared as left to right",
        not wrong_direction,
        message=(
            f"{len(wrong_direction)} events declare a right-to-left language "
            "with text_direction: ltr. This is the one combination that is "
            "always wrong: the text renders in the wrong order and a screen "
            "reader reads it in the wrong order."
            if wrong_direction else "No event contradicts its own language."
        ),
        reference="Chapter 11 §11.4",
    ))

    declares_available = any(
        isinstance(e.get("localization_hints"), dict)
        and isinstance(e["localization_hints"].get("available_languages"), list)
        and e["localization_hints"]["available_languages"]
        for e in non_english
    )
    results.append(_result(
        "DIM-ML-004",
        "The producer declares what other languages it can provide",
        declares_available,
        severity=Severity.WARNING if not declares_available else Severity.INFO,
        message=(
            "No event carries available_languages. A subscriber cannot ask "
            "for a language it does not know the producer has, so without "
            "this the negotiation in Chapter 11 §11.2 cannot happen."
            if not declares_available else
            "available_languages is declared."
        ),
        reference="Chapter 11 §11.2",
    ))

    tonal = [
        e for e in non_english
        if (declared_language(e) or "").split("-")[0].lower() in _TONAL_SUBTAGS
    ]
    with_pace = [e for e in tonal if isinstance(e.get("pace_wpm"), int)]
    if tonal:
        results.append(_result(
            "DIM-ML-005",
            "Text in a tonal language carries a speech rate hint",
            len(with_pace) == len(tonal),
            severity=(
                Severity.WARNING if len(with_pace) != len(tonal)
                else Severity.INFO
            ),
            message=(
                f"{len(tonal) - len(with_pace)} of {len(tonal)} events in a "
                "tonal language carry no pace_wpm. Tone is carried in pitch "
                "contour, and an engine running at a rate tuned for a "
                "non-tonal language runs the tones together, which changes "
                "the words."
                if len(with_pace) != len(tonal) else
                f"All {len(tonal)} events in a tonal language carry one."
            ),
            reference="Chapter 3 §3.4.5",
        ))

    blocking = [r for r in results if not r.passed and r.severity == Severity.ERROR]
    return DimensionResult(
        dimension=MULTILINGUAL,
        claimed=not blocking,
        results=results,
        reason=(
            "; ".join(r.description for r in blocking) if blocking else
            "Every multilingual check passed. This says the mechanical things "
            "are right: the language, the direction and the rate are "
            "declared. It says nothing about whether the translations are "
            "good, which no test can answer."
        ),
    )


def check_medical_profile(events: list[dict[str, Any]]) -> DimensionResult:
    """
    Whether an implementation can claim the medical-profile dimension.

      DIM-MED-001  no event carries an obvious patient identifier
      DIM-MED-002  every event carries audit metadata
      DIM-MED-003  the audit metadata states a purpose of use
      DIM-MED-004  the patient identifier in audit metadata is hashed
      DIM-MED-005  clinical tool calls are not reported as low risk

    Not applicable when no event declares the medical extension. An
    implementation with no medical deployment is not failing this.

    DIM-MED-001 uses the medical extension's own pattern list when it is
    installed, and a narrow built-in list when it is not. The narrow list
    finds less, and the check says which one ran rather than reporting a
    weaker result as a pass.
    """
    declaring = [
        event for event in events
        if isinstance(event, dict)
        and isinstance(event.get("extensions"), dict)
        and "aaep-ext-medical-hipaa" in event["extensions"]
    ]

    if not declaring:
        return DimensionResult(
            dimension=MEDICAL_PROFILE,
            claimed=False,
            not_applicable=True,
            reason=(
                "No event declared the medical extension, so this dimension "
                "was not exercised."
            ),
        )

    from aaep_conformance.checks.envelope import HUMAN_READABLE_FIELDS

    results: list[TestResult] = []

    detector, detector_name = _phi_detector()
    leaking = []
    for event in declaring:
        for field_name in HUMAN_READABLE_FIELDS:
            value = event.get(field_name)
            if isinstance(value, str) and value and detector(value):
                leaking.append((event.get("event_id"), field_name))
                break

    results.append(_result(
        "DIM-MED-001",
        "No event carries an obvious patient identifier in its text",
        not leaking,
        message=(
            f"{len(leaking)} events carry something that looks like a patient "
            f"identifier, found by {detector_name}: "
            + "; ".join(f"{eid} in {f}" for eid, f in leaking[:3])
            if leaking else
            f"No identifier found by {detector_name} in "
            f"{len(declaring)} events."
        ),
        reference="Chapter 10 §10.5.1",
    ))

    def medical_block(event: dict[str, Any]) -> dict[str, Any]:
        block = event["extensions"]["aaep-ext-medical-hipaa"]
        return block if isinstance(block, dict) else {}

    without_audit = [
        e for e in declaring
        if not isinstance(medical_block(e).get("audit_metadata"), dict)
    ]
    results.append(_result(
        "DIM-MED-002",
        "Every event declaring the medical extension carries audit metadata",
        not without_audit,
        message=(
            f"{len(without_audit)} of {len(declaring)} declaring events carry "
            "no audit_metadata. HIPAA §164.312(b) requires a mechanism that "
            "records activity in systems containing PHI, and an event with no "
            "audit metadata cannot be part of one."
            if without_audit else
            f"All {len(declaring)} declaring events carry it."
        ),
        reference="Chapter 7 §7.10",
    ))

    with_audit = [e for e in declaring if e not in without_audit]
    without_purpose = [
        e for e in with_audit
        if not isinstance(
            medical_block(e)["audit_metadata"].get("purpose_of_use"), str
        )
    ]
    results.append(_result(
        "DIM-MED-003",
        "Audit metadata states a purpose of use",
        not without_purpose,
        message=(
            f"{len(without_purpose)} events carry audit metadata with no "
            "purpose_of_use. A review asking why PHI was accessed has "
            "nothing to read."
            if without_purpose else "Every audit block states one."
        ),
        reference="Chapter 7 §7.10",
    ))

    unhashed = []
    for event in with_audit:
        metadata = medical_block(event)["audit_metadata"]
        for key, value in metadata.items():
            if "patient" not in key.lower():
                continue
            if isinstance(value, str) and not value.startswith("sha256:"):
                unhashed.append((event.get("event_id"), key))
    results.append(_result(
        "DIM-MED-004",
        "A patient identifier in audit metadata is hashed",
        not unhashed,
        message=(
            f"{len(unhashed)} audit blocks carry an unhashed patient "
            "identifier. An audit log is kept on purpose for years, so an "
            "identifier reaching one is not a transient disclosure."
            if unhashed else "Every patient identifier is hashed."
        ),
        reference="Chapter 10 §10.5.2",
    ))

    invocations = [
        e for e in declaring if e.get("type") == "aaep:agent.tool.invoked"
    ]
    uniformly_low = bool(invocations) and all(
        e.get("risk_level") == "low" and e.get("irreversible") is False
        for e in invocations
    )
    results.append(_result(
        "DIM-MED-005",
        "Clinical tool calls are not all reported as low risk",
        not uniformly_low,
        severity=Severity.WARNING if uniformly_low else Severity.INFO,
        message=(
            f"All {len(invocations)} tool invocations in a medical session "
            "report low risk and reversible. Possible, and it is also what a "
            "producer that is not applying the medical risk classification "
            "looks like."
            if uniformly_low else
            f"{len(invocations)} tool invocations, not uniformly low risk."
        ),
        reference="Chapter 6 §6.4.2",
    ))

    blocking = [r for r in results if not r.passed and r.severity == Severity.ERROR]
    return DimensionResult(
        dimension=MEDICAL_PROFILE,
        claimed=not blocking,
        results=results,
        reason=(
            "; ".join(r.description for r in blocking) if blocking else
            "Every medical-profile check passed. This is not a statement "
            "about HIPAA compliance, which is a property of a deployment and "
            "not of a protocol implementation."
        ),
    )


def check_dimensions(events: list[dict[str, Any]]) -> list[DimensionResult]:
    """Run every dimension's checks over one event stream."""
    return [check_multilingual(events), check_medical_profile(events)]


def format_claim(level: int, dimensions: list[DimensionResult]) -> str:
    """
    The conformance claim an implementation may make, as a sentence.

    Dimensions are listed after the level, not folded into it, because they
    are not a higher level. See the module docstring.
    """
    claimed = [d.dimension for d in dimensions if d.claimed]
    if not claimed:
        return f"Level {level}"
    return f"Level {level}, " + ", ".join(sorted(claimed))


#: Language subtags written right to left, for DIM-ML-003. The same list the
#: multilingual extension carries; repeated here because the conformance suite
#: must not depend on an extension in order to check it.
_RTL_SUBTAGS: frozenset[str] = frozenset({
    "ar", "he", "fa", "ur", "ps", "sd", "ug", "yi", "dv", "ckb", "arc", "syr",
})

#: Tonal languages this suite knows about, for DIM-ML-005.
_TONAL_SUBTAGS: frozenset[str] = frozenset({
    "yo", "ig", "zh", "vi", "th", "my", "pa", "lo",
})


def _phi_detector():
    """
    A function that says whether a string looks like it carries PHI.

    Prefers the medical extension's pattern list, which is the real one. Falls
    back to a narrow built-in list, and reports which ran: a weaker check
    reported as a pass would let an implementation claim the dimension on the
    strength of a check that was not looking.
    """
    try:
        from aaep_ext_medical_hipaa.redaction import is_likely_phi
    except ImportError:
        import re

        patterns = [
            re.compile(r"\bMRN[-:\s]*[0-9]{6,12}\b", re.IGNORECASE),
            re.compile(r"\b\d{3}[-\s]?\d{2}[-\s]?\d{4}\b"),
            re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        ]

        def narrow(text: str) -> bool:
            return any(p.search(text) for p in patterns)

        return narrow, (
            "a narrow built-in list, because the medical extension is not "
            "installed. Install aaep-ext-medical-hipaa for the full pattern "
            "set"
        )
    return is_likely_phi, "the medical extension's pattern list"
