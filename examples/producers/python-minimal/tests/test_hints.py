# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the pace_wpm and cognitive_load hints the emitter adds.

Both fields were added to the envelope in 1.1.0 by ACP-0004. The emitter adds
them centrally rather than at each of the twelve event-emitting methods, so
these tests are about that one place: when a hint is added, when it is not,
and that the rules §3.4.5 and §3.4.6 set are kept.

The case that gives the fields their reason for existing is the multilingual
one. The extension has carried a recommendation of 130 words per minute for
Yoruba since 1.0.0, on the grounds that tone perception takes processing time
a syllable-timed language does not demand, and until 1.1.0 there was no field
in which to put it. These tests are the proof that the number now reaches the
wire.
"""

import pytest

from aaep_minimal_producer.emitter import (
    DEFAULT_COGNITIVE_LOAD,
    HUMAN_READABLE_FIELDS,
    PACE_WPM_MAX,
    PACE_WPM_MIN,
    AAEPEmitter,
)


def collect(**kwargs):
    """Build an emitter that records what it emits."""
    events: list[dict] = []
    emitter = AAEPEmitter(send_event=events.append, **kwargs)
    return emitter, events


class TestPaceFromAnExplicitValue:

    def test_an_explicit_pace_reaches_the_event(self):
        emitter, events = collect(pace_wpm=200)
        emitter.start_session(summary_normal="Starting.")
        assert events[0]["pace_wpm"] == 200

    def test_a_pace_above_the_schemas_range_is_clamped_not_emitted(self):
        # Emitting 9000 would make every event this producer sends invalid,
        # so the emitter clamps rather than shipping something the schema
        # rejects.
        emitter, events = collect(pace_wpm=9000)
        emitter.start_session(summary_normal="Starting.")
        assert events[0]["pace_wpm"] == PACE_WPM_MAX

    def test_a_pace_below_the_schemas_range_is_clamped(self):
        emitter, events = collect(pace_wpm=1)
        emitter.start_session(summary_normal="Starting.")
        assert events[0]["pace_wpm"] == PACE_WPM_MIN

    def test_no_pace_and_no_language_emits_no_pace(self):
        # §3.4.5: absence means the producer has no recommendation, which is
        # the truthful thing for a producer that has none.
        emitter, events = collect()
        emitter.start_session(summary_normal="Starting.")
        assert "pace_wpm" not in events[0]


class TestPaceFromTheMultilingualExtension:
    """
    The reason the field exists.

    These skip when the extension is not installed, because this producer does
    not depend on it: a producer serving English has no reason to install a
    Yoruba, Hausa and Igbo locale table.
    """

    @staticmethod
    def _extension_or_skip():
        pytest.importorskip(
            "aaep_ext_african_languages",
            reason="the multilingual extension is not installed",
        )

    @pytest.mark.parametrize("language,expected", [
        ("yo", 130),
        ("ha", 150),
        ("ig", 130),
        ("en", 160),
    ])
    def test_the_extensions_recommendation_reaches_the_wire(self, language, expected):
        self._extension_or_skip()
        emitter, events = collect(language=language)
        emitter.start_session(summary_normal="Starting.")
        assert events[0]["pace_wpm"] == expected

    def test_a_region_subtag_still_finds_the_language(self):
        self._extension_or_skip()
        emitter, events = collect(language="yo-NG")
        emitter.start_session(summary_normal="Starting.")
        assert events[0]["pace_wpm"] == 130

    def test_the_language_tag_is_case_insensitive(self):
        self._extension_or_skip()
        emitter, events = collect(language="YO-ng")
        emitter.start_session(summary_normal="Starting.")
        assert events[0]["pace_wpm"] == 130

    def test_a_language_the_extension_does_not_cover_gets_no_pace(self):
        # The extension falls back to the English range for anything it does
        # not know. Emitting that as a recommendation for Japanese would be a
        # claim nobody made.
        self._extension_or_skip()
        emitter, events = collect(language="ja-JP")
        emitter.start_session(summary_normal="Starting.")
        assert "pace_wpm" not in events[0]

    def test_an_explicit_pace_beats_the_language(self):
        self._extension_or_skip()
        emitter, events = collect(language="yo", pace_wpm=200)
        emitter.start_session(summary_normal="Starting.")
        assert events[0]["pace_wpm"] == 200

    def test_the_yoruba_rate_is_slower_than_the_english_one(self):
        # The whole argument for the field in one assertion. Yoruba carries
        # meaning in pitch contour, so an engine running at an English rate
        # runs the tones together.
        self._extension_or_skip()
        _, yoruba = collect(language="yo")
        _, english = collect(language="en")
        yoruba_emitter = AAEPEmitter(send_event=yoruba.append, language="yo")
        english_emitter = AAEPEmitter(send_event=english.append, language="en")
        yoruba_emitter.start_session(summary_normal="Bẹ̀rẹ̀.")
        english_emitter.start_session(summary_normal="Starting.")
        assert yoruba[0]["pace_wpm"] < english[0]["pace_wpm"]


class TestWherePaceIsNotAllowed:
    """
    §3.4.5: pace_wpm MUST NOT appear on an event with no human-readable
    strings. A rate at which to read nothing says nothing.
    """

    def test_every_event_this_producer_emits_carries_text(self):
        # Which is why the rule is not visible in ordinary use: this producer
        # puts a summary on everything. The test records that, so if an event
        # without one is ever added, the next test starts mattering.
        emitter, events = collect(pace_wpm=130)
        session = emitter.start_session(summary_normal="Starting.")
        emitter.state_changed(
            session_id=session, from_state="idle", to_state="thinking",
            summary_normal="Thinking.",
        )
        emitter.complete_session(session_id=session, summary_normal="Done.")
        for event in events:
            assert any(
                isinstance(event.get(f), str) and event[f].strip()
                for f in HUMAN_READABLE_FIELDS
            ), f"{event['type']} carries no human-readable field"

    def test_the_guard_holds_for_an_event_with_no_text(self):
        emitter, events = collect(pace_wpm=130)
        emitter._emit({"type": "aaep:agent.state.changed", "session_id": "s"})
        assert "pace_wpm" not in events[0]

    def test_whitespace_is_not_text(self):
        emitter, events = collect(pace_wpm=130)
        emitter._emit({
            "type": "aaep:agent.state.changed",
            "session_id": "s",
            "summary_normal": "   ",
        })
        assert "pace_wpm" not in events[0]


class TestCognitiveLoad:

    def test_routine_events_are_low(self):
        emitter, events = collect()
        session = emitter.start_session(summary_normal="Starting.")
        emitter.state_changed(
            session_id=session, from_state="idle", to_state="thinking",
            summary_normal="Thinking.",
        )
        assert [e["cognitive_load"] for e in events] == ["low", "low"]

    def test_a_tool_invocation_is_standard(self):
        emitter, events = collect()
        session = emitter.start_session(summary_normal="Starting.")
        emitter.tool_invoked(
            session_id=session, tool="read_file", tool_call_id="call_1",
            args_summary="path=notes.txt",
        )
        assert events[-1]["cognitive_load"] == "standard"

    def test_reduced_is_never_emitted_by_default(self):
        # §3.4.6: `reduced` means the producer deliberately simplified the
        # text. This producer does not simplify anything, so claiming it would
        # be a lie that a subscriber acts on.
        assert "reduced" not in DEFAULT_COGNITIVE_LOAD.values()

    def test_every_core_event_type_has_a_default(self):
        # A type with no entry gets no field, which is conforming but means
        # the producer says nothing about an event it could have assessed.
        assert len(DEFAULT_COGNITIVE_LOAD) == 12

    def test_it_can_be_turned_off(self):
        emitter, events = collect(emit_cognitive_load=False)
        emitter.start_session(summary_normal="Starting.")
        assert "cognitive_load" not in events[0]

    def test_turning_it_off_does_not_turn_pace_off(self):
        emitter, events = collect(emit_cognitive_load=False, pace_wpm=130)
        emitter.start_session(summary_normal="Starting.")
        assert "cognitive_load" not in events[0]
        assert events[0]["pace_wpm"] == 130

    def test_a_caller_who_sets_it_explicitly_is_not_overridden(self):
        # An integrator who passed a value for one event knows something the
        # default map does not.
        emitter, events = collect()
        emitter._emit({
            "type": "aaep:agent.session.started",
            "session_id": "s",
            "summary_normal": "A deliberately simplified description.",
            "cognitive_load": "reduced",
        })
        assert events[0]["cognitive_load"] == "reduced"

    def test_a_caller_who_sets_pace_explicitly_is_not_overridden(self):
        emitter, events = collect(pace_wpm=130)
        emitter._emit({
            "type": "aaep:agent.session.started",
            "session_id": "s",
            "summary_normal": "Something.",
            "pace_wpm": 95,
        })
        assert events[0]["pace_wpm"] == 95


class TestTheHintsDoNotBreakAnythingElse:

    def test_the_rest_of_the_envelope_is_untouched(self):
        emitter, events = collect(language="yo")
        emitter.start_session(summary_normal="Starting.", request_text="Do a thing")
        event = events[0]
        for field in ("@context", "type", "event_id", "session_id",
                      "timestamp", "producer"):
            assert field in event, f"{field} went missing"
        assert event["request_text"] == "Do a thing"

    def test_hints_are_added_before_the_transport_sees_the_event(self):
        # The transport is what writes to the wire, so a hint added after it
        # would reach nobody.
        seen: list[dict] = []

        def transport(event):
            seen.append(dict(event))

        emitter = AAEPEmitter(send_event=transport, pace_wpm=130)
        emitter.start_session(summary_normal="Starting.")
        assert seen[0]["pace_wpm"] == 130
