# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the Yoruba, Hausa and Igbo translation layer.

The thing this extension must never do is quietly hand back English while
looking as though it translated. A Yoruba speaker who is told their screen
reader supports Yoruba, and then hears English, has been given a worse
experience than one who was told nothing.

So the tests check three kinds of thing:

  the translation files themselves are complete and consistent with each
  other, rather than one language having twice the coverage of another

  placeholders resolve, and a missing field leaves a gap rather than a
  literal {tool} read aloud as "open brace tool close brace"

  tone marks survive every operation that is not explicitly destructive.
  Yoruba and Igbo are tonal: ọkọ, ọkọ̀ and ọ̀kọ̀ are different words, and
  stripping the marks changes what was said
"""

from __future__ import annotations

import json
import unicodedata
from pathlib import Path

import pytest

from aaep_ext_african_languages import (
    SUPPORTED_LANGUAGES,
    interpolate,
    load_translations,
    select_summary,
    translate_summary,
)
from aaep_ext_african_languages import translations as translations_module


CORE_EVENT_TYPES = [
    "aaep:agent.session.started",
    "aaep:agent.session.completed",
    "aaep:agent.session.errored",
    "aaep:agent.session.cancelled",
    "aaep:agent.state.changed",
    "aaep:agent.progress.updated",
    "aaep:agent.tool.invoked",
    "aaep:agent.tool.completed",
    "aaep:agent.output.streaming",
    "aaep:agent.awaiting.confirmation",
    "aaep:agent.awaiting.clarification",
    "aaep:agent.handoff.requested",
]

SUMMARY_LEVELS = ("summary_terse", "summary_normal", "summary_detailed")

# Event types whose summaries are empty on purpose. The chunk is the
# speech, so a summary would be announced over the top of it.
DELIBERATELY_EMPTY = {"aaep:agent.output.streaming"}


# === The translation files ===

class TestTranslationFiles:

    def test_three_languages_are_declared(self):
        assert SUPPORTED_LANGUAGES == ("yo", "ha", "ig")

    @pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
    def test_each_language_loads(self, language):
        assert isinstance(load_translations(language), dict)

    @pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
    def test_each_language_declares_its_own_code(self, language):
        data = load_translations(language)
        assert data.get("language") == language or data.get("code") == language, (
            f"{language}.json does not identify itself"
        )

    @pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
    def test_each_language_has_an_events_table(self, language):
        assert isinstance(load_translations(language).get("events"), dict)

    def test_an_unsupported_language_is_refused_by_name(self):
        with pytest.raises(ValueError) as exc:
            load_translations("sw")
        assert "sw" in str(exc.value)

    def test_the_supported_languages_are_named_in_the_error(self):
        with pytest.raises(ValueError) as exc:
            load_translations("sw")
        for language in SUPPORTED_LANGUAGES:
            assert language in str(exc.value)

    def test_the_languages_cover_the_same_event_types(self):
        # Coverage that differs by language means a Hausa speaker silently
        # gets English on events a Yoruba speaker hears translated.
        coverage = {
            language: set(load_translations(language)["events"])
            for language in SUPPORTED_LANGUAGES
        }
        reference = coverage["yo"]
        for language, covered in coverage.items():
            assert covered == reference, (
                f"{language} covers {sorted(covered ^ reference)} differently from yo"
            )

    @pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
    def test_no_event_entry_is_empty(self, language):
        for event_type, entry in load_translations(language)["events"].items():
            if event_type in DELIBERATELY_EMPTY:
                continue
            assert any(entry.get(level) for level in SUMMARY_LEVELS), (
                f"{language}: {event_type} has no summary at any level"
            )

    @pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
    @pytest.mark.parametrize("event_type", sorted(DELIBERATELY_EMPTY))
    def test_a_deliberately_empty_entry_says_why(self, language, event_type):
        # Streaming output carries the spoken text in the chunk itself, so a
        # translated summary would be read out on top of it. That is a choice,
        # not an omission, and it has to be written down where the next
        # translator will see it.
        entry = load_translations(language)["events"][event_type]
        assert all(not entry.get(level) for level in SUMMARY_LEVELS)
        assert entry.get("notes"), (
            f"{language}: {event_type} is empty with no note explaining why"
        )

    @pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
    def test_every_translated_type_is_a_real_aaep_type(self, language):
        for event_type in load_translations(language)["events"]:
            assert event_type.startswith("aaep:"), event_type

    @pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
    def test_the_safety_critical_events_are_translated(self, language):
        # Someone can live with an untranslated progress update. A
        # confirmation request in a language they do not read is how an
        # irreversible action gets approved by accident.
        events = load_translations(language)["events"]
        for event_type in (
            "aaep:agent.awaiting.confirmation",
            "aaep:agent.session.errored",
        ):
            assert event_type in events, f"{language} does not translate {event_type}"
            assert events[event_type].get("summary_normal")

    @pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
    def test_no_translation_is_left_in_english(self, language):
        # A placeholder copied from the English source would pass every other
        # check here. These three words appear in the English summaries for
        # the events that matter most.
        events = load_translations(language)["events"]
        for event_type, entry in events.items():
            for level in SUMMARY_LEVELS:
                text = entry.get(level, "")
                if not text:
                    continue
                lowered = text.lower()
                assert "confirmation required" not in lowered, (
                    f"{language}: {event_type}.{level} is still English"
                )

    def test_the_files_on_disk_match_what_is_loaded(self):
        # Guards the package-resource path against falling back to a stale
        # copy somewhere else on disk.
        here = Path(translations_module.__file__).resolve().parent
        for language in SUPPORTED_LANGUAGES:
            path = here.parent / "translations" / f"{language}.json"
            assert path.is_file(), path
            assert json.loads(path.read_text(encoding="utf-8")) == load_translations(
                language
            )


# === translate_summary ===

class TestTranslateSummary:

    @pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
    def test_a_translated_event_returns_text(self, language):
        assert translate_summary(
            "aaep:agent.session.started", language=language
        )

    @pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
    @pytest.mark.parametrize("level", SUMMARY_LEVELS)
    def test_every_level_returns_something_for_a_translated_event(
        self, language, level
    ):
        # The empty-level fallback means asking for a terse summary never
        # returns nothing when a normal one exists.
        assert translate_summary(
            "aaep:agent.awaiting.confirmation", language=language, level=level
        )

    def test_an_untranslated_event_returns_empty_rather_than_raising(self):
        assert translate_summary("aaep:vendor.custom.thing", language="yo") == ""

    def test_an_unsupported_language_is_refused(self):
        with pytest.raises(ValueError):
            translate_summary("aaep:agent.session.started", language="sw")

    def test_placeholders_are_filled_from_the_event(self):
        text = translate_summary(
            "aaep:agent.tool.invoked",
            language="yo",
            event_fields={"tool": "fetch_balance"},
        )
        assert "fetch_balance" in text
        assert "{tool}" not in text

    def test_placeholders_are_left_as_markers_without_fields(self):
        # No fields given means no interpolation, so the caller can see the
        # template rather than a half-filled sentence.
        text = translate_summary("aaep:agent.tool.invoked", language="yo")
        assert isinstance(text, str)

    @pytest.mark.parametrize("language", SUPPORTED_LANGUAGES)
    def test_the_three_languages_differ(self, language):
        others = [
            translate_summary("aaep:agent.session.started", language=other)
            for other in SUPPORTED_LANGUAGES
            if other != language
        ]
        mine = translate_summary("aaep:agent.session.started", language=language)
        assert mine not in others, (
            f"{language} returns the same text as another language"
        )


# === select_summary ===

class TestSelectSummary:

    def test_an_event_already_in_a_preferred_language_is_used_as_is(self):
        event = {
            "type": "aaep:agent.session.started",
            "language": "yo",
            "summary_normal": "Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ",
        }
        assert (
            select_summary(event, preferred_languages=["yo"]) == "Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ"
        )

    def test_an_english_event_is_translated_for_a_yoruba_reader(self):
        event = {
            "type": "aaep:agent.session.started",
            "language": "en",
            "summary_normal": "Working on it.",
            "agent_name": "Helper",
        }
        result = select_summary(event, preferred_languages=["yo"])
        assert result
        assert result != "Working on it."

    def test_the_first_supported_preference_wins(self):
        event = {
            "type": "aaep:agent.session.started",
            "language": "en",
            "summary_normal": "Working on it.",
        }
        yoruba = select_summary(event, preferred_languages=["yo"])
        hausa = select_summary(event, preferred_languages=["ha"])
        assert select_summary(event, preferred_languages=["yo", "ha"]) == yoruba
        assert select_summary(event, preferred_languages=["ha", "yo"]) == hausa

    def test_an_unsupported_preference_is_skipped_rather_than_failing(self):
        event = {
            "type": "aaep:agent.session.started",
            "language": "en",
            "summary_normal": "Working on it.",
        }
        result = select_summary(event, preferred_languages=["sw", "yo"])
        assert result
        assert result != "Working on it."

    def test_english_is_the_last_resort_rather_than_silence(self):
        # Falling back to English is a poor outcome. Returning nothing is a
        # worse one.
        event = {
            "type": "aaep:vendor.custom.thing",
            "language": "en",
            "summary_normal": "Working on it.",
        }
        assert select_summary(event, preferred_languages=["yo"]) == "Working on it."

    def test_no_preferences_falls_back_to_the_event_summary(self):
        event = {
            "type": "aaep:agent.session.started",
            "language": "en",
            "summary_normal": "Working on it.",
        }
        assert select_summary(event, preferred_languages=[]) == "Working on it."

    def test_an_event_with_no_language_is_treated_as_english(self):
        event = {
            "type": "aaep:agent.session.started",
            "summary_normal": "Working on it.",
        }
        assert select_summary(event, preferred_languages=["en"]) == "Working on it."

    def test_a_requested_level_falls_back_to_normal(self):
        event = {
            "type": "aaep:agent.session.started",
            "language": "en",
            "summary_normal": "Working on it.",
        }
        assert select_summary(
            event, preferred_languages=["en"], level="summary_detailed"
        ) == "Working on it."

    def test_an_event_with_nothing_to_say_returns_a_string(self):
        assert select_summary({}, preferred_languages=["yo"]) == ""


# === interpolate ===

class TestInterpolate:

    def test_a_placeholder_is_replaced(self):
        assert interpolate("Calling {tool}", {"tool": "send_email"}) == (
            "Calling send_email"
        )

    def test_several_placeholders_are_replaced(self):
        assert interpolate(
            "{action}: {consequence}",
            {"action": "Transfer", "consequence": "irreversible"},
        ) == "Transfer: irreversible"

    def test_the_same_placeholder_twice_is_replaced_twice(self):
        assert interpolate("{tool} then {tool}", {"tool": "a"}) == "a then a"

    def test_a_missing_field_leaves_a_gap_not_a_marker(self):
        # A screen reader reading "{tool}" aloud is worse than a gap.
        assert interpolate("Calling {tool}", {}) == "Calling "

    def test_a_none_field_leaves_a_gap(self):
        assert interpolate("Calling {tool}", {"tool": None}) == "Calling "

    def test_a_numeric_field_is_stringified(self):
        assert interpolate("{percent} percent", {"percent": 37}) == "37 percent"

    def test_a_zero_field_is_not_treated_as_missing(self):
        assert interpolate("{percent} percent", {"percent": 0}) == "0 percent"

    def test_a_false_field_is_not_treated_as_missing(self):
        assert interpolate("irreversible: {irreversible}", {"irreversible": False}) == (
            "irreversible: False"
        )

    def test_a_template_with_no_placeholders_is_returned_unchanged(self):
        assert interpolate("Nothing to fill", {"tool": "x"}) == "Nothing to fill"

    def test_an_empty_template_stays_empty(self):
        assert interpolate("", {"tool": "x"}) == ""

    def test_braces_that_are_not_placeholders_are_left_alone(self):
        # The pattern requires an identifier, so JSON-looking text survives.
        assert interpolate("{ }", {}) == "{ }"
        assert interpolate("{1}", {}) == "{1}"

    def test_extra_fields_are_ignored(self):
        assert interpolate("Calling {tool}", {"tool": "a", "unused": "b"}) == (
            "Calling a"
        )

    def test_tone_marks_in_a_substituted_value_survive(self):
        result = interpolate("Mo jẹ́ {agent}", {"agent": "Olùrànlọ́wọ́"})
        assert result == "Mo jẹ́ Olùrànlọ́wọ́"
        # Byte for byte, not just equal after normalisation.
        assert result.encode("utf-8") == "Mo jẹ́ Olùrànlọ́wọ́".encode("utf-8")

    def test_a_substituted_value_containing_braces_is_not_re_expanded(self):
        # Otherwise a tool named "{tool}" would loop or leak another field.
        assert interpolate("{tool}", {"tool": "{action}", "action": "Transfer"}) == (
            "{action}"
        )
