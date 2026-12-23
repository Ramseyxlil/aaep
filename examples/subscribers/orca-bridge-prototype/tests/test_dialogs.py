# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the Linux dialogs, without opening one.

Every function under test takes its command runner as an argument, so these
pass in a runner that returns a recorded reply. Nothing appears on anybody's
screen, and these run on a machine with neither zenity nor kdialog installed.

Two things are being checked.

**The exit codes.** zenity and kdialog answer with a status rather than with
text, and they do not agree: zenity uses 5 for its own `--timeout` and
kdialog has no timeout at all. Reading those wrong turns a dialog nobody
answered into an approval.

**What happens when nobody answers.** A dialog that timed out, a dialog the
user closed, and a program that is not installed all mean no answer. For a
confirmation that means reject, because the action the producer described is
irreversible. For a clarification it means sending nothing, so the producer's
own default applies.
"""

from __future__ import annotations

import pytest

from aaep_orca_bridge.dialogs import (
    MAX_DIALOG_CHARS,
    DialogProgram,
    clarify_through_dialog,
    confirm_through_dialog,
    detect_dialog_program,
)

BOTH = [DialogProgram.ZENITY, DialogProgram.KDIALOG]


def runner(status: int, output: str = ""):
    """A command runner that answers the same way every time."""
    calls: list[list[str]] = []

    def run(argv, *, timeout):
        calls.append(argv)
        return status, output

    run.calls = calls  # type: ignore[attr-defined]
    return run


class TestDetection:
    """Which program is installed, if any."""

    def test_detection_answers_with_one_of_the_three(self):
        assert detect_dialog_program() in (
            DialogProgram.ZENITY, DialogProgram.KDIALOG, DialogProgram.NONE,
        )

    def test_gtk_is_preferred(self, monkeypatch):
        # zenity first, because GNOME is the desktop most Orca users are on.
        monkeypatch.setattr(
            "aaep_orca_bridge.dialogs.shutil.which",
            lambda name: f"/usr/bin/{name}",
        )
        assert detect_dialog_program() is DialogProgram.ZENITY

    def test_qt_is_used_when_gtk_is_absent(self, monkeypatch):
        monkeypatch.setattr(
            "aaep_orca_bridge.dialogs.shutil.which",
            lambda name: "/usr/bin/kdialog" if name == "kdialog" else None,
        )
        assert detect_dialog_program() is DialogProgram.KDIALOG

    def test_neither_is_none(self, monkeypatch):
        monkeypatch.setattr(
            "aaep_orca_bridge.dialogs.shutil.which", lambda name: None,
        )
        assert detect_dialog_program() is DialogProgram.NONE


class TestConfirm:
    """The dialog whose answer decides whether something irreversible runs."""

    @pytest.mark.parametrize("program", BOTH)
    def test_the_affirmative_button_accepts(self, program):
        run = runner(0)
        assert confirm_through_dialog(
            "Delete", "Gone", 60, program=program, run=run,
        ) == "accept"

    @pytest.mark.parametrize("program", BOTH)
    def test_the_negative_button_rejects(self, program):
        run = runner(1)
        assert confirm_through_dialog(
            "Delete", "Gone", 60, program=program, run=run,
        ) == "reject"

    def test_zenitys_timeout_status_rejects(self):
        # zenity exits 5 when --timeout expires. Reading that as anything
        # other than a refusal would approve an action nobody answered for.
        run = runner(5)
        assert confirm_through_dialog(
            "Delete", "Gone", 60, program=DialogProgram.ZENITY, run=run,
        ) == "reject"

    @pytest.mark.parametrize("program", BOTH)
    def test_a_missing_program_rejects(self, program):
        run = runner(127)
        assert confirm_through_dialog(
            "Delete", "Gone", 60, program=program, run=run,
        ) == "reject"

    @pytest.mark.parametrize("program", BOTH)
    def test_a_killed_dialog_rejects(self, program):
        run = runner(124)
        assert confirm_through_dialog(
            "Delete", "Gone", 60, program=program, run=run,
        ) == "reject"

    def test_no_program_at_all_rejects_without_asking(self):
        run = runner(0)
        assert confirm_through_dialog(
            "Delete", "Gone", 60, program=DialogProgram.NONE, run=run,
        ) == "reject"
        assert run.calls == []

    def test_zenity_defaults_to_the_refusal(self):
        run = runner(1)
        confirm_through_dialog(
            "Delete", "Gone", 60, program=DialogProgram.ZENITY, run=run,
        )
        assert "--default-cancel" in run.calls[0]

    @pytest.mark.parametrize("program", BOTH)
    def test_the_consequence_is_in_the_text_orca_reads(self, program):
        run = runner(0)
        confirm_through_dialog(
            "Delete 400 files", "They cannot be recovered.", 60,
            program=program, run=run,
        )
        joined = " ".join(run.calls[0])
        assert "Delete 400 files" in joined
        assert "They cannot be recovered." in joined

    def test_the_timeout_reaches_zenity(self):
        run = runner(0)
        confirm_through_dialog(
            "Delete", "Gone", 45, program=DialogProgram.ZENITY, run=run,
        )
        argv = run.calls[0]
        assert argv[argv.index("--timeout") + 1] == "45"

    @pytest.mark.parametrize("program", BOTH)
    def test_the_text_is_one_argument_not_a_shell_string(self, program):
        # A question containing a semicolon stays a question.
        run = runner(0)
        confirm_through_dialog(
            "Delete; rm -rf /", "Gone", 60, program=program, run=run,
        )
        assert "Delete; rm -rf /\n\nGone" in run.calls[0]

    @pytest.mark.parametrize("program", BOTH)
    def test_a_long_action_is_truncated(self, program):
        run = runner(0)
        confirm_through_dialog(
            "x" * (MAX_DIALOG_CHARS * 2), "", 60, program=program, run=run,
        )
        text = [a for a in run.calls[0] if a.startswith("x")][0]
        assert text.endswith("...")
        assert len(text) == MAX_DIALOG_CHARS + 3


class TestClarifyWithChoices:
    """A list, which both programs can show and Orca can read."""

    @pytest.mark.parametrize("program", BOTH)
    def test_a_chosen_label_comes_back_as_its_value(self, program):
        run = runner(0, "development")
        answer = clarify_through_dialog(
            "Which branch?",
            [("main", "main"), ("dev", "development")],
            ["multiple_choice"], 60, program=program, run=run,
        )
        assert answer == "dev"

    @pytest.mark.parametrize("program", BOTH)
    def test_a_closed_list_sends_nothing(self, program):
        run = runner(1, "")
        assert clarify_through_dialog(
            "Which branch?", [("main", "main")], ["multiple_choice"], 60,
            program=program, run=run,
        ) is None

    @pytest.mark.parametrize("program", BOTH)
    def test_a_label_that_was_never_offered_sends_nothing(self, program):
        # Guessing which value was meant would mean the producer acting on
        # something nobody chose.
        run = runner(0, "something else entirely")
        assert clarify_through_dialog(
            "Which branch?", [("main", "main")], ["multiple_choice"], 60,
            program=program, run=run,
        ) is None

    @pytest.mark.parametrize("program", BOTH)
    def test_every_label_is_offered(self, program):
        run = runner(0, "main")
        clarify_through_dialog(
            "Which branch?",
            [("main", "main"), ("dev", "development"), ("rel", "release")],
            ["multiple_choice"], 60, program=program, run=run,
        )
        argv = run.calls[0]
        for label in ("main", "development", "release"):
            assert label in argv

    def test_kdialog_gets_a_tag_for_every_label(self):
        # kdialog's menu returns the tag, so the label is its own tag and
        # both programs answer with the same thing.
        run = runner(0, "main")
        clarify_through_dialog(
            "Which?", [("main", "main"), ("dev", "development")],
            ["multiple_choice"], 60, program=DialogProgram.KDIALOG, run=run,
        )
        argv = run.calls[0]
        assert argv.count("development") == 2


class TestClarifyYesNo:
    """Two buttons, which is faster than typing and cannot be mistyped."""

    @pytest.mark.parametrize("program", BOTH)
    def test_yes(self, program):
        run = runner(0)
        assert clarify_through_dialog(
            "Continue?", [], ["yes_no"], 60, program=program, run=run,
        ) == "yes"

    @pytest.mark.parametrize("program", BOTH)
    def test_no(self, program):
        run = runner(1)
        assert clarify_through_dialog(
            "Continue?", [], ["yes_no"], 60, program=program, run=run,
        ) == "no"

    def test_a_zenity_timeout_sends_nothing_rather_than_no(self):
        # 5 is the timeout, not the negative button. Sending "no" would be
        # answering on the user's behalf.
        run = runner(5)
        assert clarify_through_dialog(
            "Continue?", [], ["yes_no"], 60, program=DialogProgram.ZENITY, run=run,
        ) is None


class TestClarifyFreeText:
    """A text field."""

    @pytest.mark.parametrize("program", BOTH)
    def test_the_typed_answer_comes_back(self, program):
        run = runner(0, "the main branch")
        assert clarify_through_dialog(
            "Which branch?", [], ["freetext"], 60, program=program, run=run,
        ) == "the main branch"

    @pytest.mark.parametrize("program", BOTH)
    def test_an_empty_answer_is_no_answer(self, program):
        run = runner(0, "")
        assert clarify_through_dialog(
            "Which?", [], ["freetext"], 60, program=program, run=run,
        ) is None

    @pytest.mark.parametrize("program", BOTH)
    def test_a_cancelled_field_sends_nothing(self, program):
        run = runner(1, "")
        assert clarify_through_dialog(
            "Which?", [], ["freetext"], 60, program=program, run=run,
        ) is None

    def test_no_program_at_all_sends_nothing_without_asking(self):
        run = runner(0, "main")
        assert clarify_through_dialog(
            "Which?", [], ["freetext"], 60, program=DialogProgram.NONE, run=run,
        ) is None
        assert run.calls == []
