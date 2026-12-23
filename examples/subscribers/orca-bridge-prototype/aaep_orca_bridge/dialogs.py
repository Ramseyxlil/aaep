# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
dialogs.py: asking the user something, on Linux, accessibly.

When an agent stops to ask whether it may do something irreversible, the
question has to reach a person and the answer has to get back. On Linux the
accessible way to do that from a command-line tool is a real toolkit dialog,
because a GTK or Qt dialog is an AT-SPI tree and Orca reads AT-SPI. A prompt
in a terminal is not equivalent: it only works while the terminal has focus,
and somebody whose agent runs in the background will not hear the question.

Two dialog programs are tried, in this order:

**zenity**, GTK, which is installed by default on GNOME, the desktop most
Orca users are on.

**kdialog**, Qt, for KDE, where zenity is usually absent.

Neither is a dependency of this package. They are programs that may be on the
machine, and the bridge says at startup which one it found, or that it found
neither and will use the terminal.

Every function here takes the command runner as an argument, which is what
makes these testable: the tests pass a runner that returns a recorded reply,
and nothing opens on anybody's screen.

Arguments are passed as a fixed argv, never as a shell string. Question text
comes from a producer, which got it from a model, and a question containing a
semicolon must stay a question rather than becoming a second command.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from enum import Enum
from typing import Protocol

logger = logging.getLogger("aaep_orca_bridge.dialogs")

#: Longest question text put into a dialog. Longer than this is not readable.
MAX_DIALOG_CHARS = 1000


class DialogProgram(Enum):
    """Which dialog program this machine has."""

    ZENITY = "zenity"
    KDIALOG = "kdialog"
    NONE = "none"


class CommandRunner(Protocol):
    """Runs a command and returns its exit status and stripped stdout."""

    def __call__(self, argv: list[str], *, timeout: float) -> tuple[int, str]:
        """Run `argv`, returning (status, stdout)."""


def run_command(argv: list[str], *, timeout: float) -> tuple[int, str]:
    """The real runner. Takes a fixed argv and never a shell string."""
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
            argv, capture_output=True, text=True, timeout=timeout, check=False,
        )
    except FileNotFoundError:
        return 127, ""
    except subprocess.TimeoutExpired:
        return 124, ""
    return completed.returncode, (completed.stdout or "").strip()


def detect_dialog_program() -> DialogProgram:
    """Which dialog program is installed, preferring the GTK one."""
    if shutil.which("zenity"):
        return DialogProgram.ZENITY
    if shutil.which("kdialog"):
        return DialogProgram.KDIALOG
    return DialogProgram.NONE


def _truncate(text: str) -> str:
    if len(text) <= MAX_DIALOG_CHARS:
        return text
    return text[:MAX_DIALOG_CHARS] + "..."


def confirm_through_dialog(
    action: str,
    consequence: str,
    timeout_seconds: int,
    *,
    program: DialogProgram,
    run: CommandRunner = run_command,
) -> str:
    """
    Ask the user to approve an action. Returns "accept" or "reject".

    Reject is the answer to everything that is not an explicit approval: a
    dialog the user closed, a dialog that timed out, a program that failed.
    An action the producer called irreversible does not get done because
    nobody answered.

    zenity exits 0 for the affirmative button, 1 for the negative one or a
    closed window, and 5 when `--timeout` expires. kdialog exits 0 and 1 the
    same way and has no timeout, so one is imposed on the process instead.
    """
    prompt = _truncate(f"{action}\n\n{consequence}" if consequence else action)
    timeout = max(1, int(timeout_seconds))
    command_timeout = float(timeout + 5)

    if program is DialogProgram.ZENITY:
        argv = [
            "zenity", "--question",
            "--title", "An agent is asking permission",
            "--text", prompt,
            "--ok-label", "Accept",
            "--cancel-label", "Reject",
            "--default-cancel",
            "--timeout", str(timeout),
        ]
    elif program is DialogProgram.KDIALOG:
        argv = [
            "kdialog",
            "--title", "An agent is asking permission",
            "--warningyesno", prompt,
            "--yes-label", "Accept",
            "--no-label", "Reject",
        ]
    else:
        logger.warning("No dialog program; rejecting.")
        return "reject"

    status, _ = run(argv, timeout=command_timeout)
    if status == 0:
        return "accept"
    if status == 5:
        logger.info("The confirmation dialog timed out; rejecting.")
    elif status not in (1, 256):
        logger.warning("The confirmation dialog exited %d; rejecting.", status)
    return "reject"


def clarify_through_dialog(
    question: str,
    choices: list[tuple[str, str]],
    kinds: list[str],
    timeout_seconds: int,
    *,
    program: DialogProgram,
    run: CommandRunner = run_command,
) -> str | None:
    """
    Ask the producer's question. Returns the answer, or None for no answer.

    Three shapes, matching what the producer said it would accept: a list to
    pick from, two buttons for yes or no, and a text field for everything
    else.

    None means no answer, which is not a failure. The producer advertised a
    default_response and a timeout, and a user who closes the dialog is
    exercising that.
    """
    prompt = _truncate(question)
    timeout = max(1, int(timeout_seconds))
    command_timeout = float(timeout + 5)

    if program is DialogProgram.NONE:
        return None

    if choices:
        answer = _ask_for_a_choice(
            prompt, choices, program=program, run=run,
            timeout=timeout, command_timeout=command_timeout,
        )
        if answer is None:
            return None
        # The dialog returns the label. The producer wants the value.
        for value, label in choices:
            if label == answer:
                return value
        logger.warning(
            "The dialog returned %r, which is not one of the labels offered; "
            "sending no answer rather than guessing.", answer,
        )
        return None

    if "yes_no" in kinds:
        if program is DialogProgram.ZENITY:
            argv = [
                "zenity", "--question",
                "--title", "An agent is asking a question",
                "--text", prompt,
                "--ok-label", "Yes", "--cancel-label", "No",
                "--timeout", str(timeout),
            ]
        else:
            argv = [
                "kdialog", "--title", "An agent is asking a question",
                "--yesno", prompt,
            ]
        status, _ = run(argv, timeout=command_timeout)
        if status == 0:
            return "yes"
        if status in (1, 256):
            return "no"
        return None

    if program is DialogProgram.ZENITY:
        argv = [
            "zenity", "--entry",
            "--title", "An agent is asking a question",
            "--text", prompt,
            "--timeout", str(timeout),
        ]
    else:
        argv = [
            "kdialog", "--title", "An agent is asking a question",
            "--inputbox", prompt,
        ]
    status, output = run(argv, timeout=command_timeout)
    if status != 0:
        return None
    return output.strip() or None


def _ask_for_a_choice(
    prompt: str,
    choices: list[tuple[str, str]],
    *,
    program: DialogProgram,
    run: CommandRunner,
    timeout: int,
    command_timeout: float,
) -> str | None:
    """
    Offer a list and return the chosen label, or None.

    zenity's list wants a column name and then one row per item. kdialog's
    menu wants tag and label pairs, and returns the tag, so the label is used
    as its own tag to keep both returning the same thing.
    """
    if program is DialogProgram.ZENITY:
        argv = [
            "zenity", "--list",
            "--title", "An agent is asking a question",
            "--text", prompt,
            "--column", "Answer",
            "--ok-label", "Send", "--cancel-label", "Skip",
            "--timeout", str(timeout),
        ]
        argv += [label for _, label in choices]
    else:
        argv = [
            "kdialog", "--title", "An agent is asking a question",
            "--menu", prompt,
        ]
        for _, label in choices:
            argv += [label, label]

    status, output = run(argv, timeout=command_timeout)
    if status != 0:
        return None
    answer = output.strip()
    return answer or None
