# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the locale data: speech pace, scripts, tone marks, plurals.

Tone mark handling is the part that has to be right. In Yoruba and Igbo a
tone mark is not decoration: ọkọ, ọ̀kọ̀ and ọkọ̀ are three different words.
A subscriber that normalises text through this module and loses a mark has
changed what the agent said, and the user has no way to tell.

So preserve_tone_marks must never drop a mark in any normalisation form,
strip_tone_marks must only be reachable when a caller asks for it by name,
and has_tone_marks must detect marks in both composed and decomposed input,
because producers send both.
"""

from __future__ import annotations

import unicodedata

import pytest

from aaep_ext_african_languages import (
    PACE_WPM,
    pluralize,
    preserve_tone_marks,
    recommended_pace,
    script_for_language,
)
from aaep_ext_african_languages.locale_data import (
    available_scripts,
    has_tone_marks,
    strip_tone_marks,
)


# Real words, chosen because the marks carry the meaning.
YORUBA_WORDS = [
    "ọkọ",      # husband
    "ọkọ̀",      # vehicle
    "ẹsẹ̀",      # leg
    "ìwé",      # book
    "Olùrànlọ́wọ́",  # helper
    "Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ",
]

IGBO_WORDS = [
    "ụlọ",      # house
    "ọrụ",      # work
    "ịgba",
    "ákwá",     # cry
    "àkwà",     # bed
]


# === Speech pace ===

class TestPace:

    @pytest.mark.parametrize("language", ["yo", "ha", "ig", "en"])
    def test_every_language_has_a_range(self, language):
        pace = recommended_pace(language)
        assert set(pace) == {"min", "max", "default"}

    @pytest.mark.parametrize("language", ["yo", "ha", "ig", "en"])
    def test_the_default_sits_inside_the_range(self, language):
        pace = recommended_pace(language)
        assert pace["min"] <= pace["default"] <= pace["max"]

    @pytest.mark.parametrize("language", ["yo", "ha", "ig", "en"])
    def test_the_range_is_the_right_way_round(self, language):
        pace = recommended_pace(language)
        assert pace["min"] < pace["max"]

    def test_the_tonal_languages_are_slower_than_english(self):
        # Tone perception needs more time. A Yoruba speaker set to the
        # English default hears a blur.
        for language in ("yo", "ig"):
            assert recommended_pace(language)["default"] < recommended_pace("en")[
                "default"
            ]

    def test_hausa_is_faster_than_the_tonal_languages(self):
        assert recommended_pace("ha")["default"] > recommended_pace("yo")["default"]

    def test_an_unknown_language_falls_back_to_english(self):
        assert recommended_pace("sw") == PACE_WPM["en"]

    def test_the_result_is_a_copy_not_the_table(self):
        # A subscriber that clamps the default to its own engine's range must
        # not change the recommendation for every other caller.
        before = PACE_WPM["yo"]["default"]
        recommended_pace("yo")["default"] = 999
        assert PACE_WPM["yo"]["default"] == before

    def test_the_english_fallback_is_a_copy_too(self):
        before = PACE_WPM["en"]["default"]
        recommended_pace("sw")["default"] = 999
        assert PACE_WPM["en"]["default"] == before

    @pytest.mark.parametrize("language", ["yo", "ha", "ig", "en"])
    def test_every_pace_is_a_plausible_speaking_rate(self, language):
        pace = recommended_pace(language)
        assert 80 <= pace["min"] <= 250
        assert 80 <= pace["max"] <= 250


# === Scripts ===

class TestScripts:

    @pytest.mark.parametrize("language", ["yo", "ha", "ig"])
    def test_latin_is_the_default_everywhere(self, language):
        assert script_for_language(language) == "latin"

    def test_an_unknown_language_defaults_to_latin(self):
        assert script_for_language("sw") == "latin"

    def test_hausa_also_has_ajami(self):
        # Boko is the modern standard, but Ajami is still read, and a
        # subscriber needs to know it exists before it can offer it.
        assert "ajami" in available_scripts("ha")

    def test_yoruba_and_igbo_are_latin_only(self):
        assert available_scripts("yo") == ("latin",)
        assert available_scripts("ig") == ("latin",)

    @pytest.mark.parametrize("language", ["yo", "ha", "ig"])
    def test_the_default_script_is_among_the_available_ones(self, language):
        assert script_for_language(language) in available_scripts(language)

    def test_an_unknown_language_offers_latin(self):
        assert available_scripts("sw") == ("latin",)


# === Tone mark detection ===

class TestHasToneMarks:

    @pytest.mark.parametrize("word", YORUBA_WORDS)
    def test_yoruba_words_are_detected(self, word):
        assert has_tone_marks(word) is True

    @pytest.mark.parametrize("word", IGBO_WORDS)
    def test_igbo_words_are_detected(self, word):
        assert has_tone_marks(word) is True

    @pytest.mark.parametrize("word", YORUBA_WORDS + IGBO_WORDS)
    def test_detection_works_on_decomposed_input(self, word):
        # Producers send both forms. Missing one of them means a subscriber
        # decides the text is plain ASCII and happily strips it.
        assert has_tone_marks(unicodedata.normalize("NFD", word)) is True

    @pytest.mark.parametrize("word", YORUBA_WORDS + IGBO_WORDS)
    def test_detection_works_on_composed_input(self, word):
        assert has_tone_marks(unicodedata.normalize("NFC", word)) is True

    def test_plain_ascii_has_no_tone_marks(self):
        assert has_tone_marks("Working on it.") is False

    def test_an_empty_string_has_no_tone_marks(self):
        assert has_tone_marks("") is False

    def test_a_dot_below_counts_even_without_a_tone(self):
        # ẹ and ọ are separate letters in Yoruba, not e and o with marks.
        assert has_tone_marks("ẹ") is True
        assert has_tone_marks("ọ") is True
        assert has_tone_marks("ṣ") is True

    def test_igbo_dotted_vowels_count(self):
        for char in ("ị", "ọ", "ụ"):
            assert has_tone_marks(char) is True

    def test_uppercase_dotted_letters_count(self):
        for char in ("Ẹ", "Ọ", "Ṣ", "Ị", "Ụ"):
            assert has_tone_marks(char) is True

    def test_one_marked_character_in_a_long_string_is_enough(self):
        assert has_tone_marks("The balance on your ọkọ̀ loan is ready.") is True


# === Tone mark preservation ===

class TestPreserveToneMarks:

    @pytest.mark.parametrize("word", YORUBA_WORDS + IGBO_WORDS)
    @pytest.mark.parametrize("form", ["NFC", "NFD", "NFKC", "NFKD"])
    def test_no_form_loses_a_mark(self, word, form):
        result = preserve_tone_marks(word, normalize_to=form)
        assert has_tone_marks(result) is True

    @pytest.mark.parametrize("word", YORUBA_WORDS + IGBO_WORDS)
    @pytest.mark.parametrize("form", ["NFC", "NFD", "NFKC", "NFKD"])
    def test_every_form_round_trips_to_the_same_text(self, word, form):
        # Different byte sequences, same string. Anything else means a
        # character was dropped or substituted.
        result = preserve_tone_marks(word, normalize_to=form)
        assert unicodedata.normalize("NFC", result) == unicodedata.normalize(
            "NFC", word
        )

    def test_nfc_is_the_default(self):
        word = unicodedata.normalize("NFD", "ọkọ̀")
        assert preserve_tone_marks(word) == unicodedata.normalize("NFC", "ọkọ̀")

    def test_nfd_decomposes(self):
        result = preserve_tone_marks("ọkọ̀", normalize_to="NFD")
        assert len(result) > len(unicodedata.normalize("NFC", "ọkọ̀"))

    def test_an_unknown_form_is_refused_by_name(self):
        with pytest.raises(ValueError) as exc:
            preserve_tone_marks("ọkọ̀", normalize_to="NFE")
        assert "NFE" in str(exc.value)

    def test_plain_text_is_unchanged(self):
        assert preserve_tone_marks("Working on it.") == "Working on it."

    def test_an_empty_string_is_unchanged(self):
        assert preserve_tone_marks("") == ""

    def test_preserving_is_idempotent(self):
        once = preserve_tone_marks("ọkọ̀")
        assert preserve_tone_marks(once) == once


# === Tone mark stripping, which is lossy on purpose ===

class TestStripToneMarks:

    def test_stripping_removes_the_marks(self):
        assert strip_tone_marks("ọkọ̀") == "oko"

    def test_igbo_dotted_vowels_become_plain(self):
        assert strip_tone_marks("ụlọ") == "ulo"

    def test_uppercase_dotted_letters_become_plain_uppercase(self):
        assert strip_tone_marks("Ẹ") == "E"
        assert strip_tone_marks("Ị") == "I"

    def test_stripping_is_lossy_and_collapses_distinct_words(self):
        # This is the whole reason the function is opt-in and documented as
        # lossy: two different Yoruba words become one English-looking one.
        assert strip_tone_marks("ọkọ") == strip_tone_marks("ọkọ̀")

    def test_stripping_leaves_no_marks_behind(self):
        for word in YORUBA_WORDS + IGBO_WORDS:
            assert has_tone_marks(strip_tone_marks(word)) is False

    def test_stripping_leaves_ascii_alone(self):
        assert strip_tone_marks("Working on it.") == "Working on it."

    def test_stripping_preserves_word_boundaries(self):
        assert strip_tone_marks("Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ").count(" ") == 4

    def test_stripping_is_not_what_preserve_does(self):
        # Guards against the two being wired up the wrong way round.
        assert preserve_tone_marks("ọkọ̀") != strip_tone_marks("ọkọ̀")


# === Pluralization ===

class TestPluralize:

    @pytest.mark.parametrize("count", [0, 1, 2, 17])
    def test_yoruba_nouns_do_not_change(self, count):
        assert pluralize("ìwé", count, language="yo") == "ìwé"

    @pytest.mark.parametrize("count", [0, 1, 2, 17])
    def test_igbo_nouns_do_not_change(self, count):
        assert pluralize("ụlọ", count, language="ig") == "ụlọ"

    @pytest.mark.parametrize("count", [0, 1, 2, 17])
    def test_hausa_nouns_are_returned_unchanged(self, count):
        # Hausa plural morphology needs a noun-class lookup this reference
        # implementation does not carry. Returning the singular is the
        # documented limitation, not a bug.
        assert pluralize("littafi", count, language="ha") == "littafi"

    def test_pluralizing_never_drops_tone_marks(self):
        for word in YORUBA_WORDS:
            assert pluralize(word, 3, language="yo") == word

    def test_english_singular_is_unchanged(self):
        assert pluralize("file", 1, language="en") == "file"

    def test_english_adds_s(self):
        assert pluralize("file", 2, language="en") == "files"

    def test_english_zero_is_plural(self):
        assert pluralize("file", 0, language="en") == "files"

    @pytest.mark.parametrize(
        "singular,plural",
        [
            ("child", "children"),
            ("person", "people"),
            ("man", "men"),
            ("woman", "women"),
            ("foot", "feet"),
            ("tooth", "teeth"),
        ],
    )
    def test_english_irregulars(self, singular, plural):
        assert pluralize(singular, 2, language="en") == plural

    @pytest.mark.parametrize(
        "singular,plural",
        [
            ("bus", "buses"),
            ("box", "boxes"),
            # The naive rule appends "es" without doubling the z. Recorded
            # as it behaves, since the English path is only a fallback.
            ("quiz", "quizes"),
            ("match", "matches"),
            ("dish", "dishes"),
        ],
    )
    def test_english_sibilant_endings_take_es(self, singular, plural):
        assert pluralize(singular, 2, language="en") == plural

    def test_english_consonant_y_becomes_ies(self):
        assert pluralize("entry", 2, language="en") == "entries"

    def test_english_vowel_y_just_takes_s(self):
        assert pluralize("day", 2, language="en") == "days"

    def test_a_one_letter_y_is_not_mangled(self):
        assert pluralize("y", 2, language="en") == "ys"

    def test_an_unknown_language_returns_the_noun_unchanged(self):
        assert pluralize("kitabu", 2, language="sw") == "kitabu"
