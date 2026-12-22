# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Rendering untrusted text for a log line or a terminal.

aaep-replay serves a recorded stream and logs the Origin of a request it
refuses, which the sender chooses. aaep-capture prints the reason a capture
stopped, which can carry text the producer sent. Neither value should be able
to write a line of its own.

The same helper exists in `aaep_minimal_producer.http_safety`. It is repeated
here rather than imported because `aaep-tools` does not depend on the producer
and should not start to: the tools are meant to work against any producer,
including one that has never heard of this repository.
"""

from __future__ import annotations

#: Longest an untrusted value is allowed to be in one log line. Anything
#: longer is either a mistake or an attempt to push other lines out of view.
MAX_LOGGED_CHARS = 128


def _escape(char: str) -> str:
    """Leave a printable character alone; name an unprintable one."""
    if char.isprintable():
        return char
    point = ord(char)
    # Python's own widths, so a byte renders as two hex digits and a
    # codepoint above it as four or eight, and the two cannot be confused.
    if point <= 0xFF:
        return f"\\x{point:02x}"
    if point <= 0xFFFF:
        return f"\\u{point:04x}"
    return f"\\U{point:08x}"


def safe_for_log(value: str | None, *, limit: int = MAX_LOGGED_CHARS) -> str:
    """
    Render an untrusted value so it cannot forge a log line.

    A value carrying a newline writes a second line into the log, and a
    reader, a log shipper or an alert rule has no way to tell it from a line
    the tool wrote. Carriage returns, newlines, bidirectional overrides and
    the other unprintable characters are replaced, and the result is
    truncated, before it is written.
    """
    if value is None:
        return "<none>"
    cleaned = "".join(_escape(char) for char in value)
    if len(cleaned) > limit:
        cleaned = cleaned[:limit] + f"... ({len(value)} characters)"
    return cleaned
