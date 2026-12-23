# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the Orca announcer, with no speech server running.

The part worth testing hardest is the rate conversion, because it is the one
place this bridge turns an absolute number into a relative one and can be
wrong in a way nobody notices until they hear it.

AAEP's `pace_wpm` is words per minute. Speech Dispatcher's rate is -100 to
100, relative to whatever the user's output module calls normal. There is no
exact conversion, and the tests below fix the properties that have to hold
rather than exact values that would only be true for one output module:

  The baseline maps to 0, so a hint at the assumed normal rate changes
  nothing.

  The conversion is monotonic, so a faster hint never produces a slower rate.

  Everything stays inside -100 to 100, because a value outside it is not a
  rate Speech Dispatcher will take, and the text matters more than the hint.
"""

from __future__ import annotations

import pytest

from aaep_orca_bridge.announcer import (
    ASSUMED_BASELINE_WPM,
    ASSUMED_FASTEST_WPM,
    ASSUMED_SLOWEST_WPM,
    MAX_SPOKEN_CHARS,
    MockAnnouncer,
    OrcaAnnouncer,
    Priority,
    SpeechPath,
    wpm_to_dispatcher_rate,
)


class TestRateConversion:
    """Words per minute into Speech Dispatcher's relative scale."""

    def test_the_baseline_changes_nothing(self):
        assert wpm_to_dispatcher_rate(ASSUMED_BASELINE_WPM) == 0

    def test_the_slow_end_is_the_bottom_of_the_scale(self):
        assert wpm_to_dispatcher_rate(ASSUMED_SLOWEST_WPM) == -100

    def test_the_fast_end_is_the_top_of_the_scale(self):
        assert wpm_to_dispatcher_rate(ASSUMED_FASTEST_WPM) == 100

    @pytest.mark.parametrize("wpm", [1, 40, 79])
    def test_below_the_slow_end_clamps(self, wpm):
        # The text matters more than the hint, so an unreachable rate is the
        # nearest reachable one rather than a refusal.
        assert wpm_to_dispatcher_rate(wpm) == -100

    @pytest.mark.parametrize("wpm", [451, 900, 10_000])
    def test_above_the_fast_end_clamps(self, wpm):
        assert wpm_to_dispatcher_rate(wpm) == 100

    def test_the_conversion_never_leaves_the_scale(self):
        for wpm in range(50, 600, 7):
            assert -100 <= wpm_to_dispatcher_rate(wpm) <= 100

    def test_faster_is_never_slower(self):
        previous = -101
        for wpm in range(80, 451, 5):
            rate = wpm_to_dispatcher_rate(wpm)
            assert rate >= previous, f"{wpm} wpm went backwards"
            previous = rate

    def test_a_slower_hint_asks_for_a_negative_rate(self):
        assert wpm_to_dispatcher_rate(130) < 0

    def test_a_faster_hint_asks_for_a_positive_rate(self):
        assert wpm_to_dispatcher_rate(300) > 0

    def test_the_two_halves_meet_at_the_baseline(self):
        # One step either side of the baseline stays either side of zero.
        assert wpm_to_dispatcher_rate(ASSUMED_BASELINE_WPM - 1) <= 0
        assert wpm_to_dispatcher_rate(ASSUMED_BASELINE_WPM + 1) >= 0


class TestPaths:
    """Which client was chosen, and what that client can do."""

    def test_the_mock_path_speaks_nowhere_and_records(self):
        announcer = MockAnnouncer()
        assert announcer.announce("Starting", priority=Priority.MESSAGE) is True
        assert [s.text for s in announcer.spoken] == ["Starting"]

    def test_only_the_open_connection_can_cancel(self):
        # spd-say starts a process per message and has no handle on the ones
        # before it, so an urgent announcement there waits its turn.
        assert OrcaAnnouncer(path=SpeechPath.SPD_SAY).can_cancel is False

    def test_both_real_paths_can_set_a_rate(self):
        for path in (SpeechPath.SPEECHD, SpeechPath.SPD_SAY):
            assert OrcaAnnouncer(path=path).honours_rate is True

    def test_asking_for_the_module_without_it_installed_falls_back(self):
        """
        A path that cannot be opened becomes one that can.

        Speech Dispatcher not being reachable is not a reason to say nothing.
        The constructor reports what it ended up with, which is what the
        startup line prints, so a user is told rather than left guessing why
        their voice settings are not applying.
        """
        announcer = OrcaAnnouncer(path=SpeechPath.SPEECHD)
        # On a machine with python3-speechd this stays SPEECHD. Without it,
        # the fallback is spd-say, or the recorder when that is missing too.
        assert announcer.path in (
            SpeechPath.SPEECHD, SpeechPath.SPD_SAY, SpeechPath.MOCK,
        )
        if announcer.path is not SpeechPath.SPEECHD:
            assert announcer.can_cancel is False

    def test_each_path_describes_itself_differently(self):
        # describe() reads self.path, so the three descriptions are checked
        # by setting it rather than by constructing three announcers: two of
        # those constructions fall back on a machine with no speech server.
        announcer = MockAnnouncer()
        described = set()
        for path in SpeechPath:
            announcer.path = path
            described.add(announcer.describe())
        assert len(described) == 3

    def test_every_description_names_orca_or_says_it_is_silent(self):
        # The line is printed at startup and is the only place a user learns
        # whether their voice settings apply.
        announcer = MockAnnouncer()
        for path in SpeechPath:
            announcer.path = path
            described = announcer.describe()
            assert "Orca" in described or "recorded" in described


class TestRecordedAnnouncements:
    """What the announcer writes down, which is what --dry-run prints."""

    def test_the_priority_is_recorded(self):
        announcer = MockAnnouncer()
        announcer.announce("Error", priority=Priority.IMPORTANT)
        announcer.announce("Progress", priority=Priority.PROGRESS)
        assert [s.priority for s in announcer.spoken] == [
            Priority.IMPORTANT, Priority.PROGRESS,
        ]

    def test_both_the_hint_and_the_converted_rate_are_recorded(self):
        # The hint is what the producer asked for and the rate is what Speech
        # Dispatcher was told. Keeping both is what makes a surprising rate
        # diagnosable.
        announcer = MockAnnouncer()
        announcer.announce("Reading", rate_wpm=130)
        spoken = announcer.spoken[0]
        assert spoken.rate_wpm == 130
        assert spoken.rate == wpm_to_dispatcher_rate(130)

    def test_no_hint_means_no_rate_was_sent(self):
        announcer = MockAnnouncer()
        announcer.announce("Reading")
        assert announcer.spoken[0].rate is None

    def test_empty_text_is_not_an_announcement(self):
        announcer = MockAnnouncer()
        assert announcer.announce("") is False
        assert announcer.announce("   ") is False
        assert announcer.spoken == []

    def test_long_text_is_truncated_rather_than_refused(self):
        announcer = MockAnnouncer()
        announcer.announce("x" * (MAX_SPOKEN_CHARS + 500))
        assert len(announcer.spoken[0].text) == MAX_SPOKEN_CHARS

    def test_the_default_priority_is_the_document_text_one(self):
        announcer = MockAnnouncer()
        announcer.announce("Something")
        assert announcer.spoken[0].priority is Priority.TEXT


class TestSpdSayCommand:
    """The fallback client's argv, built without running it."""

    def _capture(self, monkeypatch):
        calls: list[list[str]] = []

        class Completed:
            returncode = 0
            stdout = ""
            stderr = ""

        def fake_run(argv, **kwargs):
            calls.append(argv)
            return Completed()

        monkeypatch.setattr("aaep_orca_bridge.announcer.subprocess.run", fake_run)
        return calls

    def test_the_priority_reaches_the_command(self, monkeypatch):
        calls = self._capture(monkeypatch)
        announcer = OrcaAnnouncer(path=SpeechPath.SPD_SAY)
        announcer.announce("Error", priority=Priority.IMPORTANT)
        argv = calls[-1]
        assert argv[0] == "spd-say"
        assert argv[argv.index("-P") + 1] == "important"

    def test_the_converted_rate_reaches_the_command(self, monkeypatch):
        calls = self._capture(monkeypatch)
        announcer = OrcaAnnouncer(path=SpeechPath.SPD_SAY)
        announcer.announce("Reading", rate_wpm=130)
        argv = calls[-1]
        assert argv[argv.index("-r") + 1] == str(wpm_to_dispatcher_rate(130))

    def test_text_comes_after_a_double_dash(self, monkeypatch):
        # A summary starting with a dash is text, not a flag.
        calls = self._capture(monkeypatch)
        announcer = OrcaAnnouncer(path=SpeechPath.SPD_SAY)
        announcer.announce("-- deleted three files")
        argv = calls[-1]
        assert argv[-2] == "--"
        assert argv[-1] == "-- deleted three files"

    def test_a_failing_command_is_reported_rather_than_raised(self, monkeypatch):
        class Failed:
            returncode = 1
            stdout = ""
            stderr = "no speech server"

        monkeypatch.setattr(
            "aaep_orca_bridge.announcer.subprocess.run",
            lambda argv, **kwargs: Failed(),
        )
        announcer = OrcaAnnouncer(path=SpeechPath.SPD_SAY)
        # A handler in the middle of announcing must not be interrupted by an
        # exception from the speech layer.
        assert announcer.announce("Reading") is False

    def test_a_missing_command_is_reported_rather_than_raised(self, monkeypatch):
        def missing(argv, **kwargs):
            raise FileNotFoundError(argv[0])

        monkeypatch.setattr("aaep_orca_bridge.announcer.subprocess.run", missing)
        announcer = OrcaAnnouncer(path=SpeechPath.SPD_SAY)
        assert announcer.announce("Reading") is False
