# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
announcer.py: getting text spoken on Linux, the way Orca does it.

Orca does not speak. Speech Dispatcher speaks, and Orca is one of the clients
that asks it to. That is the whole reason this bridge exists in the shape it
does: a second client asking the same server is a supported arrangement, so
text from this bridge comes out of the same voice, through the same output
module, at the same volume as everything Orca says, without Orca having to
know about it.

The alternative shapes are both worse. Driving Orca itself would mean an Orca
plugin, which means living inside Orca's release cycle and its Python. Running
a separate engine means a second voice talking over the first.

Three paths, in the order they are tried:

**The speechd module.** Speech Dispatcher's own Python client, installed with
it on most distributions as python3-speechd. It keeps one connection open,
which is what makes priorities and cancellation work: a client that reconnects
per message cannot cancel what it said a moment ago.

**spd-say.** The command-line client, in the same package. One process per
announcement, which is fine for a bridge that speaks every few seconds, and
it cannot cancel its own earlier speech by priority the way an open connection
can. Used when the module is missing.

**Nothing.** A recorder, for the tests and for `--dry-run`.

Priorities are Speech Dispatcher's own, and they fit AAEP urgency better than
anything this bridge could invent. The parts of SSIP's definitions that the
mapping in handler.py relies on:

  `important` is never discarded. It is spoken even when a lot is queued.
  `message` sits above text and below important.
  `text` is the default.
  `notification` is dropped when anything else is speaking.
  `progress` is for a series where intermediate messages may be skipped and
  the last one is always spoken, which is what a progress event is.

The rate is where this gets approximate, and the module docstring is the
honest place to say so. Speech Dispatcher's rate is a number from -100 to
100, relative to whatever the user's output module calls normal. AAEP's
`pace_wpm` is absolute. There is no exact conversion, because normal is
different for espeak-ng, for Festival and for every voice inside them, so
this module converts through an assumed baseline and says it is assuming.
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from dataclasses import dataclass
from enum import Enum
from typing import Any

logger = logging.getLogger("aaep_orca_bridge.announcer")

#: Longest text sent in one announcement. A producer that sends more has a
#: bug, and nobody wants to sit through it either.
MAX_SPOKEN_CHARS = 4000

#: How long to wait for spd-say before giving up on it.
SPEECH_TIMEOUT_SECONDS = 10.0

#: Words per minute that Speech Dispatcher's rate 0 is taken to mean.
#:
#: espeak-ng, the default output module nearly everywhere, speaks at about
#: 175 words per minute at its own default of 175 and maps Speech Dispatcher's
#: -100..100 onto roughly 80..450. Rate 0 is therefore around here. The number
#: is a baseline for converting a hint, not a measurement of anybody's
#: machine, and a user who has set their own rate never reaches this code.
ASSUMED_BASELINE_WPM = 175

#: The words per minute each end of Speech Dispatcher's rate scale is taken
#: to mean, with the same caveat.
ASSUMED_SLOWEST_WPM = 80
ASSUMED_FASTEST_WPM = 450


class SpeechPath(Enum):
    """Which route to Speech Dispatcher this announcer is using."""

    SPEECHD = "speechd"
    SPD_SAY = "spd-say"
    MOCK = "mock"


class Priority(Enum):
    """Speech Dispatcher's priorities, by their own names."""

    IMPORTANT = "important"
    MESSAGE = "message"
    TEXT = "text"
    NOTIFICATION = "notification"
    PROGRESS = "progress"


@dataclass
class SpokenText:
    """One thing the announcer was asked to say."""

    text: str
    priority: Priority
    rate: int | None
    rate_wpm: int | None
    path: SpeechPath


def wpm_to_dispatcher_rate(wpm: int) -> int:
    """
    Convert words per minute to Speech Dispatcher's -100..100 rate.

    Linear in each direction from the assumed baseline, which is the most a
    conversion can honestly claim: the real curve belongs to the output module
    and this bridge cannot see it. A value outside the assumed range clamps to
    the end of the scale rather than overshooting it.

    The error this can make is a rate somewhat off the hint, on a hint the
    specification calls a recommendation. The error it must not make is losing
    the text, so nothing here can fail.
    """
    if wpm <= ASSUMED_SLOWEST_WPM:
        return -100
    if wpm >= ASSUMED_FASTEST_WPM:
        return 100
    if wpm == ASSUMED_BASELINE_WPM:
        return 0
    if wpm < ASSUMED_BASELINE_WPM:
        span = ASSUMED_BASELINE_WPM - ASSUMED_SLOWEST_WPM
        return round(-100 * (ASSUMED_BASELINE_WPM - wpm) / span)
    span = ASSUMED_FASTEST_WPM - ASSUMED_BASELINE_WPM
    return round(100 * (wpm - ASSUMED_BASELINE_WPM) / span)


def _import_speechd() -> Any | None:
    """The speechd module, or None if it is not installed."""
    try:
        import speechd  # type: ignore[import-not-found]
    except ImportError:
        return None
    return speechd


class OrcaAnnouncer:
    """
    Speaks through Speech Dispatcher, which is where Orca's speech comes from.

    The path is chosen once, when the bridge starts, and reported, so a
    session is not half one voice and half another.
    """

    def __init__(
        self,
        *,
        path: SpeechPath | None = None,
        client_name: str = "aaep-bridge",
    ) -> None:
        self.client_name = client_name
        self._client: Any | None = None
        self.path = path if path is not None else self._detect_path()
        #: Every announcement, for --dry-run and for the tests.
        self.spoken: list[SpokenText] = []
        if self.path is SpeechPath.SPEECHD:
            self._open_connection()

    @staticmethod
    def _detect_path() -> SpeechPath:
        if _import_speechd() is not None:
            return SpeechPath.SPEECHD
        if shutil.which("spd-say"):
            logger.info(
                "The speechd module is not installed, so announcements will "
                "go through spd-say. They will use your Speech Dispatcher "
                "voice, and this bridge will not be able to cancel its own "
                "earlier speech. Installing python3-speechd changes both."
            )
            return SpeechPath.SPD_SAY
        logger.warning(
            "Speech Dispatcher is not reachable: neither the speechd module "
            "nor spd-say is installed. Announcements will be recorded, not "
            "spoken. On Debian and Ubuntu, apt install speech-dispatcher "
            "python3-speechd."
        )
        return SpeechPath.MOCK

    def _open_connection(self) -> None:
        """
        Open the Speech Dispatcher connection.

        A failure here drops to spd-say rather than to silence. Speech
        Dispatcher not running is the usual cause, and it starts on demand for
        the command-line client on most setups.
        """
        speechd = _import_speechd()
        if speechd is None:
            self.path = SpeechPath.MOCK
            return
        try:
            self._client = speechd.SSIPClient(self.client_name)
        except Exception as exc:
            logger.warning(
                "Could not connect to Speech Dispatcher (%s). Falling back to "
                "spd-say.", exc,
            )
            self._client = None
            self.path = (
                SpeechPath.SPD_SAY if shutil.which("spd-say") else SpeechPath.MOCK
            )

    @property
    def honours_rate(self) -> bool:
        """Whether this path can act on a rate hint. Both real ones can."""
        return True

    @property
    def can_cancel(self) -> bool:
        """
        Whether this path can stop its own earlier speech.

        Only the open connection can. spd-say starts a process per message
        and has no handle on the ones before it, so an urgent announcement on
        that path waits its turn rather than cutting in.
        """
        return self.path is SpeechPath.SPEECHD

    def announce(
        self,
        text: str,
        *,
        priority: Priority = Priority.TEXT,
        rate_wpm: int | None = None,
        cancel_first: bool = False,
    ) -> bool:
        """
        Say `text`. Returns whether it reached a speech path.

        `cancel_first` asks for what is currently being said to stop. It is
        for the events where the agent has stopped and is waiting on a
        person, where hearing the question late is worse than losing the
        sentence before it.
        """
        if not text or not text.strip():
            return False
        if len(text) > MAX_SPOKEN_CHARS:
            logger.warning(
                "Truncating an announcement of %d characters to %d.",
                len(text), MAX_SPOKEN_CHARS,
            )
            text = text[:MAX_SPOKEN_CHARS]

        rate = wpm_to_dispatcher_rate(rate_wpm) if rate_wpm is not None else None
        self.spoken.append(SpokenText(
            text=text,
            priority=priority,
            rate=rate,
            rate_wpm=rate_wpm,
            path=self.path,
        ))

        if self.path is SpeechPath.MOCK:
            return True
        if self.path is SpeechPath.SPEECHD:
            return self._speak_through_module(
                text, priority=priority, rate=rate, cancel_first=cancel_first,
            )
        return self._speak_through_command(text, priority=priority, rate=rate)

    def _speak_through_module(
        self, text: str, *, priority: Priority, rate: int | None, cancel_first: bool,
    ) -> bool:
        client = self._client
        if client is None:
            return False
        try:
            if cancel_first and self.can_cancel:
                client.cancel()
            client.set_priority(priority.value)
            if rate is not None:
                client.set_rate(rate)
            client.speak(text)
        except Exception as exc:
            logger.warning("Speech Dispatcher did not speak: %s", exc)
            return False
        return True

    def _speak_through_command(
        self, text: str, *, priority: Priority, rate: int | None,
    ) -> bool:
        argv = ["spd-say", "-P", priority.value]
        if rate is not None:
            argv += ["-r", str(rate)]
        # -- so a text starting with a dash is text and not a flag.
        argv += ["--", text]
        try:
            completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
                argv,
                capture_output=True,
                text=True,
                timeout=SPEECH_TIMEOUT_SECONDS,
                check=False,
            )
        except FileNotFoundError:
            logger.warning("spd-say is not installed after all.")
            return False
        except subprocess.TimeoutExpired:
            logger.warning("spd-say did not finish within %ss.", SPEECH_TIMEOUT_SECONDS)
            return False
        if completed.returncode != 0:
            logger.warning(
                "spd-say exited %d: %s",
                completed.returncode, (completed.stderr or "").strip(),
            )
            return False
        return True

    def stop(self) -> None:
        """Stop this bridge's speech and close the connection."""
        if self.path is SpeechPath.SPEECHD and self._client is not None:
            try:
                self._client.cancel()
                self._client.close()
            except Exception as exc:
                logger.debug("Closing the Speech Dispatcher connection: %s", exc)
            finally:
                self._client = None
        elif self.path is SpeechPath.SPD_SAY:
            try:
                subprocess.run(  # noqa: S603 - fixed argv, no shell
                    ["spd-say", "-C"],
                    capture_output=True, timeout=2.0, check=False,
                )
            except (FileNotFoundError, subprocess.TimeoutExpired):
                # Stopping speech on the way out is best effort. The bridge is
                # shutting down, and a spd-say that is missing or hung is not
                # something to report to somebody who has already left.
                pass

    def describe(self) -> str:
        """One line naming the path in use, for the bridge's startup output."""
        if self.path is SpeechPath.SPEECHD:
            return (
                "speaking through Speech Dispatcher, the same server Orca "
                "uses, over an open connection"
            )
        if self.path is SpeechPath.SPD_SAY:
            return (
                "speaking through spd-say, the same server Orca uses, one "
                "process per announcement"
            )
        return "not speaking; announcements are recorded only"


class MockAnnouncer(OrcaAnnouncer):
    """
    An announcer that speaks nowhere and remembers everything.

    What the tests use, and what `--dry-run` uses, so the bridge's decisions
    can be watched on a machine with no screen reader and no speech server.
    """

    def __init__(self, *, can_cancel: bool = True) -> None:
        super().__init__(path=SpeechPath.MOCK)
        self._can_cancel = can_cancel

    @property
    def can_cancel(self) -> bool:
        return self._can_cancel
