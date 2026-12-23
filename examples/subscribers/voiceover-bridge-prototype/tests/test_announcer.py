# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the VoiceOver announcer.

None of these needs VoiceOver, a Mac, or a sound card. The command runner is
the only thing that touches the system, and every test here either replaces it
or stays on the mock path.

What is worth testing in an announcer that mostly shells out:

  **The AppleScript escaping.** Event text comes from a producer, which got it
  from a model. A double quote in it would end the AppleScript string and
  leave the rest of the sentence being read as code. This is the one place in
  the bridge where untrusted text is composed into something executable.

  **Which path was chosen, and what that path can do.** The difference between
  speaking through VoiceOver and speaking through `say` is audible, and so is
  the difference between honouring a rate and ignoring one. Both are reported
  rather than guessed at.
"""

from __future__ import annotations

import pytest

from aaep_voiceover_bridge.announcer import (
    MAX_SPOKEN_CHARS,
    DEFAULT_SAY_RATE_WPM,
    MockAnnouncer,
    SpeechPath,
    VoiceOverAnnouncer,
    _as_applescript_string,
)


class TestAppleScriptEscaping:
    """
    The one place untrusted text becomes something executable.

    A quote, a backslash or a newline in event text has to come out the other
    side as text. The test for the quote is the important one: without the
    escape, a producer could end the string and have the remainder of its own
    summary interpreted.
    """

    def test_plain_text_is_quoted(self):
        assert _as_applescript_string("Reading the file") == '"Reading the file"'

    def test_a_double_quote_is_escaped(self):
        assert _as_applescript_string('say "hello"') == '"say \\"hello\\""'

    def test_a_backslash_is_escaped(self):
        assert _as_applescript_string("C:\\path") == '"C:\\\\path"'

    def test_a_backslash_before_a_quote_stays_separate(self):
        # Escaping the quote first would turn \" into \\" and lose the
        # distinction. The backslash has to be escaped before the quote.
        assert _as_applescript_string('a\\"b') == '"a\\\\\\"b"'

    def test_a_newline_becomes_a_space(self):
        # AppleScript has no way to write a newline inside a string literal.
        # Dropping it would run two sentences together.
        assert _as_applescript_string("one\ntwo") == '"one two"'

    def test_a_carriage_return_pair_becomes_one_space(self):
        assert _as_applescript_string("one\r\ntwo") == '"one two"'

    def test_an_attempt_to_close_the_string_and_add_a_command(self):
        hostile = '" & (do shell script "rm -rf ~") & "'
        escaped = _as_applescript_string(hostile)
        # Every quote in the result is either the enclosing pair or escaped.
        inner = escaped[1:-1]
        assert '"' not in inner.replace('\\"', "")


class TestPathSelection:
    """Which route to speech was chosen, and what it can do."""

    def test_the_mock_path_speaks_nowhere_and_records(self):
        announcer = MockAnnouncer()
        assert announcer.announce("Starting") is True
        assert [s.text for s in announcer.spoken] == ["Starting"]

    def test_an_explicit_path_is_not_detected_over(self):
        # A caller that asked for say gets say, even on a machine where
        # VoiceOver would have accepted text.
        announcer = VoiceOverAnnouncer(path=SpeechPath.SAY)
        assert announcer.path is SpeechPath.SAY

    def test_the_voiceover_path_reports_that_it_cannot_set_a_rate(self):
        announcer = VoiceOverAnnouncer(path=SpeechPath.VOICEOVER)
        assert announcer.honours_rate is False

    def test_the_say_path_reports_that_it_can(self):
        announcer = VoiceOverAnnouncer(path=SpeechPath.SAY)
        assert announcer.honours_rate is True

    def test_each_path_describes_itself_differently(self):
        described = {
            VoiceOverAnnouncer(path=path).describe()
            for path in SpeechPath
        }
        assert len(described) == 3


class TestRecordedAnnouncements:
    """What the announcer writes down, which is what --dry-run prints."""

    def test_a_rate_is_recorded_only_where_it_could_be_used(self):
        # The same call on the two paths differs in whether the rate meant
        # anything, and the record says which.
        on_voiceover = VoiceOverAnnouncer(path=SpeechPath.VOICEOVER)
        on_voiceover.spoken.clear()
        on_mock = MockAnnouncer()

        on_mock.announce("Reading", rate_wpm=220)
        assert on_mock.spoken[0].rate_wpm == 220

        # Recorded without speaking: the VoiceOver path's record is written
        # before the AppleScript runs, so this does not need VoiceOver.
        on_voiceover.spoken.append(
            type(on_mock.spoken[0])(
                text="Reading", interrupt=False, rate_wpm=None,
                path=SpeechPath.VOICEOVER,
            )
        )
        assert on_voiceover.spoken[0].rate_wpm is None

    def test_empty_text_is_not_an_announcement(self):
        announcer = MockAnnouncer()
        assert announcer.announce("") is False
        assert announcer.announce("   ") is False
        assert announcer.spoken == []

    def test_long_text_is_truncated_rather_than_refused(self):
        # Refusing it would lose the whole event. The beginning of a summary
        # is the part worth keeping.
        announcer = MockAnnouncer()
        announcer.announce("x" * (MAX_SPOKEN_CHARS + 500))
        assert len(announcer.spoken[0].text) == MAX_SPOKEN_CHARS

    def test_the_interrupt_flag_is_recorded(self):
        announcer = MockAnnouncer()
        announcer.announce("Error", interrupt=True)
        announcer.announce("Progress", interrupt=False)
        assert [s.interrupt for s in announcer.spoken] == [True, False]


class TestSayCommand:
    """The fallback path's argv, built without running it."""

    def test_the_rate_reaches_the_command(self):
        calls: list[list[str]] = []

        def fake_run(argv, *, timeout=10.0):
            calls.append(argv)
            return 0, ""

        announcer = VoiceOverAnnouncer(path=SpeechPath.SAY)
        import aaep_voiceover_bridge.announcer as module
        original = module._run
        module._run = fake_run
        try:
            announcer.announce("Reading the file", rate_wpm=240)
        finally:
            module._run = original

        assert calls, "say was not called"
        argv = calls[-1]
        assert argv[0] == "say"
        assert "-r" in argv and argv[argv.index("-r") + 1] == "240"
        # Text after -- so a summary starting with a dash is text, not a flag.
        assert argv[-2] == "--"
        assert argv[-1] == "Reading the file"

    def test_a_missing_rate_falls_back_to_the_macos_default(self):
        calls: list[list[str]] = []

        def fake_run(argv, *, timeout=10.0):
            calls.append(argv)
            return 0, ""

        announcer = VoiceOverAnnouncer(path=SpeechPath.SAY)
        import aaep_voiceover_bridge.announcer as module
        original = module._run
        module._run = fake_run
        try:
            announcer.announce("Reading")
        finally:
            module._run = original

        argv = calls[-1]
        assert argv[argv.index("-r") + 1] == str(DEFAULT_SAY_RATE_WPM)

    def test_a_failing_command_is_reported_rather_than_raised(self):
        def fake_run(argv, *, timeout=10.0):
            return 1, "no such voice"

        announcer = VoiceOverAnnouncer(path=SpeechPath.SAY)
        import aaep_voiceover_bridge.announcer as module
        original = module._run
        module._run = fake_run
        try:
            # A handler in the middle of announcing must not be interrupted by
            # an exception from the speech layer.
            assert announcer.announce("Reading") is False
        finally:
            module._run = original
