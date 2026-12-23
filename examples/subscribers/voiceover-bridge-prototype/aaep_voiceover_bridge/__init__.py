# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
AAEP VoiceOver bridge.

A macOS bridge that subscribes to an AAEP producer and speaks its events
through VoiceOver. VoiceOver has no add-on mechanism, so this is a separate
process that sends text to VoiceOver's own scripting interface, the way the
Narrator bridge is a separate process on Windows.

What it can and cannot do is decided by that interface rather than by this
code, and both are worth knowing before installing it:

  It speaks in the user's voice, at the user's rate, through the user's
  output device, and it queues behind what VoiceOver is already saying.

  It needs "Allow VoiceOver to be controlled with AppleScript", which is off
  by default, in VoiceOver Utility under General. Without it the bridge falls
  back to `say`, which is plain text to speech in a system voice, and says so
  when it starts.

  It cannot carry a speech rate, so a producer's `pace_wpm` hint changes
  nothing on the VoiceOver path. Chapter 3 §3.4.5 asks for the user's own
  rate to win, so that is the behaviour the specification wants.

Public API
    from aaep_voiceover_bridge import (
        VoiceOverAnnouncer,        # Speech, through VoiceOver or say
        VoiceOverEventHandler,     # Event to announcement
        Configuration,             # User preferences
        SpeechPriority,            # Queue, interrupt, or log only
    )

Command line
    aaep-voiceover-bridge --endpoint http://localhost:8080

See README.md for the macOS specifics and for what has been tested by hand.
"""

from __future__ import annotations

__version__ = "1.1.0"
__author__ = "Abdulrafiu Izuafa"
__email__ = "Abdulrafiu@izusoft.tech"
__license__ = "MIT"
__aaep_spec_version__ = "1.1.0"


from aaep_voiceover_bridge.announcer import (
    MockAnnouncer,
    SpeechPath,
    VoiceOverAnnouncer,
)
from aaep_voiceover_bridge.handler import (
    Configuration,
    SpeechPriority,
    VoiceOverEventHandler,
)

__all__ = [
    "__version__",
    "__author__",
    "__email__",
    "__license__",
    "__aaep_spec_version__",
    "Configuration",
    "MockAnnouncer",
    "SpeechPath",
    "SpeechPriority",
    "VoiceOverAnnouncer",
    "VoiceOverEventHandler",
]
