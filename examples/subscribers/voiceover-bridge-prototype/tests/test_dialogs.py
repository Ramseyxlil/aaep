# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the macOS dialogs, without opening one.

Every function under test takes its command runner as an argument, so these
pass in a runner that returns a recorded osascript reply. Nothing appears on
anybody's screen and nothing needs a Mac.

Two things are being checked.

**The reply parsing.** osascript prints an AppleScript record as comma
separated `key:value` pairs, and the answer can have fields on either side of
it. Getting that wrong sends AppleScript's bookkeeping to the producer as
part of somebody's answer, or drops the answer entirely.

**What happens when nobody answers.** A dialog that times out, a dialog the
user closed, and an osascript that failed all mean the same thing: no answer.
For a confirmation that means reject, because the action the producer
described is irreversible. For a clarification it means sending nothing, so
the producer's own default applies.
"""

from __future__ import annotations

import pytest

from aaep_voiceover_bridge.dialogs import (
    MAX_DIALOG_CHARS,
    USER_CANCELLED,
    as_applescript_string,
    clarify_through_dialog,
    confirm_through_dialog,
)


def runner(status: int, output: str):
    """A command runner that answers the same way every time."""
    calls: list[list[str]] = []

    def run(argv, *, timeout):
        calls.append(argv)
        return status, output

    run.calls = calls  # type: ignore[attr-defined]
    return run


class TestConfirm:
    """The dialog whose answer decides whether something irreversible runs."""

    def test_the_accept_button_accepts(self):
        run = runner(0, "button returned:Accept, gave up:false")
        assert confirm_through_dialog("Delete", "Gone", 60, run=run) == "accept"

    def test_the_reject_button_rejects(self):
        run = runner(0, "button returned:Reject, gave up:false")
        assert confirm_through_dialog("Delete", "Gone", 60, run=run) == "reject"

    def test_a_timeout_rejects(self):
        run = runner(0, "button returned:Reject, gave up:true")
        assert confirm_through_dialog("Delete", "Gone", 60, run=run) == "reject"

    def test_a_dismissed_dialog_rejects(self):
        run = runner(1, f"{USER_CANCELLED}. (-128)")
        assert confirm_through_dialog("Delete", "Gone", 60, run=run) == "reject"

    def test_a_failed_osascript_rejects(self):
        # Not an answer, so not an approval.
        run = runner(127, "osascript is not installed")
        assert confirm_through_dialog("Delete", "Gone", 60, run=run) == "reject"

    def test_nonsense_output_rejects(self):
        run = runner(0, "something unexpected")
        assert confirm_through_dialog("Delete", "Gone", 60, run=run) == "reject"

    def test_reject_is_the_default_button(self):
        run = runner(0, "button returned:Reject")
        confirm_through_dialog("Delete", "Gone", 60, run=run)
        script = run.calls[0][-1]
        assert 'default button "Reject"' in script

    def test_the_consequence_is_in_the_text_a_screen_reader_reads(self):
        run = runner(0, "button returned:Accept")
        confirm_through_dialog("Delete 400 files", "They cannot be recovered.", 60, run=run)
        script = run.calls[0][-1]
        assert "Delete 400 files" in script
        assert "They cannot be recovered." in script

    def test_the_timeout_reaches_the_dialog(self):
        run = runner(0, "button returned:Accept")
        confirm_through_dialog("Delete", "Gone", 45, run=run)
        assert "giving up after 45" in run.calls[0][-1]

    def test_a_zero_timeout_becomes_one_second_rather_than_none(self):
        # `giving up after 0` means never giving up in AppleScript, which
        # would leave the dialog open after the producer stopped waiting.
        run = runner(0, "button returned:Accept")
        confirm_through_dialog("Delete", "Gone", 0, run=run)
        assert "giving up after 1" in run.calls[0][-1]

    def test_a_long_action_is_truncated(self):
        run = runner(0, "button returned:Accept")
        confirm_through_dialog("x" * (MAX_DIALOG_CHARS * 2), "", 60, run=run)
        script = run.calls[0][-1]
        assert "..." in script
        assert len(script) < MAX_DIALOG_CHARS * 2


class TestClarifyWithChoices:
    """A list is the one shape AppleScript gets right."""

    def test_a_chosen_label_comes_back_as_its_value(self):
        run = runner(0, "development")
        answer = clarify_through_dialog(
            "Which branch?",
            [("main", "main"), ("dev", "development")],
            ["multiple_choice"], 60, run=run,
        )
        assert answer == "dev"

    def test_skipping_sends_nothing(self):
        run = runner(0, "false")
        answer = clarify_through_dialog(
            "Which branch?", [("main", "main")], ["multiple_choice"], 60, run=run,
        )
        assert answer is None

    def test_a_label_that_was_never_offered_sends_nothing(self):
        # Guessing which value was meant would mean the producer acting on
        # something nobody chose.
        run = runner(0, "something else entirely")
        answer = clarify_through_dialog(
            "Which branch?", [("main", "main")], ["multiple_choice"], 60, run=run,
        )
        assert answer is None

    def test_every_label_is_offered(self):
        run = runner(0, "main")
        clarify_through_dialog(
            "Which branch?",
            [("main", "main"), ("dev", "development"), ("rel", "release")],
            ["multiple_choice"], 60, run=run,
        )
        script = run.calls[0][-1]
        for label in ("main", "development", "release"):
            assert f'"{label}"' in script


class TestClarifyYesNo:
    """Two buttons, which is faster to answer than typing."""

    def test_yes(self):
        run = runner(0, "button returned:Yes, gave up:false")
        assert clarify_through_dialog("Continue?", [], ["yes_no"], 60, run=run) == "yes"

    def test_no(self):
        run = runner(0, "button returned:No, gave up:false")
        assert clarify_through_dialog("Continue?", [], ["yes_no"], 60, run=run) == "no"

    def test_skip(self):
        run = runner(0, "button returned:Skip, gave up:false")
        assert clarify_through_dialog("Continue?", [], ["yes_no"], 60, run=run) is None

    def test_a_timeout_sends_nothing(self):
        run = runner(0, "button returned:Yes, gave up:true")
        assert clarify_through_dialog("Continue?", [], ["yes_no"], 60, run=run) is None


class TestClarifyFreeText:
    """A text field, and the record parsing that goes with it."""

    def test_the_answer_is_read_out_of_the_record(self):
        run = runner(0, "button returned:Send, text returned:the main branch, gave up:false")
        answer = clarify_through_dialog("Which branch?", [], ["freetext"], 60, run=run)
        assert answer == "the main branch"

    def test_an_answer_containing_a_comma_survives(self):
        # The field is cut at the names that follow it, not at every comma.
        run = runner(
            0, "button returned:Send, text returned:yes, but only the first one, gave up:false",
        )
        answer = clarify_through_dialog("Which?", [], ["freetext"], 60, run=run)
        assert answer == "yes, but only the first one"

    def test_the_answer_as_the_last_field_survives(self):
        run = runner(0, "button returned:Send, text returned:main")
        assert clarify_through_dialog("Which?", [], ["freetext"], 60, run=run) == "main"

    def test_an_empty_answer_is_no_answer(self):
        run = runner(0, "button returned:Send, text returned:, gave up:false")
        assert clarify_through_dialog("Which?", [], ["freetext"], 60, run=run) is None

    def test_skipping_sends_nothing(self):
        run = runner(0, "button returned:Skip, text returned:, gave up:false")
        assert clarify_through_dialog("Which?", [], ["freetext"], 60, run=run) is None

    def test_a_timeout_sends_nothing(self):
        run = runner(0, "button returned:Send, text returned:half typed, gave up:true")
        assert clarify_through_dialog("Which?", [], ["freetext"], 60, run=run) is None

    def test_a_dismissed_dialog_sends_nothing(self):
        run = runner(1, f"{USER_CANCELLED}. (-128)")
        assert clarify_through_dialog("Which?", [], ["freetext"], 60, run=run) is None

    def test_a_record_with_no_text_field_sends_nothing(self):
        run = runner(0, "button returned:Send, gave up:false")
        assert clarify_through_dialog("Which?", [], ["freetext"], 60, run=run) is None


class TestQuestionEscaping:
    """The question is producer text, and it goes into a script."""

    def test_a_quote_in_a_question_cannot_end_the_string(self):
        run = runner(0, "button returned:Send, text returned:ok")
        clarify_through_dialog(
            'Should I run "rm -rf" for you?', [], ["freetext"], 60, run=run,
        )
        script = run.calls[0][-1]
        # Both quotes in the question survive as escaped quotes.
        assert '\\"rm -rf\\"' in script

    def test_the_escaping_helper_is_the_one_the_announcer_uses(self):
        # Two copies of this would drift, and the one that drifted would be
        # the one somebody's text went through.
        assert as_applescript_string('a"b') == '"a\\"b"'
