# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
redaction.py: PHI pattern detection and replacement.

Implements the redaction rules documented in the extension README. Three
strictness levels
    strict: replace any detected PHI pattern with a placeholder
    relaxed: replace only definite identifiers (SSN, MRN); leave other patterns
    none: pass through (use only in BAA-cleared, locally-trusted contexts)

The patterns are heuristic, not exhaustive. Production deployments SHOULD
use a HIPAA-certified de-identification pipeline (e.g., Microsoft Presidio,
Amazon Comprehend Medical) for higher accuracy.
"""

from __future__ import annotations

import re
from enum import Enum
from typing import Pattern


class RedactionLevel(str, Enum):
    """Redaction strictness levels."""

    STRICT = "strict"
    RELAXED = "relaxed"
    NONE = "none"


# PHI pattern catalog. Order matters: more-specific patterns first so that
# e.g. SSN replacement happens before generic number replacement.
PHI_PATTERNS: list[tuple[str, Pattern[str], str, set[RedactionLevel]]] = [
    # === Definite identifiers (replaced at all levels above NONE) ===

    # Medical Record Number patterns:
    # MRN12345678, MRN-12345678, MRN:12345678, "MRN" then 6-12 digits
    (
        "MRN",
        re.compile(r"\bMRN[-:\s]*([0-9]{6,12})\b", re.IGNORECASE),
        "[MRN]",
        {RedactionLevel.STRICT, RedactionLevel.RELAXED},
    ),

    # Social Security Numbers: 123-45-6789 or 123 45 6789 or 123456789
    (
        "SSN",
        re.compile(r"\b(\d{3}[-\s]?\d{2}[-\s]?\d{4})\b"),
        "[SSN]",
        {RedactionLevel.STRICT, RedactionLevel.RELAXED},
    ),

    # Phone numbers: (555) 123-4567, 555-123-4567, +1 555 123 4567
    (
        "phone",
        # The leading guard is a lookbehind rather than \b so that the opening
        # parenthesis of (555) 555-0142 is inside the match. With \b it is not,
        # and the redacted text keeps a stray bracket: "([PHONE]", which a
        # screen reader reads out as "left paren phone".
        re.compile(
            r"(?<![0-9])(?:\+?1[-.\s]?)?\(?[0-9]{3}\)?[-.\s]?[0-9]{3}[-.\s]?[0-9]{4}(?![0-9])",
        ),
        "[PHONE]",
        {RedactionLevel.STRICT, RedactionLevel.RELAXED},
    ),

    # Email addresses
    (
        "email",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[EMAIL]",
        {RedactionLevel.STRICT, RedactionLevel.RELAXED},
    ),

    # === Less-definite identifiers (strict mode only) ===

    # Dates that could be DOB: 01/01/1950, 1950-01-01, Jan 1, 1950
    (
        "date",
        re.compile(
            r"\b(?:"
            r"(?:0?[1-9]|1[0-2])[-/](?:0?[1-9]|[12][0-9]|3[01])[-/](?:19|20)\d{2}"
            r"|(?:19|20)\d{2}-(?:0?[1-9]|1[0-2])-(?:0?[1-9]|[12][0-9]|3[01])"
            r"|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\.?\s+"
            r"\d{1,2},?\s+(?:19|20)\d{2}"
            r")\b",
        ),
        "[DATE]",
        {RedactionLevel.STRICT},
    ),

    # Names following honorifics: Mr./Mrs./Ms./Dr. + Capitalized words.
    # Heuristic, and it produces false positives on ordinary capitalised
    # words after an abbreviation. Strict mode only.
    #
    # The honorific is captured and kept. It is not an identifier: Safe
    # Harbor (A) covers names, and "Dr." is a role. Keeping it leaves the
    # announcement useful, because "Dr. [NAME] prescribed this" tells a
    # listener who is involved while "[NAME] prescribed this" does not.
    #
    # This replaced a placeholder of "\1[NAME]" that the substitution code
    # then overrode with "[HONORIFIC][NAME]", so the catalogue said one thing,
    # the code did another, and the output lost the honorific either way.
    (
        "name_after_honorific",
        re.compile(
            r"\b((?:Mr|Mrs|Ms|Mx|Dr|Prof|Rev)\.?)\s+"
            r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)*)\b",
        ),
        r"\1 [NAME]",
        {RedactionLevel.STRICT},
    ),

    # Patient labels followed by names: "patient John Smith"
    (
        "patient_named",
        re.compile(
            r"\bpatient\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\b",
            re.IGNORECASE,
        ),
        "patient [NAME]",
        {RedactionLevel.STRICT},
    ),

    # Dosage patterns: 500 mg, 10mg, 2.5 mL, 100 units
    (
        "dose",
        re.compile(
            r"\b(\d+(?:\.\d+)?)\s*(mg|mcg|g|ml|mL|cc|units?|IU|tablets?|"
            r"pills?|drops?|sprays?|puffs?)\b",
        ),
        "[DOSE]",
        {RedactionLevel.STRICT},
    ),

    # ICD-10 codes (e.g., E11.9, I10): diagnostic codes
    (
        "icd10",
        re.compile(r"\b([A-Z]\d{2}(?:\.\d{1,3})?)\b"),
        "[ICD]",
        {RedactionLevel.STRICT},
    ),

    # === Added in extension 1.0, for Safe Harbor coverage ===
    #
    # Everything above covers six of the eighteen identifier categories in
    # 45 CFR §164.514(b)(2). These cover seven more that pattern matching can
    # reach. What it cannot reach is listed in SAFE_HARBOR_CATEGORIES below,
    # and saying so is the point of that table: an extension that silently
    # covers two thirds of the list invites somebody to treat it as
    # de-identification, which it is not.

    # (B) ZIP codes. Five digits, or the ZIP+4 form. Safe Harbor permits the
    # first three digits of a ZIP for areas over 20,000 people and requires
    # 000 below that, so the whole thing goes here rather than being
    # truncated: this extension does not know the population of the area and
    # cannot make that call.
    (
        "zip",
        re.compile(r"\b(?:ZIP|zip code|postal code)[-:\s]*(\d{5}(?:-\d{4})?)\b",
                   re.IGNORECASE),
        "[ZIP]",
        {RedactionLevel.STRICT, RedactionLevel.RELAXED},
    ),

    # (B) Street addresses. The number-plus-street-type shape, which is what
    # a pattern can see. A street name with no number and no type is a
    # proper noun and is covered by (A), which patterns cannot do.
    (
        "street_address",
        re.compile(
            r"\b\d{1,6}\s+(?:[A-Z][a-z]+\s+){0,3}"
            r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Lane|Ln|Drive|Dr"
            r"|Court|Ct|Place|Pl|Way|Terrace|Close|Crescent)\b\.?",
        ),
        "[ADDRESS]",
        {RedactionLevel.STRICT},
    ),

    # (C) Ages over 89. Safe Harbor requires these aggregated into a single
    # "90 or over" category, because a small number of people are that old
    # and an exact age identifies them.
    (
        "age_over_89",
        re.compile(
            r"\b(?:9[0-9]|1[0-9]{2})\s*(?:-|\s)?\s*(?:years?[-\s]old|yo|y/o)\b",
            re.IGNORECASE,
        ),
        "[AGE 90 OR OVER]",
        {RedactionLevel.STRICT, RedactionLevel.RELAXED},
    ),

    # (I, J, K) Health plan beneficiary, account and licence numbers. A
    # labelled alphanumeric identifier. The label is required: an unlabelled
    # alphanumeric string is category (R), which nothing here can see.
    (
        "labelled_identifier",
        re.compile(
            r"\b(?:member(?:\s+id)?|beneficiary|policy|subscriber|account"
            r"|acct|licen[cs]e|certificate|cert)\s*(?:id|number|no\.?|#)?"
            r"[-:\s]*([A-Z0-9][A-Z0-9-]{5,})\b",
            re.IGNORECASE,
        ),
        "[ID]",
        {RedactionLevel.STRICT, RedactionLevel.RELAXED},
    ),

    # (L) Vehicle identifiers. A VIN is 17 characters with no I, O or Q.
    (
        "vin",
        re.compile(r"\b([A-HJ-NPR-Z0-9]{17})\b"),
        "[VIN]",
        {RedactionLevel.STRICT, RedactionLevel.RELAXED},
    ),

    # (M) Device identifiers and serial numbers. Labelled, for the same
    # reason as the identifiers above.
    (
        "device_serial",
        re.compile(
            r"\b(?:serial|device|implant|pump|pacemaker)\s*"
            r"(?:number|no\.?|id|#)?[-:\s]*([A-Z]{0,3}-?[0-9]{5,})\b",
            re.IGNORECASE,
        ),
        "[SERIAL]",
        {RedactionLevel.STRICT, RedactionLevel.RELAXED},
    ),

    # (N) Web URLs. A record system's URL carries a patient identifier in its
    # path more often than not.
    (
        "url",
        re.compile(r"\bhttps?://[^\s<>\"\']+", re.IGNORECASE),
        "[URL]",
        {RedactionLevel.STRICT, RedactionLevel.RELAXED},
    ),

    # (O) IP addresses. IPv4 and the common IPv6 forms.
    (
        "ipv4",
        re.compile(
            r"\b(?:(?:25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])\.){3}"
            r"(?:25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])\b",
        ),
        "[IP]",
        {RedactionLevel.STRICT, RedactionLevel.RELAXED},
    ),
    (
        "ipv6",
        re.compile(r"\b(?:[0-9A-Fa-f]{1,4}:){2,7}[0-9A-Fa-f]{1,4}\b"),
        "[IP]",
        {RedactionLevel.STRICT, RedactionLevel.RELAXED},
    ),
]


#: The eighteen identifier categories of the HIPAA Safe Harbor method,
#: 45 CFR §164.514(b)(2), and what this extension does about each.
#:
#: This table exists to be read before anybody relies on this extension. Six
#: categories cannot be addressed by pattern matching at all, and a redactor
#: that covers twelve of eighteen while saying nothing about the other six
#: invites being treated as de-identification. It is not: Safe Harbor
#: de-identification requires removing all eighteen and having no actual
#: knowledge that the remainder could identify the individual, and nothing
#: automated can establish the second part.
#:
#: Each entry is (letter, description, pattern names, note).
SAFE_HARBOR_CATEGORIES: list[tuple[str, str, tuple[str, ...], str]] = [
    ("A", "Names", ("name_after_honorific", "patient_named"),
     "Partial. A name following an honorific or the word 'patient' is "
     "matched. A bare name is a capitalised word, indistinguishable from a "
     "place, a drug or a hospital, and no pattern can tell them apart. Use a "
     "named-entity recogniser for this; the presidio extra wires one in."),

    ("B", "Geographic subdivisions smaller than a state",
     ("zip", "street_address"),
     "Partial. A labelled ZIP and a numbered street address are matched. A "
     "city or county name is a proper noun, which is category (A)'s problem."),

    ("C", "Dates except year, and ages over 89", ("date", "age_over_89"),
     "Partial. Numeric and abbreviated-month dates are matched, as are ages "
     "stated with a unit. A date written in prose is not."),

    ("D", "Telephone numbers", ("phone",), "Covered."),
    ("E", "Fax numbers", ("phone",),
     "Covered by the telephone pattern, which does not distinguish the two: "
     "a fax number has the same shape."),
    ("F", "Email addresses", ("email",), "Covered."),
    ("G", "Social security numbers", ("ssn",), "Covered."),
    ("H", "Medical record numbers", ("mrn",), "Covered where labelled MRN."),

    ("I", "Health plan beneficiary numbers", ("labelled_identifier",),
     "Covered where labelled. An unlabelled one is category (R)."),
    ("J", "Account numbers", ("labelled_identifier",),
     "Covered where labelled."),
    ("K", "Certificate and licence numbers", ("labelled_identifier",),
     "Covered where labelled."),

    ("L", "Vehicle identifiers and serial numbers", ("vin",),
     "Partial. A 17-character VIN is matched. A licence plate has no "
     "consistent shape across jurisdictions and is not."),

    ("M", "Device identifiers and serial numbers", ("device_serial",),
     "Covered where labelled."),

    ("N", "Web URLs", ("url",), "Covered."),
    ("O", "IP addresses", ("ipv4", "ipv6"), "Covered."),

    ("P", "Biometric identifiers", (),
     "Not addressed. A fingerprint or voice print is not text, so nothing "
     "here can see one. A producer handling biometric data must keep it out "
     "of the event stream itself."),

    ("Q", "Full-face photographs and comparable images", (),
     "Not addressed, for the same reason. AAEP events carry text."),

    ("R", "Any other unique identifying number, characteristic or code", (),
     "Not addressed, and not addressable. This category is deliberately "
     "open-ended in the regulation, and a pattern cannot tell an identifying "
     "code from an ordinary number. This is the category that makes "
     "automated de-identification impossible on its own."),
]


def safe_harbor_coverage() -> list[dict[str, object]]:
    """
    What this extension does about each Safe Harbor identifier category.

    Returns a list of dicts, one per category, each with `letter`,
    `description`, `patterns`, `note` and `addressed`. `addressed` is False
    for the six categories nothing here can reach.

    Call this, or read SAFE_HARBOR_CATEGORIES, before relying on this
    extension for anything. `redact_phi` reduces the chance of a leak; it does
    not de-identify, and six of eighteen categories are outside what pattern
    matching can do.
    """
    return [
        {
            "letter": letter,
            "description": description,
            "patterns": list(patterns),
            "note": note,
            "addressed": bool(patterns),
        }
        for letter, description, patterns, note in SAFE_HARBOR_CATEGORIES
    ]


def redact_phi(
    text: str,
    *,
    level: RedactionLevel = RedactionLevel.STRICT,
) -> str:
    """
    Apply PHI redaction patterns to a string.

    Returns the redacted text. The original string is not modified.

    Examples
        >>> redact_phi("Patient MRN12345678 prescribed 500 mg amoxicillin")
        'Patient [MRN] prescribed [DOSE] amoxicillin'

        >>> redact_phi(
        ...     "Call Dr. Smith at 555-123-4567",
        ...     level=RedactionLevel.RELAXED,
        ... )
        'Call Dr. Smith at [PHONE]'

        >>> redact_phi("No PHI here", level=RedactionLevel.NONE)
        'No PHI here'
    """
    if level == RedactionLevel.NONE:
        return text

    result = text
    for name, pattern, placeholder, applicable_levels in PHI_PATTERNS:
        if level not in applicable_levels:
            continue
        result = pattern.sub(placeholder, result)
    return result


def is_likely_phi(text: str) -> bool:
    """
    Heuristic check: does this string likely contain PHI?

    Returns True if any STRICT-level pattern matches. Use as a guard before
    emitting potentially-leaky summary fields.
    """
    for _, pattern, _, applicable_levels in PHI_PATTERNS:
        if RedactionLevel.STRICT not in applicable_levels:
            continue
        if pattern.search(text):
            return True
    return False
