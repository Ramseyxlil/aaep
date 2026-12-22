# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for language detection hints.

Added in 1.1.0. What is being tested is as much what the module refuses to
claim as what it claims: a guess dressed as a declaration is worse than no
declaration, because a subscriber told `primary_language: "yo"` selects a
Yoruba voice, and if the text was Hausa the user hears Hausa read with Yoruba
phonology, which is harder to follow than a neutral voice.

Arabic and Hebrew samples are built from codepoints, for the reasons in
test_direction.py.
"""

import pytest

from aaep_ext_african_languages.detection import (
    detect_language_hint,
    most_likely_language,
    script_of,
)

ARABIC = "".join(chr(c) for c in (0x0645, 0x062B, 0x0627, 0x0644))
HEBREW = "".join(chr(c) for c in (0x05D3, 0x05D5, 0x05D2, 0x05DE, 0x05D0))
CYRILLIC = "".join(chr(c) for c in (0x043F, 0x0440, 0x0438, 0x0432))
GREEK = "".join(chr(c) for c in (0x03B1, 0x03BB, 0x03C6, 0x03B1))

YORUBA = "Bẹ̀rẹ̀ sí í ṣiṣẹ́"
IGBO = "Ịmalite ọrụ gị"
HAUSA = "Ana aiko da kuɗi"


class TestScriptDetection:

    def test_latin(self):
        assert script_of("Savings") == "LATIN"

    def test_arabic(self):
        assert script_of(ARABIC) == "ARABIC"

    def test_hebrew(self):
        assert script_of(HEBREW) == "HEBREW"

    def test_digits_alone_have_no_script(self):
        # Digits are shared between scripts and would drown the signal in a
        # string like "50,000 naira".
        assert script_of("50,000") is None

    def test_punctuation_alone_has_no_script(self):
        assert script_of("... --- !!!") is None

    def test_the_dominant_script_wins(self):
        assert script_of(f"{ARABIC}{ARABIC} a") == "ARABIC"

    def test_an_empty_string_has_no_script(self):
        assert script_of("") is None


class TestTheThreeLanguagesThisExtensionTranslates:

    def test_yoruba_is_recognised_with_high_confidence(self):
        hint = detect_language_hint(YORUBA)
        assert hint.language == "yo"
        assert hint.confidence == "high"
        assert hint.is_usable

    def test_igbo_is_recognised_with_high_confidence(self):
        hint = detect_language_hint(IGBO)
        assert hint.language == "ig"
        assert hint.confidence == "high"
        assert hint.is_usable

    def test_hausa_is_recognised_with_high_confidence(self):
        hint = detect_language_hint(HAUSA)
        assert hint.language == "ha"
        assert hint.confidence == "high"
        assert hint.is_usable

    def test_the_basis_says_what_the_evidence_was(self):
        # An implementer debugging a wrong guess needs to know what it was
        # based on, not just what it concluded.
        assert "Hausa" in detect_language_hint(HAUSA).basis

    def test_a_dotted_o_alone_narrows_to_two_languages(self):
        # Yoruba and Igbo share it. Saying so with a medium confidence is the
        # honest answer; picking one would be a guess presented as a fact.
        hint = detect_language_hint("ọfọ")
        assert hint.confidence == "medium"
        assert "ig" in hint.alternatives
        assert not hint.is_usable


class TestWhatItRefusesToClaim:

    def test_plain_latin_is_not_claimed_as_any_language(self):
        # Yoruba and Igbo written without their diacritics are not
        # distinguishable from each other or from English by this method, and
        # it says so.
        hint = detect_language_hint("Starting work on your request")
        assert hint.language is None
        assert hint.confidence == "low"
        assert not hint.is_usable

    def test_the_refusal_explains_itself(self):
        hint = detect_language_hint("Starting work")
        assert "diacritics" in hint.basis

    def test_an_empty_string_claims_nothing(self):
        hint = detect_language_hint("")
        assert hint.language is None
        assert hint.confidence == "none"

    def test_whitespace_claims_nothing(self):
        assert detect_language_hint("   \n\t ").language is None

    def test_digits_claim_nothing(self):
        hint = detect_language_hint("50,000")
        assert hint.language is None
        assert "no letters" in hint.basis

    def test_an_uncovered_script_claims_nothing(self):
        hint = detect_language_hint("".join(chr(c) for c in (0x0E01, 0x0E02)))
        # Thai is in the script table, so it gets a candidate rather than
        # nothing; the point is it does not claim a language this extension
        # translates.
        assert hint.language not in ("yo", "ha", "ig")


class TestScriptIsNotALanguage:

    def test_arabic_script_is_consistent_with_several_languages(self):
        hint = detect_language_hint(ARABIC)
        assert hint.language == "ar"
        assert hint.confidence == "medium"
        assert "fa" in hint.alternatives
        assert "ur" in hint.alternatives

    def test_a_medium_confidence_script_match_is_not_usable(self):
        # A subscriber selecting a Persian voice for Arabic text on the
        # strength of the script would be acting on a guess.
        assert not detect_language_hint(ARABIC).is_usable

    def test_hebrew_script_narrows_further_but_not_to_one(self):
        hint = detect_language_hint(HEBREW)
        assert hint.language == "he"
        assert "yi" in hint.alternatives

    @pytest.mark.parametrize("text,expected", [
        (CYRILLIC, "ru"),
        (GREEK, "el"),
    ])
    def test_other_scripts_get_their_most_common_language(self, text, expected):
        assert detect_language_hint(text).language == expected

    def test_greek_is_high_confidence_because_one_language_uses_it(self):
        # The confidence tracks how much the script narrows the field, not how
        # sure the module feels.
        assert detect_language_hint(GREEK).confidence == "high"


class TestMostLikelyLanguage:

    def test_it_returns_a_strong_guess(self):
        assert most_likely_language(YORUBA) == "yo"

    def test_it_returns_none_for_a_weak_guess(self):
        # Selecting the wrong voice is worse for a listener than selecting
        # none, so a caller that wants one answer gets None rather than a
        # medium-confidence guess.
        assert most_likely_language(ARABIC) is None

    def test_it_returns_none_for_no_guess(self):
        assert most_likely_language("Starting work") is None

    def test_it_returns_none_for_an_empty_string(self):
        assert most_likely_language("") is None


class TestItNeverRaises:
    """
    A detector that raises on odd input is a detector a producer cannot call
    on text it did not write, which is the only text worth calling it on.
    """

    @pytest.mark.parametrize("text", [
        "",
        " ",
        "\x00\x01\x02",
        "\U0001F600" * 10,
        "a" * 10_000,
        "".join(chr(c) for c in range(0x0600, 0x0700)),
        "\ud800",  # a lone surrogate, which has no name
    ])
    def test_it_survives(self, text):
        hint = detect_language_hint(text)
        assert hint.confidence in ("none", "low", "medium", "high")
