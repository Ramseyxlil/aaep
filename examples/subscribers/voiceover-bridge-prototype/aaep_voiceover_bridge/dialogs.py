# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
dialogs.py: asking the user something, on macOS, accessibly.

When an agent stops to ask whether it may do something irreversible, the
question has to reach a person and the answer has to get back. On macOS the
accessible way to do that from a command-line tool is a native alert, raised
through osascript. VoiceOver reads a native alert without being asked to, the
buttons are reachable with the keyboard, and Escape cancels, which is what a
person expects of a dialog they did not open.

The alternative, a prompt in the terminal, is not equivalent. It only works if
the terminal has focus, VoiceOver does not announce it, and somebody whose
agent is running in the background will not hear the question at all. It is
here as a fallback for the cases where there is no osascript, and the bridge
says which one it is using.

Every function here takes the command runner as an argument. That is what
makes these testable: the tests pass a runner that returns a recorded
osascript reply, and nothing opens on anybody's screen.

The AppleScript in here is built with the text escaped, never interpolated
raw. Question text comes from a producer, which got it from a model. A double
quote in a question would otherwise end the string and leave the rest of the
sentence being read as AppleScript.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from typing import Callable, Protocol

logger = logging.getLogger("aaep_voiceover_bridge.dialogs")

#: Longest question text put into a dialog. A dialog longer than this is not
#: readable, and AppleScript's own limits are far above where usefulness ends.
MAX_DIALOG_CHARS = 1000

#: What osascript says when the user dismissed a dialog rather than answering.
USER_CANCELLED = "User canceled"


class CommandRunner(Protocol):
    """Runs a command and returns its exit status and combined output."""

    def __call__(self, argv: list[str], *, timeout: float) -> tuple[int, str]:
        """Run `argv`, returning (status, output)."""


def run_command(argv: list[str], *, timeout: float) -> tuple[int, str]:
    """The real runner. Takes a fixed argv and never a shell string."""
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
            argv, capture_output=True, text=True, timeout=timeout, check=False,
        )
    except FileNotFoundError:
        return 127, f"{argv[0]} is not installed"
    except subprocess.TimeoutExpired:
        return 124, f"{argv[0]} did not finish within {timeout}s"
    return completed.returncode, ((completed.stdout or "") + (completed.stderr or "")).strip()


def osascript_available() -> bool:
    """Whether osascript is on this machine."""
    return shutil.which("osascript") is not None


def as_applescript_string(text: str) -> str:
    """
    Render `text` as an AppleScript string literal.

    AppleScript has two escapes inside a double-quoted string, the backslash
    and the double quote, and no way to write a newline. A newline becomes a
    space rather than disappearing, so two sentences do not run together.
    """
    cleaned = text.replace("\\", "\\\\").replace('"', '\\"')
    cleaned = cleaned.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return f'"{cleaned}"'


def _gave_up(output: str) -> bool:
    """
    Whether a dialog timed out rather than being answered.

    osascript writes the field as `gave up:true`, and whitespace around the
    colon varies between macOS versions, so the comparison is made against a
    form with every space removed. Writing the needle with its spaces intact
    and the haystack without them, which is the obvious way to get this
    wrong, matches nothing and reads every timeout as an answer.
    """
    return "gaveup:true" in output.replace(" ", "").lower()


def _truncate(text: str) -> str:
    if len(text) <= MAX_DIALOG_CHARS:
        return text
    return text[:MAX_DIALOG_CHARS] + "..."


def confirm_through_dialog(
    action: str,
    consequence: str,
    timeout_seconds: int,
    *,
    run: CommandRunner = run_command,
) -> str:
    """
    Ask the user to approve an action. Returns "accept" or "reject".

    Reject is the default button and the answer to everything else: a dialog
    the user dismissed, a dialog that timed out, an osascript that failed. An
    action the producer called irreversible does not get done because nobody
    answered.

    The consequence is in the dialog text rather than in the title, because
    VoiceOver reads the text and a person deciding needs to hear what will
    happen before they hear the buttons.
    """
    prompt = _truncate(f"{action}\n\n{consequence}" if consequence else action)
    script = (
        f"display dialog {as_applescript_string(prompt)} "
        'buttons {"Reject", "Accept"} '
        'default button "Reject" '
        'with title "An agent is asking permission" '
        'with icon caution '
        f"giving up after {max(1, int(timeout_seconds))}"
    )
    # osascript's own timeout is a little longer than the dialog's, so the
    # dialog gets to time out and answer rather than being killed mid-answer.
    status, output = run(["osascript", "-e", script], timeout=max(2.0, timeout_seconds + 5))

    if status != 0:
        if USER_CANCELLED in output:
            logger.info("The user dismissed the confirmation dialog; rejecting.")
        else:
            logger.warning("The confirmation dialog failed: %s", output)
        return "reject"
    if _gave_up(output):
        logger.info("The confirmation dialog timed out; rejecting.")
        return "reject"
    if "button returned:Accept" in output:
        return "accept"
    return "reject"


def clarify_through_dialog(
    question: str,
    choices: list[tuple[str, str]],
    kinds: list[str],
    timeout_seconds: int,
    *,
    run: CommandRunner = run_command,
) -> str | None:
    """
    Ask the producer's question. Returns the answer, or None for no answer.

    Three dialogs, because three shapes of question reach this:

      Choices become a list the user picks from, which is the one shape
      AppleScript gets right: `choose from list` is keyboard-navigable and
      VoiceOver reads the items.

      A yes or no question becomes two buttons, which is faster to answer
      than typing and leaves no room for an answer the producer cannot parse.

      Anything else becomes a text field.

    None means no answer, which is not a failure. The producer advertised a
    default_response and a timeout, and a user who dismisses the dialog is
    exercising that.
    """
    prompt = _truncate(question)
    timeout = max(1, int(timeout_seconds))
    command_timeout = max(2.0, timeout_seconds + 5)

    if choices:
        labels = ", ".join(as_applescript_string(label) for _, label in choices)
        script = (
            f"choose from list {{{labels}}} "
            f"with prompt {as_applescript_string(prompt)} "
            'with title "An agent is asking a question" '
            'OK button name "Send" cancel button name "Skip"'
        )
        status, output = run(["osascript", "-e", script], timeout=command_timeout)
        if status != 0:
            logger.warning("The clarification list failed: %s", output)
            return None
        answer = output.strip()
        if not answer or answer == "false":
            logger.info("The user skipped the clarification question.")
            return None
        # osascript returns the label. The producer wants the value.
        for value, label in choices:
            if label == answer:
                return value
        logger.warning(
            "The list returned %r, which is not one of the labels offered; "
            "sending no answer rather than guessing.", answer,
        )
        return None

    if "yes_no" in kinds:
        script = (
            f"display dialog {as_applescript_string(prompt)} "
            'buttons {"Skip", "No", "Yes"} '
            'default button "Yes" '
            'with title "An agent is asking a question" '
            f"giving up after {timeout}"
        )
        status, output = run(["osascript", "-e", script], timeout=command_timeout)
        if status != 0:
            if USER_CANCELLED not in output:
                logger.warning("The yes or no dialog failed: %s", output)
            return None
        if _gave_up(output):
            return None
        if "button returned:Yes" in output:
            return "yes"
        if "button returned:No" in output:
            return "no"
        return None

    script = (
        f"display dialog {as_applescript_string(prompt)} "
        'default answer "" '
        'buttons {"Skip", "Send"} default button "Send" '
        'with title "An agent is asking a question" '
        f"giving up after {timeout}"
    )
    status, output = run(["osascript", "-e", script], timeout=command_timeout)
    if status != 0:
        if USER_CANCELLED not in output:
            logger.warning("The clarification dialog failed: %s", output)
        return None
    if _gave_up(output):
        return None
    if "button returned:Skip" in output:
        return None
    return _text_returned(output)


def _text_returned(output: str) -> str | None:
    """
    The `text returned` field of an osascript dialog reply.

    osascript prints an AppleScript record as comma-separated `key:value`
    pairs, in the order the dialog produced them, so the answer can have
    fields on either side of it:

        button returned:Send, text returned:hello, gave up:false

    The answer itself can contain a comma, which is why this cuts at the
    field names it knows rather than splitting on commas. An answer that
    happens to contain one of those field names is cut short, which loses the
    tail of a typed answer and is still better than sending AppleScript's
    bookkeeping to the producer as part of it.
    """
    marker = "text returned:"
    if marker not in output:
        return None
    answer = output.split(marker, 1)[1]
    for following in (", gave up:", ", button returned:"):
        if following in answer:
            answer = answer.rsplit(following, 1)[0]
    return answer.strip() or None
