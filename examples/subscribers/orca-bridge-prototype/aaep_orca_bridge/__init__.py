# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
AAEP Orca bridge.

A Linux bridge that subscribes to an AAEP producer and speaks its events
through Speech Dispatcher, which is where Orca's own speech comes from.

That choice is the whole design. Orca has no third-party plugin mechanism
worth building against, and a bridge that ran its own speech engine would
talk over Orca in a second voice. A second Speech Dispatcher client is a
supported arrangement, so this bridge's announcements come out in the user's
voice, through their output module, at their volume, and they queue against
Orca's speech rather than colliding with it.

What that gives, and what it costs:

  Speech Dispatcher's five priorities carry real queue behaviour, which is a
  better fit for AAEP urgency than anything this bridge could invent. An
  error or a question the agent is waiting on becomes `important`, which is
  never discarded; progress becomes `progress`, where intermediate messages
  may be skipped and the last is always spoken.

  Its rate is a number from -100 to 100, relative to whatever the user's
  output module calls normal, while AAEP's `pace_wpm` is absolute. The
  conversion in announcer.py goes through an assumed baseline and says so. A
  user who has set their own rate never reaches it: §3.4.5 says their setting
  wins.

Public API
    from aaep_orca_bridge import (
        OrcaAnnouncer,        # Speech, through Speech Dispatcher
        OrcaEventHandler,     # Event to announcement and priority
        Configuration,        # User preferences
        Priority,             # Speech Dispatcher's five priorities
    )

Command line
    aaep-orca-bridge --endpoint http://localhost:8080

See README.md for the Linux specifics and for what has been tested by hand.
"""

from __future__ import annotations

__version__ = "1.1.1"
__author__ = "Abdulrafiu Izuafa"
__email__ = "Abdulrafiu@izusoft.tech"
__license__ = "MIT"
__aaep_spec_version__ = "1.1.0"


from aaep_orca_bridge.announcer import (
    MockAnnouncer,
    OrcaAnnouncer,
    Priority,
    SpeechPath,
    wpm_to_dispatcher_rate,
)
from aaep_orca_bridge.handler import (
    Configuration,
    OrcaEventHandler,
)

__all__ = [
    "__version__",
    "__author__",
    "__email__",
    "__license__",
    "__aaep_spec_version__",
    "Configuration",
    "MockAnnouncer",
    "OrcaAnnouncer",
    "OrcaEventHandler",
    "Priority",
    "SpeechPath",
    "wpm_to_dispatcher_rate",
]
