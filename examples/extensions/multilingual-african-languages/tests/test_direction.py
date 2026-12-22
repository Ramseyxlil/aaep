# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for text direction and bidirectional isolation.

Added in 1.1.0. Yoruba, Hausa and Igbo are all written left to right, so the
`text_direction` field has existed since 1.0.0 and has never been exercised;
Arabic and Hebrew are the reason to.

Every sample of Arabic or Hebrew here is built from codepoints rather than
written out. Two reasons. A literal bidirectional control in a source file
reorders the source, which is the trojan-source hazard and which a reviewer
cannot see. And no Arabic or Hebrew translation of AAEP's text ships in this
extension: translating the protocol is work for a native speaker, so these are
script samples for exercising the direction machinery, not translations
pretending to be one.
"""

import pytest

from aaep_ext_african_languages.direction import (
    BIDI_CONTROLS,
    FSI,
    LRI,
    PDI,
    RLI,
    direction_of_text,
    has_bidi_controls,
    is_mixed_direction,
    isolate,
    localization_hints_for,
    strip_bidi_controls,
    text_direction_for_language,
)

# Script samples, from codepoints. Arabic and Hebrew letters, not words.
ARABIC = "".join(chr(c) for c in (0x0645, 0x062B, 0x0627, 0x0644))
HEBREW = "".join(chr(c) for c in (0x05D3, 0x05D5, 0x05D2, 0x05DE, 0x05D0))
YORUBA = "Bẹ̀rẹ̀ sí í ṣiṣẹ́"


class TestDirectionForALanguage:

    @pytest.mark.parametrize("tag", ["ar", "he", "fa", "ur", "ps", "ckb", "yi"])
    def test_right_to_left_languages(self, tag):
        assert text_direction_for_language(tag) == "rtl"

    @pytest.mark.parametrize("tag", ["yo", "ha", "ig", "en", "fr", "pt"])
    def test_left_to_right_languages(self, tag):
        assert text_direction_for_language(tag) == "ltr"

    def test_a_region_subtag_does_not_change_the_direction(self):
        assert text_direction_for_language("ar-SA") == "rtl"
        assert text_direction_for_language("yo-NG") == "ltr"

    def test_a_script_subtag_decides(self):
        # The language subtag alone cannot tell you: Azerbaijani is written in
        # both, and the script is the thing that says which.
        assert text_direction_for_language("az-Arab") == "rtl"
        assert text_direction_for_language("az-Latn") == "ltr"

    def test_a_script_subtag_overrides_the_language_default(self):
        # A language this module lists as left to right, written in Arabic
        # script, is right to left. The script is more specific.
        assert text_direction_for_language("ha-Arab") == "rtl"

    def test_an_underscore_separator_is_accepted(self):
        assert text_direction_for_language("ar_SA") == "rtl"

    def test_case_does_not_matter(self):
        assert text_direction_for_language("AR") == "rtl"
        assert text_direction_for_language("az-ARAB") == "rtl"

    def test_an_unknown_language_is_auto_not_ltr(self):
        # Guessing left to right for a language nobody listed is how a
        # right-to-left language gets rendered backwards. "auto" hands the
        # decision to the Unicode algorithm, which is right far more often.
        assert text_direction_for_language("xyz") == "auto"

    def test_an_empty_tag_is_auto(self):
        assert text_direction_for_language("") == "auto"


class TestDirectionOfText:

    def test_arabic_resolves_right_to_left(self):
        assert direction_of_text(ARABIC) == "rtl"

    def test_hebrew_resolves_right_to_left(self):
        assert direction_of_text(HEBREW) == "rtl"

    def test_latin_resolves_left_to_right(self):
        assert direction_of_text("Savings") == "ltr"

    def test_yoruba_resolves_left_to_right(self):
        assert direction_of_text(YORUBA) == "ltr"

    def test_digits_alone_have_no_direction(self):
        # This is the case isolate() exists for: a number takes the direction
        # of whatever it is placed in, which is why interpolating one into an
        # Arabic sentence can move it.
        assert direction_of_text("50,000") == "auto"

    def test_punctuation_alone_has_no_direction(self):
        assert direction_of_text("... ---") == "auto"

    def test_the_first_strong_character_decides(self):
        # UAX #9 P2: digits before the first letter do not vote.
        assert direction_of_text("50,000 " + ARABIC) == "rtl"
        assert direction_of_text("50,000 Savings") == "ltr"

    def test_an_empty_string_has_no_direction(self):
        assert direction_of_text("") == "auto"


class TestIsolate:

    def test_an_isolated_value_carries_controls(self):
        assert has_bidi_controls(isolate("50,000"))

    def test_stripping_gives_the_value_back(self):
        assert strip_bidi_controls(isolate("50,000")) == "50,000"

    def test_auto_uses_the_first_strong_isolate(self):
        wrapped = isolate("50,000")
        assert wrapped.startswith(FSI)
        assert wrapped.endswith(PDI)

    def test_ltr_uses_the_left_to_right_isolate(self):
        wrapped = isolate("50,000", direction="ltr")
        assert wrapped.startswith(LRI)

    def test_rtl_uses_the_right_to_left_isolate(self):
        wrapped = isolate(ARABIC, direction="rtl")
        assert wrapped.startswith(RLI)

    def test_an_empty_string_comes_back_empty(self):
        # Wrapping nothing produces a string that is not empty and not
        # visible, which breaks every length check downstream.
        assert isolate("") == ""

    def test_an_isolated_value_inside_a_sentence_keeps_the_sentence_intact(self):
        # The real case. Without isolation the Unicode algorithm resolves
        # direction across the whole run.
        sentence = f"Transferring {isolate('50,000', direction='ltr')} to {isolate(ARABIC)}."
        assert strip_bidi_controls(sentence) == f"Transferring 50,000 to {ARABIC}."
        assert sentence.count(PDI) == 2

    def test_isolating_twice_nests_rather_than_flattening(self):
        once = isolate("x")
        twice = isolate(once)
        assert twice.count(PDI) == 2
        assert strip_bidi_controls(twice) == "x"


class TestMixedDirection:

    def test_arabic_and_latin_together_is_mixed(self):
        assert is_mixed_direction(f"{ARABIC} Savings") is True

    def test_latin_alone_is_not_mixed(self):
        assert is_mixed_direction("Savings only") is False

    def test_arabic_alone_is_not_mixed(self):
        assert is_mixed_direction(ARABIC) is False

    def test_digits_with_one_script_are_not_mixed(self):
        assert is_mixed_direction(f"{ARABIC} 50,000") is False

    def test_isolation_controls_do_not_make_it_mixed(self):
        # The controls are stripped before measuring. Otherwise a correctly
        # isolated string would report as mixed, which is the opposite of
        # useful.
        assert is_mixed_direction(isolate(ARABIC)) is False

    def test_an_empty_string_is_not_mixed(self):
        assert is_mixed_direction("") is False


class TestLocalizationHints:

    def test_the_direction_comes_from_the_language(self):
        # A producer that has to remember to say "rtl" is a producer that will
        # forget.
        assert localization_hints_for("ar")["text_direction"] == "rtl"
        assert localization_hints_for("yo-NG")["text_direction"] == "ltr"

    def test_the_language_is_carried_through(self):
        assert localization_hints_for("yo-NG")["primary_language"] == "yo-NG"

    def test_available_languages_are_included_when_given(self):
        hints = localization_hints_for("yo", available_languages=["yo", "en"])
        assert hints["available_languages"] == ["yo", "en"]

    def test_available_languages_are_omitted_when_not_given(self):
        assert "available_languages" not in localization_hints_for("yo")

    def test_the_fallback_chain_is_included_when_given(self):
        hints = localization_hints_for("yo", fallback_chain=["yo", "en"])
        assert hints["fallback_chain"] == ["yo", "en"]

    def test_the_lists_are_copied_not_shared(self):
        # A caller that mutates its own list afterwards must not change the
        # event it already emitted.
        languages = ["yo", "en"]
        hints = localization_hints_for("yo", available_languages=languages)
        languages.append("ha")
        assert hints["available_languages"] == ["yo", "en"]


class TestTheControlsThemselves:

    def test_no_bidi_control_is_written_out_in_this_source(self):
        # The hazard this module is partly about. A literal control in a
        # source file reorders the source, and a reviewer cannot see it.
        import pathlib
        from aaep_ext_african_languages import direction
        source = pathlib.Path(direction.__file__).read_text(encoding="utf-8")
        for control in BIDI_CONTROLS:
            assert control not in source, (
                f"U+{ord(control):04X} is written out as a literal in "
                "direction.py, which reorders the source file itself"
            )

    def test_the_isolate_controls_are_the_ones_uax9_defines(self):
        assert (ord(LRI), ord(RLI), ord(FSI), ord(PDI)) == (
            0x2066, 0x2067, 0x2068, 0x2069,
        )
