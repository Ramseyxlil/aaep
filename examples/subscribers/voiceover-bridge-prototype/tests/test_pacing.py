# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for turning pace_wpm and cognitive_load into speech settings.

Both fields were added in 1.1.0 by ACP-0004, and both are hints with rules
attached. The rules that matter most are the ones where getting it wrong takes
something away from the user rather than failing to add something, and those
have the most tests here: a rate the user set is never overridden, a rate
outside the engine's range is clamped and never a reason to refuse the event,
and `reduced` is not treated as importance.

The copies of this module in the other subscribers carry the same tests, so
a change to one that is not made to the others shows up as a failure.
"""

import pytest

from aaep_voiceover_bridge.pacing import (
    PACE_WPM_MAX,
    PACE_WPM_MIN,
    clamp_rate,
    speech_adjustments,
)


def event(**fields):
    """One event carrying whatever hints a test needs."""
    base = {
        "type": "aaep:agent.session.started",
        "summary_normal": "Something happened.",
    }
    base.update(fields)
    return base


class TestNoHints:

    def test_an_event_with_no_hints_changes_nothing(self):
        result = speech_adjustments(event())
        assert result.rate_wpm is None
        assert result.give_room is False
        assert result.may_abbreviate is False

    def test_something_that_is_not_an_event_changes_nothing(self):
        for value in (None, 42, "text", [1, 2]):
            result = speech_adjustments(value)
            assert result.rate_wpm is None


class TestTheUsersOwnRate:
    """
    §3.4.5: a rate the user set outranks the producer's hint.

    This is the rule most worth not getting wrong. Somebody who reads at 400
    words per minute chose that, and slowing them to 130 because a producer
    suggested it takes away something they decided.
    """

    def test_a_user_rate_wins_over_a_producer_hint(self):
        result = speech_adjustments(event(pace_wpm=130), user_rate_wpm=400)
        assert result.rate_wpm is None

    def test_a_user_rate_wins_even_for_a_reduced_event(self):
        # A user reading at their chosen rate has already decided how fast is
        # comfortable, including for demanding content.
        result = speech_adjustments(
            event(pace_wpm=130, cognitive_load="reduced"), user_rate_wpm=400,
        )
        assert result.rate_wpm is None

    def test_the_reason_says_why(self):
        result = speech_adjustments(event(pace_wpm=130), user_rate_wpm=400)
        assert "user" in result.reason

    def test_cognitive_load_is_still_reported_with_a_user_rate(self):
        # The rate is the user's, but whether to give the event room is still
        # worth knowing: §3.4.6's guidance is not only about speed.
        result = speech_adjustments(
            event(cognitive_load="reduced"), user_rate_wpm=400,
        )
        assert result.give_room is True

    def test_a_user_rate_of_zero_is_still_a_user_rate(self):
        # Falsy, and still a choice. `is not None` rather than a truth test is
        # the difference between honouring it and silently ignoring it.
        result = speech_adjustments(event(pace_wpm=130), user_rate_wpm=0)
        assert result.rate_wpm is None


class TestTurningItOff:

    def test_hints_can_be_turned_off(self):
        # Somebody who tried it and did not like it should be able to stop it
        # without uninstalling.
        result = speech_adjustments(event(pace_wpm=130), honour_pace=False)
        assert result.rate_wpm is None

    def test_turning_pace_off_does_not_turn_cognitive_load_off(self):
        result = speech_adjustments(
            event(pace_wpm=130, cognitive_load="reduced"), honour_pace=False,
        )
        assert result.rate_wpm is None
        assert result.give_room is True


class TestThePace:

    def test_a_valid_pace_is_used(self):
        assert speech_adjustments(event(pace_wpm=130)).rate_wpm == 130

    def test_the_slowest_and_fastest_the_schema_allows_are_used(self):
        assert speech_adjustments(event(pace_wpm=PACE_WPM_MIN)).rate_wpm == PACE_WPM_MIN
        assert speech_adjustments(event(pace_wpm=PACE_WPM_MAX)).rate_wpm == PACE_WPM_MAX

    def test_a_pace_above_the_engines_range_is_clamped(self):
        result = speech_adjustments(event(pace_wpm=400), engine_max=200)
        assert result.rate_wpm == 200

    def test_a_pace_below_the_engines_range_is_clamped(self):
        result = speech_adjustments(event(pace_wpm=100), engine_min=150)
        assert result.rate_wpm == 150

    def test_the_clamping_is_explained(self):
        result = speech_adjustments(event(pace_wpm=400), engine_max=200)
        assert "clamped" in result.reason

    def test_a_pace_outside_the_schemas_range_is_clamped_not_refused(self):
        # §3.4.5: never refuse an event over the hint. A producer sending 700
        # has a bug, and the event's text is still what the user needs.
        result = speech_adjustments(event(pace_wpm=700))
        assert result.rate_wpm == PACE_WPM_MAX
        assert "outside" in result.reason

    @pytest.mark.parametrize("value", ["130", 130.5, True, False, None, [130]])
    def test_a_pace_that_is_not_an_integer_is_ignored(self, value):
        result = speech_adjustments(event(pace_wpm=value))
        assert result.rate_wpm is None

    def test_a_boolean_is_not_an_integer_here(self):
        # bool is an int in Python, and a speech rate of True is not one.
        assert speech_adjustments(event(pace_wpm=True)).rate_wpm is None


class TestCognitiveLoad:

    def test_reduced_asks_for_room(self):
        result = speech_adjustments(event(cognitive_load="reduced"))
        assert result.give_room is True
        assert result.may_abbreviate is False

    def test_low_allows_abbreviating(self):
        result = speech_adjustments(event(cognitive_load="low"))
        assert result.may_abbreviate is True
        assert result.give_room is False

    def test_standard_asks_for_neither(self):
        result = speech_adjustments(event(cognitive_load="standard"))
        assert result.give_room is False
        assert result.may_abbreviate is False

    def test_reduced_slows_the_rate(self):
        plain = speech_adjustments(event(pace_wpm=200))
        reduced = speech_adjustments(event(pace_wpm=200, cognitive_load="reduced"))
        assert reduced.rate_wpm is not None
        assert plain.rate_wpm is not None
        assert reduced.rate_wpm < plain.rate_wpm

    def test_the_slowing_is_explained(self):
        result = speech_adjustments(event(pace_wpm=200, cognitive_load="reduced"))
        assert "reduced" in result.reason

    def test_reduced_asks_for_room_with_no_pace_at_all(self):
        result = speech_adjustments(event(cognitive_load="reduced"))
        assert result.give_room is True
        assert result.rate_wpm is None

    def test_a_value_from_a_newer_version_is_ignored_not_refused(self):
        # Forward compatibility. A subscriber that chokes on a value it does
        # not know cannot read a stream from a newer producer, and Chapter 12
        # §12.4 requires it to ignore what it does not recognise.
        result = speech_adjustments(event(cognitive_load="future_value"))
        assert result.give_room is False
        assert result.may_abbreviate is False

    @pytest.mark.parametrize("value", [3, None, True, ["low"], {"load": "low"}])
    def test_a_load_that_is_not_a_known_string_is_ignored(self, value):
        result = speech_adjustments(event(cognitive_load=value))
        assert result.give_room is False
        assert result.may_abbreviate is False

    def test_absence_is_not_standard(self):
        # §3.4.6: absence means the producer has not assessed it. A subscriber
        # that treats it as `standard` has invented a claim.
        absent = speech_adjustments(event())
        standard = speech_adjustments(event(cognitive_load="standard"))
        assert absent.give_room == standard.give_room
        assert absent.may_abbreviate == standard.may_abbreviate
        # They agree on behaviour, which is the point: behaving as before.
        assert absent.reason == ""


class TestClamping:

    def test_clamping_leaves_a_rate_inside_the_range_alone(self):
        assert clamp_rate(130, engine_min=80, engine_max=600) == 130

    def test_clamping_raises_a_rate_below_the_range(self):
        assert clamp_rate(10, engine_min=80, engine_max=600) == 80

    def test_clamping_lowers_a_rate_above_the_range(self):
        assert clamp_rate(10_000, engine_min=80, engine_max=600) == 600

    def test_a_single_point_range_is_handled(self):
        # An engine that offers exactly one rate is unusual and not impossible.
        assert clamp_rate(500, engine_min=200, engine_max=200) == 200


class TestTheWholeThingTogether:
    """
    The cases a real producer and a real user actually produce.
    """

    def test_a_yoruba_event_on_a_default_engine(self):
        # The multilingual extension recommends 130 wpm for Yoruba, and this
        # is the first release where that recommendation can reach a
        # subscriber at all.
        result = speech_adjustments(event(pace_wpm=130, cognitive_load="low"))
        assert result.rate_wpm == 130
        assert result.may_abbreviate is True

    def test_a_confirmation_in_yoruba_that_was_simplified(self):
        result = speech_adjustments(
            event(
                type="aaep:agent.awaiting.confirmation",
                pace_wpm=130,
                cognitive_load="reduced",
                urgency="critical",
            )
        )
        assert result.rate_wpm is not None and result.rate_wpm < 130
        assert result.give_room is True

    def test_a_fast_reader_is_left_alone_throughout(self):
        for load in (None, "low", "standard", "reduced"):
            fields = {"pace_wpm": 130}
            if load is not None:
                fields["cognitive_load"] = load
            result = speech_adjustments(event(**fields), user_rate_wpm=450)
            assert result.rate_wpm is None, f"overrode the user for load={load}"
