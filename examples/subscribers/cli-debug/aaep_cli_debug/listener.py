# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
listener.py: the SSE consumer, event formatter, and reply sender for the
CLI debug subscriber.

Layered design so this file doubles as a starting point for real subscribers
  1. SSE consumption (listen): replace nothing; this layer
                                                stays the same in any subscriber
  2. Event rendering (format_event): replace this with your AT's
                                                speech engine
  3. User reply (prompt_for_reply): replace this with your AT's
                                                user-input mechanism
  4. Reply transport (send_reply): stays the same; AAEP replies
                                                always go via POST /messages

The CLI in aaep_cli_debug.main wires these together.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, TextIO

from aaep_cli_debug.inbound import (
    MAX_EVENT_BYTES,
    EventTooLarge,
    check_event,
    check_payload_size,
)

#: Characters the SSE buffer may hold before the next message boundary. An SSE
#: message ends at a blank line, and a producer that never sends one grows the
#: buffer until the process dies. Four times the single-event limit, so a
#: producer sending events at the maximum size and a little framing still fits
#: comfortably.
MAX_BUFFERED_CHARS = MAX_EVENT_BYTES * 4

# Imported here so the type annotations below resolve and so the common case
# costs nothing, but a failure is held rather than acted on.
#
# This used to call sys.exit(2) on ImportError, which ends whatever imported
# the module. A library may not do that. It took down the fuzzing build, where
# importing aaep_cli_debug.inbound, a module with no dependencies at all, ran
# this line because importing any part of the package does.
#
# Now the absence is recorded and reported by the first function that needs
# httpx, with the same message a person saw before.
try:
    import httpx
except ImportError as exc:  # pragma: no cover - exercised by the absence
    httpx = None  # type: ignore[assignment]
    _HTTPX_IMPORT_ERROR: ImportError | None = exc
else:
    _HTTPX_IMPORT_ERROR = None


def _require_httpx() -> None:
    """Raise with an actionable message if httpx is not installed."""
    if httpx is None:
        raise ImportError(
            "httpx is required by the AAEP CLI debug subscriber. "
            "Install it with: pip install httpx"
        ) from _HTTPX_IMPORT_ERROR


# === Terminal color support ===

# ANSI escape codes; disabled if NO_COLOR is set or output isn't a TTY.
_USE_COLOR = sys.stdout.isatty() and "NO_COLOR" not in os.environ

_RED = "\033[31m" if _USE_COLOR else ""
_YELLOW = "\033[33m" if _USE_COLOR else ""
_CYAN = "\033[36m" if _USE_COLOR else ""
_GRAY = "\033[90m" if _USE_COLOR else ""
_BOLD = "\033[1m" if _USE_COLOR else ""
_RESET = "\033[0m" if _USE_COLOR else ""


def disable_color() -> None:
    """Disable terminal colors globally for this process."""
    global _USE_COLOR, _RED, _YELLOW, _CYAN, _GRAY, _BOLD, _RESET
    _USE_COLOR = False
    _RED = _YELLOW = _CYAN = _GRAY = _BOLD = _RESET = ""


# === Event formatter ===

# Fields that we surface inline below an event's headline, in display order.
_DETAIL_FIELDS = {
    "aaep:agent.session.started": ["request_text", "requested_by", "tools_available"],
    "aaep:agent.session.completed": ["duration_ms", "tool_invocations_count"],
    "aaep:agent.session.errored": ["error_category", "error_message", "recoverable", "remediation_hint"],
    "aaep:agent.session.cancelled": ["cancelled_by", "cancellation_reason"],
    "aaep:agent.state.changed": ["from_state", "to_state"],
    "aaep:agent.progress.updated": ["progress_percent", "progress_message", "estimated_remaining_ms"],
    "aaep:agent.tool.invoked": ["tool", "risk_level", "irreversible", "args_summary"],
    "aaep:agent.tool.completed": ["tool", "status", "error_message"],
    "aaep:agent.output.streaming": ["position", "complete", "coalesce_hint"],
    "aaep:agent.awaiting.confirmation": [
        "action", "consequence", "risk_level", "irreversible",
        "default_decision", "timeout_seconds",
    ],
    "aaep:agent.awaiting.clarification": [
        "question", "options", "multi_select", "free_form_allowed",
    ],
    "aaep:agent.handoff.requested": ["reason", "handoff_target", "context_summary"],
}


def format_event(event: dict[str, Any], *, compact: bool = False) -> str:
    """
    Render an AAEP event for terminal display.

    Returns a multi-line string. The first line is the event headline
    (timestamp, type, summary). Subsequent indented lines show event-specific
    detail fields. In compact mode, returns a single JSON line.

    Replace this function with your AT's speech-engine integration to build
    a real subscriber.
    """
    if compact:
        return json.dumps(event, ensure_ascii=False)

    event_type = event.get("type", "<unknown>")
    summary = event.get("summary_normal", "")
    urgency = event.get("urgency", "normal")
    timestamp = event.get("timestamp", "")

    # Format timestamp as HH:MM:SS.mmm for readability
    try:
        dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        time_str = dt.strftime("%H:%M:%S") + f".{dt.microsecond // 1000:03d}"
    except (ValueError, AttributeError):
        time_str = timestamp[:12] if timestamp else "????????????"

    if urgency == "critical":
        marker = f"{_RED}!!{_RESET}"
        type_color = _RED + _BOLD
    else:
        marker = "  "
        type_color = _CYAN

    headline = (
        f"{marker} {_GRAY}[{time_str}]{_RESET} "
        f"{type_color}{event_type:38s}{_RESET}  {summary}"
    )

    lines = [headline]

    # The two hints added in 1.1.0 by ACP-0004, shown on every event type that
    # carries them rather than per type, because they are envelope fields and
    # a debug subscriber's job is to show what arrived. This is the tool an
    # implementer reaches for when their screen reader is not doing what they
    # expected, so a hint that was sent and not acted on has to be visible
    # here or there is nowhere to see it.
    hints = []
    if "pace_wpm" in event:
        hints.append(f"pace {event['pace_wpm']} wpm")
    if "cognitive_load" in event:
        hints.append(f"load {event['cognitive_load']}")
    if hints:
        lines.append(f"                  {_GRAY}hints:{_RESET} {', '.join(hints)}")

    # Add detail fields specific to this event type
    detail_keys = _DETAIL_FIELDS.get(event_type, [])
    for key in detail_keys:
        if key not in event:
            continue
        value = event[key]
        if value is None:
            continue
        if isinstance(value, list):
            value_str = ", ".join(str(v) for v in value)
        else:
            value_str = str(value)
        if len(value_str) > 120:
            value_str = value_str[:117] + "..."
        lines.append(f"                  {_GRAY}{key}:{_RESET} {value_str}")

    return "\n".join(lines)


# === Reply prompting (terminal user input) ===

def prompt_for_confirmation(event: dict[str, Any]) -> str:
    """
    Display a confirmation event and prompt the user for accept/reject.

    Replace this with your AT's user-input mechanism (voice command,
    switch input, etc.) in a real subscriber.
    """
    print(file=sys.stderr)
    print(f"{_BOLD}Accept this action?{_RESET} [y/N/?]: ", end="", file=sys.stderr, flush=True)
    while True:
        try:
            reply = input().strip().lower()
        except (EOFError, KeyboardInterrupt):
            print(file=sys.stderr)
            return "reject"
        if reply in ("y", "yes"):
            return "accept"
        if reply in ("n", "no", ""):
            return "reject"
        if reply == "?":
            print(json.dumps(event, indent=2, ensure_ascii=False), file=sys.stderr)
            print(f"{_BOLD}Accept this action?{_RESET} [y/N/?]: ",
                  end="", file=sys.stderr, flush=True)
            continue
        print(f"  Please answer y, n, or ? (default: n): ",
              end="", file=sys.stderr, flush=True)


def prompt_for_clarification(event: dict[str, Any]) -> Any:
    """
    Display a clarification event and prompt the user for a response.

    Replace this with your AT's user-input mechanism in a real subscriber.
    """
    print(file=sys.stderr)
    options = event.get("options") or []
    multi = event.get("multi_select", False)
    free_form = event.get("free_form_allowed", True)

    if options:
        for i, option in enumerate(options, start=1):
            print(f"  {i}. {option}", file=sys.stderr)
        if multi:
            print(f"{_BOLD}Select option(s) by number (comma-separated):{_RESET} ",
                  end="", file=sys.stderr, flush=True)
        else:
            print(f"{_BOLD}Select option (1-{len(options)}):{_RESET} ",
                  end="", file=sys.stderr, flush=True)

        try:
            reply = input().strip()
        except (EOFError, KeyboardInterrupt):
            print(file=sys.stderr)
            return None

        if multi:
            try:
                nums = [int(n.strip()) for n in reply.split(",") if n.strip()]
                return [options[n - 1] for n in nums if 1 <= n <= len(options)]
            except (ValueError, IndexError):
                return reply if free_form else None
        try:
            n = int(reply)
            if 1 <= n <= len(options):
                return options[n - 1]
        except ValueError:
            # Not a number, so not a choice by position. The answer goes back
            # as typed on the line below, which is what a free-form question
            # wanted anyway.
            pass
        return reply if free_form else None
    else:
        print(f"{_BOLD}Your response:{_RESET} ", end="", file=sys.stderr, flush=True)
        try:
            return input().strip()
        except (EOFError, KeyboardInterrupt):
            print(file=sys.stderr)
            return None


# === Reply transport ===

async def send_reply(
    *,
    endpoint: str,
    reply_token: str,
    message_type: str,
    payload: dict[str, Any],
    client: httpx.AsyncClient,
) -> bool:
    """POST a reply message to the producer's /messages endpoint."""
    url = endpoint.rstrip("/") + "/messages"
    body: dict[str, Any] = {
        "type": message_type,
        "reply_token": reply_token,
        # utcnow() returns a naive datetime and is deprecated. AAEP
        # timestamps are UTC with a Z suffix, which is what this produces.
        "timestamp": datetime.now(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z"),
        **payload,
    }
    try:
        response = await client.post(url, json=body, timeout=10.0)
        return response.status_code < 400
    except httpx.HTTPError as e:
        print(f"  {_YELLOW}(reply failed: {e}){_RESET}", file=sys.stderr)
        return False


# === SSE consumer ===

async def listen(
    endpoint: str,
    *,
    on_event: Callable[[dict[str, Any]], Awaitable[None] | None] | None = None,
    save_stream: TextIO | None = None,
    validate_events: bool = False,
    cancel_event: asyncio.Event | None = None,
) -> tuple[int, str]:
    """
    Connect to an AAEP producer's /events SSE endpoint and stream events.

    For each event:
        1. Optionally save to the JSONL file
        2. Optionally validate against AAEP schemas
        3. Call the on_event callback

    Returns (events_consumed, stop_reason).
    """
    _require_httpx()

    events_url = endpoint.rstrip("/") + "/events"
    events_consumed = 0
    stop_reason = "completed"
    validator = _make_validator() if validate_events else None

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(None, connect=10.0)) as client:
            async with client.stream(
                "GET",
                events_url,
                headers={"Accept": "text/event-stream"},
            ) as response:
                response.raise_for_status()

                buffer = ""
                async for chunk in response.aiter_text():
                    if cancel_event is not None and cancel_event.is_set():
                        stop_reason = "interrupted"
                        break
                    buffer += chunk

                    # An SSE message ends at a blank line. A producer that
                    # never sends one grows this buffer until the process
                    # dies, so the buffer is bounded whether or not the
                    # message ever arrives.
                    if len(buffer) > MAX_BUFFERED_CHARS:
                        print(
                            f"  {_YELLOW}(producer sent "
                            f"{len(buffer)} characters with no message "
                            f"boundary; disconnecting){_RESET}",
                            file=sys.stderr,
                        )
                        return events_consumed, "oversized_message"

                    while "\n\n" in buffer:
                        message, buffer = buffer.split("\n\n", 1)
                        event = _parse_sse_message(message)
                        if event is None:
                            continue

                        # Checked before anything is done with it, including
                        # before it is written to the capture file. A
                        # structural failure here is a producer bug or an
                        # attempt at one, and either way the event does not
                        # get presented to the user.
                        structural = check_event(event)
                        if structural is not None:
                            print(
                                f"  {_YELLOW}(discarded an event: "
                                f"{structural}){_RESET}",
                                file=sys.stderr,
                            )
                            continue

                        if save_stream is not None:
                            save_stream.write(json.dumps(event, ensure_ascii=False) + "\n")
                            save_stream.flush()

                        if validator is not None:
                            error = validator(event)
                            if error is not None:
                                print(
                                    f"  {_YELLOW}(validation error: {error}){_RESET}",
                                    file=sys.stderr,
                                )

                        events_consumed += 1

                        if on_event is not None:
                            result = on_event(event)
                            if asyncio.iscoroutine(result):
                                await result

    except httpx.ConnectError as e:
        return events_consumed, f"connection_error: {e}"
    except httpx.HTTPStatusError as e:
        return events_consumed, f"http_{e.response.status_code}"
    except asyncio.CancelledError:
        # No assignment here: a bare raise leaves with the frame, so nothing
        # would read it. The caller sees CancelledError, not a stop reason.
        raise

    return events_consumed, stop_reason


def _parse_sse_message(message: str) -> dict[str, Any] | None:
    """
    Extract the data field from an SSE message and parse it as JSON.

    Returns None for anything that is not a JSON object, including a payload
    past the size limit, which is refused without being parsed.
    """
    data_parts: list[str] = []
    for line in message.split("\n"):
        if line.startswith("data:"):
            data_parts.append(line[5:].lstrip())
        elif line.startswith(":"):
            continue
    if not data_parts:
        return None

    payload = "\n".join(data_parts)
    try:
        check_payload_size(payload)
    except EventTooLarge as exc:
        print(f"  {_YELLOW}(discarded an event: {exc}){_RESET}", file=sys.stderr)
        return None

    try:
        result = json.loads(payload)
        return result if isinstance(result, dict) else None
    except json.JSONDecodeError:
        return None


def _make_validator() -> Callable[[dict[str, Any]], str | None] | None:
    """Lazily import jsonschema; returns None if it's not installed."""
    try:
        from aaep_tools.validate import validate_event as aaep_validate
    except ImportError:
        return None

    def validate(event: dict[str, Any]) -> str | None:
        result = aaep_validate(event)
        if result.valid:
            return None
        return f"{result.event_type or '<no type>'}: {'; '.join(result.errors[:2])}"

    return validate


# === Filter predicate ===

def make_filter(
    *,
    filter_types: set[str] | None = None,
    filter_urgency: str | None = None,
    filter_session: str | None = None,
) -> Callable[[dict[str, Any]], bool]:
    """Build a predicate that returns True if an event matches the filters."""

    def predicate(event: dict[str, Any]) -> bool:
        if filter_types is not None:
            t = event.get("type", "")
            if not any(f == t or t.endswith(f) for f in filter_types):
                return False
        if filter_urgency is not None and event.get("urgency") != filter_urgency:
            return False
        if filter_session is not None and event.get("session_id") != filter_session:
            return False
        return True

    return predicate
