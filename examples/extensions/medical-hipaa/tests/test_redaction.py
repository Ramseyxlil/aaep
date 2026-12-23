# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for PHI redaction.

The package had five tests, all of risk classification, and none of the
redaction. That is the wrong way round: a wrong risk classification asks the
user a question they did not need to be asked, and a leaked identifier is in
the event stream, in every subscriber's memory and in whatever aaep-capture
wrote to disk.

What these cover is both halves of the problem. That the patterns catch what
they claim to, and that nothing here lets somebody believe the extension
de-identifies anything, which it does not: six of the eighteen Safe Harbor
categories are outside what pattern matching can do, and the coverage table
is tested as carefully as the patterns are.
"""

import pytest

from aaep_ext_medical_hipaa.redaction import (
    PHI_PATTERNS,
    SAFE_HARBOR_CATEGORIES,
    RedactionLevel,
    is_likely_phi,
    redact_phi,
    safe_harbor_coverage,
)


class TestTheIdentifiersItCatches:

    @pytest.mark.parametrize("text,gone", [
        ("Patient MRN12345678 admitted", "12345678"),
        ("MRN-998877 on file", "998877"),
        ("SSN 123-45-6789", "123-45-6789"),
        ("Call 555-123-4567", "555-123-4567"),
        ("Reach them at jane.doe@example.com", "jane.doe@example.com"),
        ("ZIP 94105", "94105"),
        ("Lives at 123 Main Street", "123 Main Street"),
        ("Member ID A123456789", "A123456789"),
        ("Account 4532-1111-2222-3333", "4532-1111-2222-3333"),
        ("Serial number SN-88219934", "88219934"),
        ("See https://records.example.com/patient/7821", "records.example.com"),
        ("From 203.0.113.42", "203.0.113.42"),
        ("VIN 1HGCM82633A004352", "1HGCM82633A004352"),
        ("Born 01/15/1950", "01/15/1950"),
        ("The patient is 94 years old", "94"),
    ])
    def test_the_identifier_does_not_survive(self, text, gone):
        assert gone not in redact_phi(text)

    def test_an_age_under_90_is_not_redacted(self):
        # Safe Harbor aggregates ages over 89 because few people are that old
        # and an exact age identifies them. 72 is not in that category, and
        # redacting it loses clinically relevant information for nothing.
        assert "72" in redact_phi("The patient is 72 years old")

    def test_an_honorific_is_kept_and_the_name_is_not(self):
        # "Dr. [NAME] prescribed this" tells a listener who is involved.
        # "[NAME] prescribed this" does not, and "[HONORIFIC][NAME]", which
        # this used to produce, tells them nothing while sounding broken.
        out = redact_phi("Call Dr. Smith about the results")
        assert "Dr." in out
        assert "Smith" not in out
        assert "HONORIFIC" not in out

    def test_a_patient_name_is_redacted(self):
        assert "John Doe" not in redact_phi("patient John Doe arrived")

    def test_a_bracketed_area_code_leaves_no_bracket_behind(self):
        # The number itself was always redacted. The opening bracket was not,
        # because the pattern began with \b, which does not match between a
        # space and a bracket. The result was "([PHONE]", which a screen
        # reader reads out as "left paren phone".
        out = redact_phi("Call (555) 555-0142 for the results")
        assert out == "Call [PHONE] for the results"

    @pytest.mark.parametrize("text", [
        "Call 555-555-0142",
        "Call (555) 555-0142",
        "Call +1 555 555 0142",
        "Call +1 (555) 555-0142",
        "Call 555.555.0142",
    ])
    def test_every_written_form_of_a_number_is_redacted(self, text):
        assert "555" not in redact_phi(text)

    def test_a_long_digit_run_is_not_a_phone_number(self):
        # The lookbehind and lookahead replaced a word boundary, and a guard
        # that is too loose turns every long number into a phone number.
        assert redact_phi("Room 4125551234567") == "Room 4125551234567"

    def test_text_with_no_identifiers_is_unchanged(self):
        text = "The appointment is at the clinic tomorrow"
        assert redact_phi(text) == text


class TestTheLevels:

    def test_none_changes_nothing(self):
        text = "Patient MRN12345678, SSN 123-45-6789"
        assert redact_phi(text, level=RedactionLevel.NONE) == text

    def test_relaxed_catches_the_definite_identifiers(self):
        out = redact_phi("MRN12345678 and 555-123-4567",
                         level=RedactionLevel.RELAXED)
        assert "12345678" not in out
        assert "555-123-4567" not in out

    def test_relaxed_leaves_the_heuristic_ones(self):
        # A dose and a diagnosis code are clinically useful and are not
        # identifiers on their own. Relaxed keeps them so the announcement
        # stays useful; strict removes them because in combination they
        # narrow the field.
        assert "500 mg" in redact_phi("Give 500 mg", level=RedactionLevel.RELAXED)

    def test_strict_removes_the_heuristic_ones(self):
        assert "500 mg" not in redact_phi("Give 500 mg", level=RedactionLevel.STRICT)

    def test_strict_is_the_default(self):
        assert redact_phi("Give 500 mg") == redact_phi(
            "Give 500 mg", level=RedactionLevel.STRICT,
        )


class TestIsLikelyPhi:

    @pytest.mark.parametrize("text", [
        "MRN12345678",
        "123-45-6789",
        "jane@example.com",
        "https://records.example.com/7821",
        "203.0.113.42",
    ])
    def test_it_notices_an_identifier(self, text):
        assert is_likely_phi(text) is True

    @pytest.mark.parametrize("text", [
        "",
        "The appointment is tomorrow",
        "Checking your records",
    ])
    def test_it_does_not_cry_wolf(self, text):
        assert is_likely_phi(text) is False


class TestSafeHarborCoverage:
    """
    The table exists to be read before anybody relies on this extension. An
    extension that covers twelve of eighteen categories while saying nothing
    about the other six invites being treated as de-identification.
    """

    def test_all_eighteen_categories_are_listed(self):
        assert len(SAFE_HARBOR_CATEGORIES) == 18

    def test_the_letters_run_a_to_r(self):
        letters = [letter for letter, _, _, _ in SAFE_HARBOR_CATEGORIES]
        assert letters == list("ABCDEFGHIJKLMNOPQR")

    def test_every_category_has_a_note(self):
        for letter, description, _, note in SAFE_HARBOR_CATEGORIES:
            assert note, f"({letter}) {description} has no note"

    def test_every_named_pattern_exists(self):
        # A table naming a pattern that was renamed or removed is a table that
        # overstates coverage, which is the one thing it must not do.
        names = {name.lower() for name, _, _, _ in PHI_PATTERNS}
        for letter, description, patterns, _ in SAFE_HARBOR_CATEGORIES:
            for pattern in patterns:
                assert pattern.lower() in names, (
                    f"({letter}) {description} names the pattern "
                    f"{pattern!r}, which is not in PHI_PATTERNS"
                )

    def test_the_six_unaddressable_categories_are_marked_so(self):
        unaddressed = {
            entry["letter"] for entry in safe_harbor_coverage()
            if not entry["addressed"]
        }
        # P biometrics and Q photographs are not text. R is open-ended by
        # design and is the reason automated de-identification cannot be
        # complete.
        assert {"P", "Q", "R"} <= unaddressed

    def test_the_open_ended_category_says_why_it_cannot_be_done(self):
        entry = next(e for e in safe_harbor_coverage() if e["letter"] == "R")
        assert "impossible" in entry["note"]

    def test_names_are_marked_partial_and_point_somewhere(self):
        # The category a pattern can least do, and the one somebody is most
        # likely to assume is covered.
        entry = next(e for e in safe_harbor_coverage() if e["letter"] == "A")
        assert "Partial" in entry["note"]
        assert "presidio" in entry["note"] or "recogniser" in entry["note"]

    def test_the_report_and_the_table_agree(self):
        report = safe_harbor_coverage()
        assert len(report) == len(SAFE_HARBOR_CATEGORIES)
        for entry, (letter, description, patterns, note) in zip(
            report, SAFE_HARBOR_CATEGORIES,
        ):
            assert entry["letter"] == letter
            assert entry["description"] == description
            assert entry["patterns"] == list(patterns)
            assert entry["note"] == note


class TestItNeverRaises:
    """
    Redaction runs on text a tool returned, which is text nobody wrote. A
    redactor that raises on odd input is a redactor a producer will stop
    calling, and then nothing is redacted at all.
    """

    @pytest.mark.parametrize("text", [
        "",
        " ",
        "\x00\x01",
        "\U0001F600" * 50,
        "a" * 20_000,
        "(((((((",
        "MRN" * 500,
    ])
    def test_it_survives(self, text):
        assert isinstance(redact_phi(text), str)
        assert isinstance(is_likely_phi(text), bool)
