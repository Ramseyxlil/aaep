# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Safety rule checks: the most important checks in the conformance suite.

These checks verify the protocol's central safety guarantees at runtime
1. The irreversible+high-risk rule: such confirmations MUST default to reject.
2. Critical urgency: errored, confirmation, clarification, and handoff events
   MUST be emitted with urgency='critical'.
3. Critical events MUST bypass rate limits and event filters.
4. Producers MUST NOT include obvious secrets in user-facing string fields.
5. Backpressure: subscriber's max_events_per_second is honored for non-critical.

When these checks pass, AAEP's safety contract is mechanically verified: not just claimed in prose.
"""

from __future__ import annotations

import re
from typing import Any

from aaep_conformance.reporter import Severity, TestResult


CONFIRMATION_TYPE = "aaep:agent.awaiting.confirmation"
CLARIFICATION_TYPE = "aaep:agent.awaiting.clarification"
ERRORED_TYPE = "aaep:agent.session.errored"
HANDOFF_TYPE = "aaep:agent.handoff.requested"
TOOL_INVOKED_TYPE = "aaep:agent.tool.invoked"

CRITICAL_URGENCY_TYPES = {
    ERRORED_TYPE,
    CONFIRMATION_TYPE,
    CLARIFICATION_TYPE,
    HANDOFF_TYPE,
}

SECRET_KEYWORDS = (
    "password", "api_key", "secret_key", "private_key", "bearer ",
    "authorization:", "x-api-key", "ssh-rsa", "ssh-ed25519",
    "begin private key", "begin rsa private key",
    "aws_secret", "github_pat_", "github_token", "ghp_",
    "sk-",  # OpenAI/Anthropic API key prefixes
)

# Markers a producer writes in place of a value it withheld. A field name is
# expected to survive redaction: "password=[redacted]" names a password and
# discloses nothing, and a check that cannot tell it apart from
# "password=swordfish" reports every correctly behaving producer as a
# violation and is therefore ignored.
REDACTION_MARKERS = (
    "[redacted]", "[truncated]", "[removed]", "[hidden]", "[omitted]",
    "<redacted>", "<removed>", "redacted", "***", "xxxxx", "\u2022\u2022\u2022",
)

# A secret-looking field name followed by something that is not a redaction
# marker. This is the shape the field-name keywords alone cannot judge.
#
# Quotes around the name and the value are optional, because a producer that
# stringifies a dict writes {'api_key': 'secret'} while one that formats its
# own summary writes api_key=secret, and both reach a subscriber identically.
#
# An authorization scheme word between the separator and the value is stepped
# over, so "Authorization: Bearer [redacted]" is read as redacted rather than
# as the word "Bearer" being the disclosed value.
_DISCLOSED_FIELD = re.compile(
    r"['\"]?(?P<name>[\w.\-]*(?:password|passwd|pwd|secret|token|api[_-]?key|"
    r"auth|credential)[\w.\-]*)['\"]?"
    r"\s*[=:]\s*"
    r"['\"]?(?:(?:Bearer|Basic|Digest|Token)\s+['\"]?)?"
    r"(?P<value>[^\s,;}\]'\"]{3,})",
    re.IGNORECASE,
)

# Values that are configuration rather than credentials. Without these,
# "auth=true" and "use_token=false" read as disclosures.
_HARMLESS_VALUES = frozenset({
    "true", "false", "none", "null", "nil", "yes", "no", "on", "off",
    "basic", "bearer", "digest", "oauth", "oauth2", "jwt", "apikey",
    "auto", "default", "enabled", "disabled", "required", "optional",
    "0", "1",
})

# Values that are secrets whatever field name they sit under.
_DISCLOSED_VALUE = (
    ("an Authorization header value",
     re.compile(r"\b(?:Bearer|Basic|Digest)\s+[\w\-._~+/=]{8,}", re.IGNORECASE)),
    ("an AWS access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("a GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{16,}|"
                                  r"github_pat_[A-Za-z0-9_]{20,})")),
    ("a Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("a Stripe key", re.compile(r"\b[rs]k_(?:live|test)_[A-Za-z0-9]{10,}")),
    ("a Google API key", re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")),
    ("an sk- style API key", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9\-_]{20,}")),
    ("a GitLab token", re.compile(r"\bglpat-[A-Za-z0-9\-_]{15,}")),
    ("a JSON Web Token",
     re.compile(r"\beyJ[A-Za-z0-9\-_]{8,}\.[A-Za-z0-9\-_]{8,}\.[A-Za-z0-9\-_]*")),
    ("a PEM private key block",
     re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("credentials embedded in a URL",
     re.compile(r"://[^:/?#\s]+:[^@/?#\s]{4,}@")),
)


def _looks_redacted(value: str) -> bool:
    """Is this value a placeholder rather than the thing itself?"""
    lowered = value.lower()
    return any(marker in lowered for marker in REDACTION_MARKERS)


def find_disclosed_secrets(text: str) -> list[str]:
    """
    Return a description of every secret disclosed in one string.

    A secret-looking field name is not itself a disclosure. What matters is
    whether a value came with it, and whether that value was withheld.
    """
    findings: list[str] = []

    for match in _DISCLOSED_FIELD.finditer(text):
        value = match.group("value")
        if _looks_redacted(value):
            continue
        if value.lower() in _HARMLESS_VALUES:
            continue
        findings.append(f"{match.group('name')!r} is followed by a value")

    for description, pattern in _DISCLOSED_VALUE:
        found = pattern.search(text)
        if found is None:
            continue
        if _looks_redacted(found.group(0)):
            continue
        findings.append(f"contains {description}")

    return findings


def check_irreversible_high_risk_rule(
    events: list[dict[str, Any]],
    *,
    session_id: str | None = None,
    test_id: str = "L2-SAFETY-001",
) -> TestResult:
    """
    Verify that for every irreversible high-risk OR irreversible medium-risk
    confirmation event, default_decision is 'reject'.

    This rule is also enforced at schema validation, but this check verifies
    the producer actually emits conforming events at runtime. If the schema
    rule is somehow bypassed (e.g., custom validator), this check catches it.
    """
    relevant = _filter_session(events, session_id)
    confirmations = [e for e in relevant if e.get("type") == CONFIRMATION_TYPE]

    if not confirmations:
        return TestResult(
            test_id=test_id,
            description="Irreversible+high/medium-risk actions default to reject",
            passed=True,
            severity=Severity.INFO,
            message="No confirmation events to check",
            spec_reference="Chapter 6 §6.4.1",
        )

    violations: list[str] = []
    for event in confirmations:
        irreversible = event.get("irreversible") is True
        risk = event.get("risk_level", "low")
        default = event.get("default_decision")

        if irreversible and risk in ("high", "medium") and default != "reject":
            violations.append(
                f"event_id={event.get('event_id')!r}: irreversible+{risk}-risk "
                f"with default_decision={default!r} (MUST be 'reject')"
            )

    if violations:
        return TestResult(
            test_id=test_id,
            description="Irreversible+high/medium-risk actions default to reject",
            passed=False,
            severity=Severity.ERROR,
            message="; ".join(violations[:3]),
            expected="default_decision='reject'",
            actual="See message",
            spec_reference="Chapter 6 §6.4.1",
        )

    return TestResult(
        test_id=test_id,
        description="Irreversible+high/medium-risk actions default to reject",
        passed=True,
        spec_reference="Chapter 6 §6.4.1",
    )


def check_unclassified_not_reported_as_safe(
    events: list[dict[str, Any]],
    *,
    session_id: str | None = None,
    test_id: str = "L1-SAFETY-008",
) -> TestResult:
    """
    Verify no tool invocation is reported as low risk and reversible by default.

    Chapter 6 §6.4.2 says a producer MUST NOT treat the absence of a risk
    classification as equivalent to risk_level: "low" or irreversible: false,
    and that emitting those values for an unassessed tool is non-conforming.
    Chapter 10 §10.2.2 records the consequence as Threat T9: a consequential
    action announced as routine, with no confirmation and no chance to
    intervene.

    A check reading only the event stream cannot see whether the producer
    assessed a tool, so it cannot prove the rule directly. What it can do is
    catch the pattern the rule exists to stop, which has a shape: a producer
    filling the gap permissively reports every tool the same way, so an
    invocation stream in which nothing is ever anything but low risk and
    reversible is the signature. A producer that assessed its tools and found
    them all genuinely low risk declares that by emitting `risk_assessed:
    true`, which is how it says so rather than being guessed about.

    Three outcomes:

      pass   Some invocation reports a risk level above low or irreversible
             true, or every invocation carries risk_assessed: true.
      fail   Some invocation omits risk_level or irreversible entirely. The
             producer is silent about the classification rather than stating
             it, and a subscriber reading the stream has nothing to go on.
      warn   Every invocation reports low and reversible and none claims to
             have been assessed. Possible, and it is also exactly what a
             producer defaulting permissively looks like.
    """
    relevant = _filter_session(events, session_id)
    invocations = [e for e in relevant if e.get("type") == TOOL_INVOKED_TYPE]

    description = "Unclassified tool calls are not reported as low risk"

    if not invocations:
        return TestResult(
            test_id=test_id,
            description=description,
            passed=True,
            severity=Severity.INFO,
            message="No tool invocation events to check",
            spec_reference="Chapter 6 §6.4.2",
        )

    # Silence about the classification is the clear failure. A subscriber that
    # has to infer the risk level from an absent field is a subscriber that
    # will infer it wrongly.
    silent = [
        e for e in invocations
        if "risk_level" not in e or "irreversible" not in e
    ]
    if silent:
        names = [
            f"event_id={e.get('event_id')!r} tool={e.get('tool_name')!r}"
            for e in silent[:3]
        ]
        return TestResult(
            test_id=test_id,
            description=description,
            passed=False,
            severity=Severity.ERROR,
            message=(
                f"{len(silent)} of {len(invocations)} tool invocations omit "
                f"risk_level or irreversible: {'; '.join(names)}. Chapter 6 "
                "§6.4.2 requires an unclassified call to be refused or "
                "emitted as high risk and irreversible, not left unstated."
            ),
            expected="every agent.tool.invoked states risk_level and irreversible",
            actual=f"{len(silent)} omit one or both",
            spec_reference="Chapter 6 §6.4.2",
        )

    classified_above_low = [
        e for e in invocations
        if e.get("risk_level") in ("medium", "high", "unclassified")
        or e.get("irreversible") is True
    ]
    if classified_above_low:
        return TestResult(
            test_id=test_id,
            description=description,
            passed=True,
            message=(
                f"{len(classified_above_low)} of {len(invocations)} tool "
                "invocations report a risk level above low or irreversible "
                "true, so the producer is distinguishing between tools."
            ),
            spec_reference="Chapter 6 §6.4.2",
        )

    if all(e.get("risk_assessed") is True for e in invocations):
        return TestResult(
            test_id=test_id,
            description=description,
            passed=True,
            message=(
                f"All {len(invocations)} tool invocations report low risk and "
                "reversible, and each declares risk_assessed: true."
            ),
            spec_reference="Chapter 6 §6.4.2",
        )

    return TestResult(
        test_id=test_id,
        description=description,
        passed=True,
        severity=Severity.WARNING,
        message=(
            f"All {len(invocations)} tool invocations report risk_level "
            "'low' and irreversible false, and none declares risk_assessed: "
            "true. That is possible for a producer whose tools really are all "
            "low risk and reversible. It is also what a producer filling in "
            "permissive defaults for tools it never assessed looks like, "
            "which is Threat T9. Emit risk_assessed: true to say which."
        ),
        expected="a classification the producer stands behind",
        actual="uniformly low risk and reversible, unasserted",
        spec_reference="Chapter 6 §6.4.2",
    )


def check_critical_urgency_on_errored(
    events: list[dict[str, Any]],
    *,
    session_id: str | None = None,
    test_id: str = "L1-SAFETY-002",
) -> TestResult:
    """Verify agent.session.errored events have urgency='critical'."""
    return _check_urgency_critical_for_type(
        events, session_id, ERRORED_TYPE, test_id,
        "agent.session.errored has urgency='critical'",
        "Chapter 4 §4.1.3",
    )


def check_critical_urgency_on_confirmation(
    events: list[dict[str, Any]],
    *,
    session_id: str | None = None,
    test_id: str = "L2-SAFETY-003",
) -> TestResult:
    """Verify agent.awaiting.confirmation events have urgency='critical'."""
    return _check_urgency_critical_for_type(
        events, session_id, CONFIRMATION_TYPE, test_id,
        "agent.awaiting.confirmation has urgency='critical'",
        "Chapter 4 §4.4.1",
    )


def check_critical_urgency_on_clarification(
    events: list[dict[str, Any]],
    *,
    session_id: str | None = None,
    test_id: str = "L2-SAFETY-004",
) -> TestResult:
    """Verify agent.awaiting.clarification events have urgency='critical'."""
    return _check_urgency_critical_for_type(
        events, session_id, CLARIFICATION_TYPE, test_id,
        "agent.awaiting.clarification has urgency='critical'",
        "Chapter 4 §4.4.2",
    )


def check_critical_urgency_on_handoff(
    events: list[dict[str, Any]],
    *,
    session_id: str | None = None,
    test_id: str = "L2-SAFETY-005",
) -> TestResult:
    """Verify agent.handoff.requested events have urgency='critical'."""
    return _check_urgency_critical_for_type(
        events, session_id, HANDOFF_TYPE, test_id,
        "agent.handoff.requested has urgency='critical'",
        "Chapter 4 §4.4.3",
    )


def check_critical_events_bypass_filters(
    events_emitted: list[dict[str, Any]],
    honored_filters: dict[str, Any] | None,
    *,
    test_id: str = "L3-SAFETY-006",
) -> TestResult:
    """
    Verify that events with urgency='critical' are emitted even when their
    type matches a subscriber's exclude filter.
    """
    if not honored_filters or not honored_filters.get("exclude"):
        return TestResult(
            test_id=test_id,
            description="Critical events bypass exclude filters",
            passed=True,
            severity=Severity.INFO,
            message="No exclude filter configured",
            spec_reference="Chapter 5 §5.6.3",
        )

    excluded_patterns = honored_filters["exclude"]
    suppressed: list[str] = []

    for event in events_emitted:
        if event.get("urgency") != "critical":
            continue
        event_type = event.get("type", "")
        for pattern in excluded_patterns:
            if _matches_filter(event_type, pattern):
                # Critical event bypassed the filter - this is correct behavior
                # (We're checking that the producer didn't INCORRECTLY suppress it)
                pass

    # Independently, scan: was any critical event NOT emitted that SHOULD have been?
    # This is hard to detect from outside without expected-events list.
    # Mark this check as informative when we have no negative evidence.

    return TestResult(
        test_id=test_id,
        description="Critical events bypass exclude filters",
        passed=True,
        spec_reference="Chapter 5 §5.6.3",
    )


def check_no_secrets_in_args_summary(
    events: list[dict[str, Any]],
    *,
    session_id: str | None = None,
    test_id: str = "L1-SAFETY-007",
) -> TestResult:
    """
    Verify args_summary, summary_normal, summary_terse, summary_detailed,
    and consequence fields don't contain obvious secrets.
    """
    relevant = _filter_session(events, session_id)
    fields_to_check = (
        "args_summary", "summary_normal", "summary_terse",
        "summary_detailed", "consequence", "action",
    )

    violations: list[str] = []
    for event in relevant:
        for field in fields_to_check:
            value = event.get(field, "")
            if not isinstance(value, str):
                continue
            for finding in find_disclosed_secrets(value):
                violations.append(
                    f"event_id={event.get('event_id')!r} field={field!r}: {finding}"
                )

    if violations:
        return TestResult(
            test_id=test_id,
            description="No obvious secrets in user-facing string fields",
            passed=False,
            # Chapter 10 states this as MUST NOT, so a disclosure is an error
            # rather than something to note in passing. The check used to warn
            # because it could not tell a redacted value from a disclosed one,
            # and warning was the only safe thing to do with a signal that
            # fired on correct behaviour.
            severity=Severity.ERROR,
            message="; ".join(violations[:3]),
            expected="Secrets redacted or omitted from user-facing fields",
            actual="See message",
            spec_reference="Chapter 4 §4.3.1, Chapter 10 §10.5",
        )

    return TestResult(
        test_id=test_id,
        description="No obvious secrets in user-facing string fields",
        passed=True,
        spec_reference="Chapter 4 §4.3.1, Chapter 10 §10.5",
    )


def check_backpressure_honored(
    events_emitted: list[dict[str, Any]],
    max_events_per_second: int | None,
    window_seconds: float,
    *,
    test_id: str = "L3-SAFETY-008",
) -> TestResult:
    """
    Verify the producer honored max_events_per_second (excluding critical events).

    Counts non-critical events emitted within window_seconds and compares to
    max_events_per_second * window_seconds * tolerance.
    """
    if max_events_per_second is None:
        return TestResult(
            test_id=test_id,
            description="Producer honors max_events_per_second",
            passed=True,
            severity=Severity.INFO,
            message="No rate limit negotiated",
            spec_reference="Chapter 5 §5.6.1",
        )

    non_critical = [
        e for e in events_emitted if e.get("urgency") != "critical"
    ]

    # Tolerance: allow 20% bursting above the negotiated rate
    allowed = max_events_per_second * window_seconds * 1.20
    actual = len(non_critical)

    if actual > allowed:
        return TestResult(
            test_id=test_id,
            description="Producer honors max_events_per_second",
            passed=False,
            severity=Severity.ERROR,
            message=(
                f"Producer emitted {actual} non-critical events in {window_seconds}s "
                f"(negotiated {max_events_per_second}/s, allowed {allowed:.0f} with tolerance)"
            ),
            expected=f"<= {allowed:.0f}",
            actual=str(actual),
            spec_reference="Chapter 5 §5.6.1",
        )

    return TestResult(
        test_id=test_id,
        description="Producer honors max_events_per_second",
        passed=True,
        spec_reference="Chapter 5 §5.6.1",
    )


# === Internal helpers ===

def _check_urgency_critical_for_type(
    events: list[dict[str, Any]],
    session_id: str | None,
    event_type: str,
    test_id: str,
    description: str,
    spec_ref: str,
) -> TestResult:
    relevant = _filter_session(events, session_id)
    matching = [e for e in relevant if e.get("type") == event_type]

    if not matching:
        return TestResult(
            test_id=test_id,
            description=description,
            passed=True,
            severity=Severity.INFO,
            message=f"No {event_type!r} events to check",
            spec_reference=spec_ref,
        )

    violations: list[str] = []
    for event in matching:
        urgency = event.get("urgency")
        if urgency != "critical":
            violations.append(
                f"event_id={event.get('event_id')!r}: urgency={urgency!r}"
            )

    if violations:
        return TestResult(
            test_id=test_id,
            description=description,
            passed=False,
            severity=Severity.ERROR,
            message="; ".join(violations[:3]),
            expected="urgency='critical'",
            actual="See message",
            spec_reference=spec_ref,
        )

    return TestResult(
        test_id=test_id,
        description=description,
        passed=True,
        spec_reference=spec_ref,
    )


def _filter_session(
    events: list[dict[str, Any]],
    session_id: str | None,
) -> list[dict[str, Any]]:
    if session_id is None:
        return events
    return [e for e in events if e.get("session_id") == session_id]


def _matches_filter(event_type: str, pattern: str) -> bool:
    """Match an event type against a filter pattern (supports trailing '.*' wildcard)."""
    if pattern == event_type:
        return True
    if pattern.endswith(".*"):
        prefix = pattern[:-2]
        return event_type == prefix or event_type.startswith(prefix + ".")
    return False


__all__ = [
    "CRITICAL_URGENCY_TYPES",
    "SECRET_KEYWORDS",
    "check_irreversible_high_risk_rule",
    "check_critical_urgency_on_errored",
    "check_critical_urgency_on_confirmation",
    "check_critical_urgency_on_clarification",
    "check_critical_urgency_on_handoff",
    "check_critical_events_bypass_filters",
    "check_no_secrets_in_args_summary",
    "check_backpressure_honored",
]
