# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
announcer.py: getting text to VoiceOver on macOS.

There is no public API for making VoiceOver speak text that came from another
process. What there is, in order of how close it gets to the real thing:

**VoiceOver's own scripting interface.** VoiceOver ships an AppleScript
dictionary with an `output` command. Text sent that way is spoken by
VoiceOver, in the user's voice, at the rate the user set, through whatever
output device they chose, and it queues behind what VoiceOver is already
saying rather than talking over it. This is the path this bridge wants.

It is off by default. The user turns it on in VoiceOver Utility, under
General, with "Allow VoiceOver to be controlled with AppleScript". The bridge
reports whether it is on rather than guessing, because the difference is
audible: without it, nothing is spoken and nothing says why.

**The `say` command.** Plain text to speech, not VoiceOver. It uses a system
voice, not the user's VoiceOver voice, and it talks over VoiceOver rather
than queueing behind it. It is here because a bridge that says nothing is
worse than a bridge that says something in the wrong voice, and because it is
the only path that works when VoiceOver is not running at all. It is never
chosen silently: the bridge says which one it is using when it starts.

`say` does take a rate in words per minute, which VoiceOver's `output` does
not. That inverts the usual expectation: the better path cannot honour
`pace_wpm` and the fallback can. Chapter 3 §3.4.5 allows exactly this, since
the hint is a recommendation a subscriber may ignore, and the VoiceOver path
ignoring it is the user's own rate winning, which is what §3.4.5 asks for.

**Nothing.** A mock announcer that records what it was asked to say. The
tests use it, and so does `--dry-run`, which is the only way to watch this
bridge's decisions on a machine with no screen reader.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

logger = logging.getLogger("aaep_voiceover_bridge.announcer")

#: Longest text passed to a speech path in one call. A producer that sends
#: more than this has a bug, and a screen reader user does not want to sit
#: through it either.
MAX_SPOKEN_CHARS = 4000

#: How long to wait for a speech command before giving up on it. VoiceOver's
#: `output` returns as soon as the text is queued, so this is generous.
SPEECH_TIMEOUT_SECONDS = 10.0

#: The rate `say` uses when the bridge has no reason to ask for another. The
#: macOS default is around 175 words per minute for most system voices.
DEFAULT_SAY_RATE_WPM = 175


class SpeechPath(Enum):
    """Which route to speech this announcer is using."""

    VOICEOVER = "voiceover"
    SAY = "say"
    MOCK = "mock"


@dataclass
class SpokenText:
    """One thing the announcer was asked to say."""

    text: str
    interrupt: bool
    rate_wpm: int | None
    path: SpeechPath


def _run(argv: list[str], *, timeout: float = SPEECH_TIMEOUT_SECONDS) -> tuple[int, str]:
    """
    Run a command and return its exit status and combined output.

    Speech is best effort. A failure is reported to the caller, which decides
    whether to fall back, and never raised at a handler that is in the middle
    of announcing something.
    """
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        return 127, f"{argv[0]} is not installed"
    except subprocess.TimeoutExpired:
        return 124, f"{argv[0]} did not finish within {timeout}s"
    output = (completed.stdout or "") + (completed.stderr or "")
    return completed.returncode, output.strip()


def _applescript(script: str) -> tuple[int, str]:
    """Run one AppleScript statement through osascript."""
    return _run(["osascript", "-e", script])


def voiceover_is_running() -> bool:
    """
    Whether VoiceOver is running.

    Asked of System Events rather than of VoiceOver itself, because asking
    VoiceOver anything starts it, and starting a screen reader because a
    bridge wanted to know whether one was running would be its own bug.
    """
    status, output = _applescript(
        'tell application "System Events" to '
        '(name of processes) contains "VoiceOver"'
    )
    if status != 0:
        logger.debug("Could not ask System Events about VoiceOver: %s", output)
        return False
    return output.strip().lower() == "true"


def voiceover_accepts_applescript() -> bool:
    """
    Whether VoiceOver will accept an `output` command.

    The only honest way to find out is to send one. A VoiceOver with
    AppleScript control turned off answers with error -1728 or a permission
    error, which is the difference this returns.
    """
    if not voiceover_is_running():
        return False
    status, output = _applescript('tell application "VoiceOver" to output ""')
    if status == 0:
        return True
    logger.debug("VoiceOver refused an output command: %s", output)
    return False


class VoiceOverAnnouncer:
    """
    Speaks through VoiceOver when it can, and through `say` when it cannot.

    The path is chosen once, when the bridge starts, and reported. Choosing
    per announcement would mean a session where some events are in the user's
    VoiceOver voice and some are not, which is harder to follow than either
    one on its own.
    """

    def __init__(
        self,
        *,
        path: SpeechPath | None = None,
        say_voice: str | None = None,
    ) -> None:
        self.say_voice = say_voice
        self.path = path if path is not None else self._detect_path()
        #: Every announcement, for --dry-run and for the tests.
        self.spoken: list[SpokenText] = []

    @staticmethod
    def _detect_path() -> SpeechPath:
        if sys.platform != "darwin":
            logger.warning(
                "Not running on macOS, so neither VoiceOver nor say is "
                "available. Announcements will be recorded, not spoken."
            )
            return SpeechPath.MOCK
        if voiceover_accepts_applescript():
            return SpeechPath.VOICEOVER
        if shutil.which("say"):
            logger.warning(
                "VoiceOver is not accepting AppleScript, so announcements "
                "will go through say instead. They will use a system voice "
                "rather than your VoiceOver voice, and they will talk over "
                "VoiceOver rather than waiting for it. To change that, turn "
                "on 'Allow VoiceOver to be controlled with AppleScript' in "
                "VoiceOver Utility, under General."
            )
            return SpeechPath.SAY
        logger.warning(
            "Neither VoiceOver nor say is available. Announcements will be "
            "recorded, not spoken."
        )
        return SpeechPath.MOCK

    @property
    def honours_rate(self) -> bool:
        """
        Whether this path can act on a `pace_wpm` hint.

        VoiceOver's `output` carries no rate, so the VoiceOver path cannot,
        and the user's own rate governs every announcement. That is what
        §3.4.5 asks for anyway.
        """
        return self.path in (SpeechPath.SAY, SpeechPath.MOCK)

    def announce(
        self,
        text: str,
        *,
        interrupt: bool = False,
        rate_wpm: int | None = None,
    ) -> bool:
        """
        Say `text`. Returns whether it reached a speech path.

        `interrupt` asks for the current speech to be cut off, which only
        VoiceOver can do: it is the only path that owns the queue the text is
        going into. On the `say` path an interrupt stops any speech this
        bridge started, not VoiceOver's.
        """
        if not text or not text.strip():
            return False
        if len(text) > MAX_SPOKEN_CHARS:
            logger.warning(
                "Truncating an announcement of %d characters to %d.",
                len(text), MAX_SPOKEN_CHARS,
            )
            text = text[:MAX_SPOKEN_CHARS]

        self.spoken.append(SpokenText(
            text=text,
            interrupt=interrupt,
            rate_wpm=rate_wpm if self.honours_rate else None,
            path=self.path,
        ))

        if self.path is SpeechPath.MOCK:
            return True
        if self.path is SpeechPath.VOICEOVER:
            return self._speak_through_voiceover(text, interrupt=interrupt)
        return self._speak_through_say(text, rate_wpm=rate_wpm, interrupt=interrupt)

    def _speak_through_voiceover(self, text: str, *, interrupt: bool) -> bool:
        if interrupt:
            # Stopping first is the closest VoiceOver's scripting interface
            # gets to an assertive live region.
            status, output = _applescript('tell application "VoiceOver" to stop speaking')
            if status != 0:
                logger.debug("VoiceOver would not stop speaking: %s", output)
        status, output = _applescript(
            f'tell application "VoiceOver" to output {_as_applescript_string(text)}'
        )
        if status != 0:
            logger.warning("VoiceOver did not speak an announcement: %s", output)
            return False
        return True

    def _speak_through_say(
        self, text: str, *, rate_wpm: int | None, interrupt: bool,
    ) -> bool:
        if interrupt:
            # say has no interrupt, so the bridge stops its own speech. Any
            # other process's say is left alone.
            _run(["killall", "say"], timeout=2.0)
        argv = ["say", "-r", str(rate_wpm or DEFAULT_SAY_RATE_WPM)]
        if self.say_voice:
            argv += ["-v", self.say_voice]
        argv += ["--", text]
        status, output = _run(argv)
        if status != 0:
            logger.warning("say did not speak an announcement: %s", output)
            return False
        return True

    def stop(self) -> None:
        """Stop whatever this bridge is currently having said."""
        if self.path is SpeechPath.VOICEOVER:
            _applescript('tell application "VoiceOver" to stop speaking')
        elif self.path is SpeechPath.SAY:
            _run(["killall", "say"], timeout=2.0)

    def describe(self) -> str:
        """One line naming the path in use, for the bridge's startup output."""
        if self.path is SpeechPath.VOICEOVER:
            return "speaking through VoiceOver (your voice and rate)"
        if self.path is SpeechPath.SAY:
            return "speaking through say (a system voice, not VoiceOver's)"
        return "not speaking; announcements are recorded only"


def _as_applescript_string(text: str) -> str:
    """
    Render `text` as an AppleScript string literal.

    AppleScript has two escapes inside a double-quoted string, the backslash
    and the double quote, and no way to write a newline. A newline is replaced
    with a space rather than dropped, so two sentences do not run together.

    This matters more than it looks. Event text comes from a producer, which
    got it from a model, which got it from somewhere else. A quote in it would
    otherwise end the string and leave the rest of the sentence being read as
    AppleScript.
    """
    cleaned = text.replace("\\", "\\\\").replace('"', '\\"')
    cleaned = cleaned.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return f'"{cleaned}"'


class MockAnnouncer(VoiceOverAnnouncer):
    """
    An announcer that speaks nowhere and remembers everything.

    What the tests use, and what `--dry-run` uses, so the bridge's decisions
    can be watched on a machine with no screen reader.
    """

    def __init__(self, *, honours_rate: bool = True) -> None:
        super().__init__(path=SpeechPath.MOCK)
        self._honours_rate = honours_rate

    @property
    def honours_rate(self) -> bool:
        return self._honours_rate
