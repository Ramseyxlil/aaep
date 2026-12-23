# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Turning `pace_wpm` and `cognitive_load` into speech settings.

Both fields were added to the envelope in 1.1.0 by ACP-0004. Both are hints,
and Chapter 3 §3.4.5 and §3.4.6 are specific about what a subscriber may and
may not do with them. This module is where those rules live, so the handler
does not have to restate them and so they can be tested without a speech
engine running.

The rules that matter most, because getting them wrong takes something away
from the user rather than failing to add something:

  A rate the user set outranks the producer's hint. Somebody who reads at 400
  words per minute chose that, and a producer recommending 130 must not slow
  them down. §3.4.5.

  A rate outside the engine's range is clamped, never a reason to refuse the
  event. The hint is about the text; refusing the text over the hint loses the
  thing the user needed. §3.4.5.

  `reduced` means the producer simplified the text, not that the event is
  important. Treating it as importance would make it useless for the people it
  is for, the way aria-live="assertive" became useless by being applied to
  everything. §3.4.6.

  An absent `cognitive_load` is not `standard`. It means the producer has not
  assessed it, so the subscriber behaves as it did before the field existed.
  §3.4.6.

Kept in step with the copies in the other subscribers that speak. Each is an
independently installable package, and none of them should have to depend on
another to read a hint correctly.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

#: Bounds the schema sets on pace_wpm, so a value outside them is a producer
#: bug rather than a rate to try to honour.
PACE_WPM_MIN = 80
PACE_WPM_MAX = 600

#: How much slower to read an event the producer marked `reduced`, as a
#: fraction of the rate that would otherwise be used.
#:
#: §3.4.6 says a subscriber SHOULD give a `reduced` event more room and does
#: not say how much. 0.85 is a noticeable slowing that does not sound broken,
#: and it is a starting point rather than a finding: the right number comes
#: from testing with people who need it, which has not happened.
REDUCED_RATE_FACTOR = 0.85

#: Values §3.4.6 allows.
COGNITIVE_LOAD_VALUES = frozenset({"low", "standard", "reduced"})


@dataclass(frozen=True)
class SpeechAdjustments:
    """
    What to do with one event, derived from its hints.

    `rate_wpm` is None when nothing should change, which is the common case:
    no hint, or a user who has set their own rate.
    """

    #: Rate to speak at, or None to leave the engine's current rate alone.
    rate_wpm: int | None = None

    #: Whether this event should be given room rather than queued behind
    #: whatever is speaking. True only for `reduced`.
    give_room: bool = False

    #: Whether this event is a candidate for batching or abbreviating. True
    #: only for `low`, and never overrides the rule that critical events are
    #: not filtered.
    may_abbreviate: bool = False

    #: Why the rate is what it is, for a log or a debug display. Empty when
    #: nothing was adjusted.
    reason: str = ""


def clamp_rate(rate: int, *, engine_min: int, engine_max: int) -> int:
    """Bring a rate inside the engine's range. Never a reason to refuse."""
    return max(engine_min, min(engine_max, rate))


def speech_adjustments(
    event: Any,
    *,
    honour_pace: bool = True,
    user_rate_wpm: int | None = None,
    engine_min: int = PACE_WPM_MIN,
    engine_max: int = PACE_WPM_MAX,
) -> SpeechAdjustments:
    """
    Work out how to speak one event.

    `user_rate_wpm` is the rate the user set, if they set one. When it is
    given, no producer hint changes it: that is §3.4.5, and it is the rule
    most worth not getting wrong, because overriding it takes away something
    the user chose rather than failing to add something they did not ask for.

    `honour_pace` lets a user turn the whole thing off. Somebody who tried it
    and did not like it should be able to stop it without uninstalling.
    """
    if not isinstance(event, dict):
        return SpeechAdjustments()

    load = event.get("cognitive_load")
    if not isinstance(load, str) or load not in COGNITIVE_LOAD_VALUES:
        # Absent, or a value from a newer version this subscriber does not
        # know. Either way: behave as if the field were not there, which is
        # what §3.4.6 requires and what forward compatibility requires.
        load = None

    give_room = load == "reduced"
    may_abbreviate = load == "low"

    if user_rate_wpm is not None:
        # The user has chosen. Nothing below may change it, including the
        # slowing for `reduced`: a user reading at their chosen rate has
        # already decided how fast is comfortable.
        return SpeechAdjustments(
            rate_wpm=None,
            give_room=give_room,
            may_abbreviate=may_abbreviate,
            reason="the user has set a rate, which outranks the producer's hint",
        )

    if not honour_pace:
        return SpeechAdjustments(
            rate_wpm=None,
            give_room=give_room,
            may_abbreviate=may_abbreviate,
            reason="pace hints are turned off",
        )

    pace = event.get("pace_wpm")
    if isinstance(pace, bool) or not isinstance(pace, int):
        # Not a rate. A producer sending a string or a boolean has a bug, and
        # the event's text is still worth reading.
        if give_room:
            return SpeechAdjustments(
                give_room=True,
                may_abbreviate=False,
                reason="cognitive_load is reduced; no usable pace_wpm",
            )
        return SpeechAdjustments(
            give_room=give_room, may_abbreviate=may_abbreviate
        )

    reason = f"producer recommends {pace} wpm"
    rate = pace
    if not PACE_WPM_MIN <= pace <= PACE_WPM_MAX:
        reason = (
            f"producer recommended {pace} wpm, outside the "
            f"{PACE_WPM_MIN} to {PACE_WPM_MAX} the schema allows"
        )

    if give_room:
        rate = int(round(rate * REDUCED_RATE_FACTOR))
        reason += "; slowed because cognitive_load is reduced"

    clamped = clamp_rate(rate, engine_min=engine_min, engine_max=engine_max)
    if clamped != rate:
        reason += f"; clamped to {clamped} wpm by the speech engine's range"

    return SpeechAdjustments(
        rate_wpm=clamped,
        give_room=give_room,
        may_abbreviate=may_abbreviate,
        reason=reason,
    )
