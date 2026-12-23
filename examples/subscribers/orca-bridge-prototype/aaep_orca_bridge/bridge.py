# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
bridge.py: the subscriber loop and the command line for the Orca bridge.

Connects to a producer's event stream, checks each event before acting on it,
routes it through OrcaEventHandler, and sends replies back. Installed as
`aaep-orca-bridge`.

Usage:
    aaep-orca-bridge --endpoint http://localhost:8080
    aaep-orca-bridge --endpoint http://localhost:8080 --dry-run
    aaep-orca-bridge --endpoint http://localhost:8080 --announce-progress

Exit codes:
    0 - the stream ended, or the bridge was interrupted
    1 - could not connect, or the producer misbehaved
    2 - usage error, or a missing dependency
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import signal
import sys
from typing import Any

# Imported here so the annotations below resolve and so the common case costs
# nothing, but a failure is held rather than acted on. A library that exits
# when it is imported ends whatever imported it, and importing one module of
# a package runs every line of it.
try:
    import httpx
except ImportError as exc:  # pragma: no cover - exercised by the absence
    httpx = None  # type: ignore[assignment]
    _HTTPX_IMPORT_ERROR: ImportError | None = exc
else:
    _HTTPX_IMPORT_ERROR = None

from aaep_orca_bridge.announcer import (
    MockAnnouncer,
    OrcaAnnouncer,
    Priority,
    SpeechPath,
)
from aaep_orca_bridge.dialogs import (
    DialogProgram,
    clarify_through_dialog,
    confirm_through_dialog,
    detect_dialog_program,
)
from aaep_orca_bridge.handler import (
    Configuration,
    OrcaEventHandler,
)
from aaep_orca_bridge.inbound import (
    MAX_EVENT_BYTES,
    check_event,
)

#: Characters the SSE buffer may hold before the next message boundary. Four
#: times the single-event limit, so a producer sending events at the maximum
#: size and a little framing still fits comfortably.
MAX_BUFFERED_CHARS = MAX_EVENT_BYTES * 4

logger = logging.getLogger("aaep_orca_bridge.bridge")


def _require_httpx() -> None:
    """Raise with an actionable message if httpx is not installed."""
    if httpx is None:
        raise ImportError(
            "httpx is required by the AAEP Orca bridge. "
            "Install it with: pip install httpx"
        ) from _HTTPX_IMPORT_ERROR


# === Reply transport ===

async def _send_reply(
    *,
    endpoint: str,
    reply_token: str,
    message_type: str,
    payload: dict[str, Any],
    client: Any,
) -> bool:
    """
    Post one reply to the producer's /messages endpoint.

    Returns whether the producer accepted it. A refused reply is a fact the
    user needs: they answered, and the answer did not arrive.
    """
    message = {
        "@context": "https://aaep-protocol.org/context/v1",
        "type": f"aaep:subscriber.{message_type}",
        "reply_token": reply_token,
        **payload,
    }
    try:
        response = await client.post(
            endpoint.rstrip("/") + "/messages",
            json=message,
            headers={"Content-Type": "application/json"},
            timeout=10.0,
        )
    except Exception as exc:  # httpx raises several unrelated types here
        logger.warning("Could not send a reply: %s", exc)
        return False

    if response.status_code >= 400:
        logger.warning(
            "The producer refused a reply with status %d.", response.status_code,
        )
        return False
    return True


# === SSE consumption ===

def _parse_sse_message(message: str) -> dict[str, Any] | None:
    """
    Extract the data field from an SSE message and parse it as JSON.

    Returns None for anything that is not a JSON object, including a comment,
    a keep-alive and a payload that does not parse. A subscriber reads
    whatever the producer sends, and a producer with a bug is more likely
    than a producer with none.
    """
    data_lines = [
        line[5:].lstrip() for line in message.split("\n")
        if line.startswith("data:")
    ]
    if not data_lines:
        return None
    try:
        event = json.loads("\n".join(data_lines))
    except json.JSONDecodeError:
        logger.debug("Discarded an SSE payload that is not JSON")
        return None
    return event if isinstance(event, dict) else None


async def run_bridge(
    *,
    endpoint: str,
    config: Configuration,
    announcer: OrcaAnnouncer,
    cancel_event: asyncio.Event,
    dialog_program: DialogProgram,
    auto_decision: str | None = None,
) -> int:
    """
    Read the producer's stream until it ends or the bridge is cancelled.

    The announcer is passed in rather than built here, so a caller can hand in
    a mock and watch every decision without a speech server.
    """
    _require_httpx()

    events_processed = 0
    pending_replies: list[tuple[str, str, dict[str, Any]]] = []

    def announce(
        text: str,
        priority: Priority,
        rate_wpm: int | None = None,
        cancel_first: bool = False,
    ) -> None:
        announcer.announce(
            text, priority=priority, rate_wpm=rate_wpm, cancel_first=cancel_first,
        )

    def queue_reply(token: str, message_type: str, payload: dict[str, Any]) -> None:
        pending_replies.append((token, message_type, payload))

    def confirm(action: str, consequence: str, timeout_seconds: int) -> str:
        if auto_decision in ("accept", "reject"):
            logger.info("Answering the confirmation as %s.", auto_decision)
            return auto_decision
        if dialog_program is not DialogProgram.NONE:
            return confirm_through_dialog(
                action, consequence, timeout_seconds, program=dialog_program,
            )
        return _confirm_on_terminal(action, consequence)

    def clarify(
        question: str,
        choices: list[tuple[str, str]],
        kinds: list[str],
        timeout_seconds: int,
    ) -> str | None:
        if dialog_program is not DialogProgram.NONE:
            return clarify_through_dialog(
                question, choices, kinds, timeout_seconds, program=dialog_program,
            )
        return _clarify_on_terminal(question, choices, kinds, timeout_seconds)

    handler = OrcaEventHandler(
        announce=announce,
        reply=queue_reply,
        confirm_dialog=confirm,
        clarify_dialog=clarify,
        config=config,
        can_cancel=announcer.can_cancel,
    )

    events_url = endpoint.rstrip("/") + "/events"

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(None, connect=10.0)) as client:
            async with client.stream(
                "GET", events_url, headers={"Accept": "text/event-stream"},
            ) as response:
                response.raise_for_status()
                logger.info("Connected to the producer at %s", events_url)
                announcer.announce(
                    f"AAEP bridge connected to {endpoint}.",
                    priority=Priority.MESSAGE,
                )

                buffer = ""
                async for chunk in response.aiter_text():
                    if cancel_event.is_set():
                        break
                    buffer += chunk

                    # An SSE message ends at a blank line. A producer that
                    # never sends one grows this buffer until the process
                    # dies, taking the user's only channel to the agent with
                    # it.
                    if len(buffer) > MAX_BUFFERED_CHARS:
                        logger.error(
                            "The producer sent %d characters with no message "
                            "boundary; disconnecting.", len(buffer),
                        )
                        announcer.announce(
                            "AAEP bridge disconnected: the producer sent a "
                            "message that will not end.",
                            priority=Priority.IMPORTANT,
                            cancel_first=True,
                        )
                        return 1

                    while "\n\n" in buffer:
                        message, buffer = buffer.split("\n\n", 1)
                        event = _parse_sse_message(message)
                        if event is None:
                            continue

                        # Checked before the handler sees it. The handler
                        # speaks events aloud and opens dialogs, so an event
                        # that cannot carry an answer back must not become a
                        # question the user is asked.
                        structural = check_event(event)
                        if structural is not None:
                            logger.warning("Discarded an event: %s", structural)
                            continue

                        handler.handle(event)
                        events_processed += 1

                        while pending_replies:
                            token, message_type, payload = pending_replies.pop(0)
                            sent = await _send_reply(
                                endpoint=endpoint,
                                reply_token=token,
                                message_type=message_type,
                                payload=payload,
                                client=client,
                            )
                            if not sent:
                                announcer.announce(
                                    "Your answer did not reach the agent.",
                                    priority=Priority.IMPORTANT,
                                    cancel_first=True,
                                )

    except httpx.ConnectError as exc:
        logger.error("Cannot connect to %s: %s", endpoint, exc)
        return 1
    except httpx.HTTPStatusError as exc:
        logger.error(
            "The producer answered %d at %s",
            exc.response.status_code, endpoint,
        )
        return 1
    except asyncio.CancelledError:
        logger.info("Bridge cancelled")
    finally:
        logger.info("Processed %d events; shutting down.", events_processed)
        announcer.stop()

    return 0


# === Terminal fallbacks ===

def _confirm_on_terminal(action: str, consequence: str) -> str:
    """
    Ask on the terminal when there is no dialog program to ask with.

    Rejects without asking when there is no terminal either. An unattended
    bridge answering on the user's behalf would mean the producer acting on
    something nobody said.
    """
    if not sys.stdin.isatty():
        logger.warning("No dialog program and no terminal; rejecting.")
        return "reject"
    print(file=sys.stderr)
    print(f"  The agent is asking permission: {action}", file=sys.stderr)
    if consequence:
        print(f"  Consequence: {consequence}", file=sys.stderr)
    print("  Accept? (y/N): ", end="", file=sys.stderr, flush=True)
    try:
        answer = input().strip().lower()
    except (EOFError, KeyboardInterrupt):
        print(file=sys.stderr)
        return "reject"
    return "accept" if answer in ("y", "yes") else "reject"


def _clarify_on_terminal(
    question: str,
    choices: list[tuple[str, str]],
    kinds: list[str],
    timeout_seconds: int,
) -> str | None:
    """
    Ask the producer's question on the terminal.

    The handler has already announced the question, so somebody listening has
    heard it; this reads the answer. Returning None is the honest outcome
    when nobody is there: the producer's default_response covers it.
    """
    if not sys.stdin.isatty():
        logger.warning(
            "No dialog program and no terminal; sending no answer. The "
            "producer's default applies after %ss.", timeout_seconds,
        )
        return None

    print(file=sys.stderr)
    print(f"  {question}", file=sys.stderr)
    for index, (_, label) in enumerate(choices, 1):
        print(f"    {index}. {label}", file=sys.stderr)
    if choices:
        prompt = f"  Answer (1-{len(choices)}, or type one), blank to skip: "
    elif "yes_no" in kinds:
        prompt = "  Answer (yes/no), blank to skip: "
    elif "numeric" in kinds:
        prompt = "  Answer (a number), blank to skip: "
    else:
        prompt = "  Answer, blank to skip: "
    print(prompt, end="", file=sys.stderr, flush=True)

    try:
        raw = input().strip()
    except (EOFError, KeyboardInterrupt):
        print(file=sys.stderr)
        return None
    if not raw:
        return None

    # A number picks a choice by position, which is how it was read out.
    if choices and raw.isdigit():
        position = int(raw)
        if 1 <= position <= len(choices):
            return choices[position - 1][0]
        logger.warning(
            "%s is not one of the %d choices; sending it as typed.",
            position, len(choices),
        )
    return raw


# === CLI entry ===

def main(argv: list[str] | None = None) -> int:
    # Reported here rather than at import, with the same message and the same
    # exit code a person saw before. A library that calls sys.exit when it is
    # imported ends whatever imported it, which is not a decision a library
    # gets to make; a command-line tool reporting a missing dependency and
    # exiting 2 is.
    try:
        _require_httpx()
    except ImportError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    parser = argparse.ArgumentParser(
        prog="aaep-orca-bridge",
        description=(
            "Speak an AAEP producer's events through Speech Dispatcher, "
            "the speech server Orca uses"
        ),
        epilog=(
            "Examples:\n"
            "  aaep-orca-bridge --endpoint http://localhost:8080\n"
            "  aaep-orca-bridge --endpoint http://localhost:8080 --dry-run\n"
            "\n"
            "This bridge talks to Speech Dispatcher rather than to Orca, so "
            "it uses your voice and your output device without Orca needing "
            "a plugin. On Debian and Ubuntu: apt install speech-dispatcher "
            "python3-speechd."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--endpoint", default="http://localhost:8080",
        help="Producer base URL (default: %(default)s)",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Record announcements instead of speaking them, and print them",
    )
    parser.add_argument(
        "--command-only", action="store_true",
        help="Use spd-say rather than an open Speech Dispatcher connection",
    )
    parser.add_argument(
        "--no-dialogs", action="store_true",
        help="Ask on the terminal rather than in a dialog",
    )
    parser.add_argument(
        "--client-name", default="aaep-bridge",
        help="Client name Speech Dispatcher logs this bridge under",
    )
    parser.add_argument(
        "--rate", type=int, default=None, metavar="WPM",
        help="Your speech rate. Set it and no producer hint will change it",
    )
    parser.add_argument(
        "--ignore-pace", action="store_true",
        help="Ignore every pace_wpm hint",
    )
    parser.add_argument(
        "--announce-progress", action="store_true",
        help="Speak progress and state changes as well",
    )
    parser.add_argument(
        "--auto-accept", action="store_true",
        help="Answer every confirmation with accept, for unattended testing",
    )
    parser.add_argument(
        "--auto-reject", action="store_true",
        help="Answer every confirmation with reject, for unattended testing",
    )
    parser.add_argument(
        "--verbose", "-v", action="store_true", help="Log at debug level",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )

    if args.auto_accept and args.auto_reject:
        parser.error("--auto-accept and --auto-reject cannot both be given")
    auto_decision = (
        "accept" if args.auto_accept else "reject" if args.auto_reject else None
    )

    if args.dry_run:
        announcer: OrcaAnnouncer = MockAnnouncer()
    elif args.command_only:
        announcer = OrcaAnnouncer(
            path=SpeechPath.SPD_SAY, client_name=args.client_name,
        )
    else:
        announcer = OrcaAnnouncer(client_name=args.client_name)

    print(f"AAEP Orca bridge: {announcer.describe()}", file=sys.stderr)
    if not announcer.can_cancel and not args.dry_run:
        print(
            "This path cannot stop its own earlier speech, so an urgent "
            "announcement waits its turn.",
            file=sys.stderr,
        )
    if args.rate is not None:
        print(
            f"Speech rate: {args.rate} words per minute, which no producer "
            "hint will change.",
            file=sys.stderr,
        )

    dialog_program = (
        DialogProgram.NONE
        if args.no_dialogs or args.dry_run
        else detect_dialog_program()
    )
    if dialog_program is DialogProgram.NONE and not args.dry_run:
        print(
            "No dialog program found, so questions will be asked on this "
            "terminal and are only answerable while it has focus. Installing "
            "zenity or kdialog changes that.",
            file=sys.stderr,
        )
    elif not args.dry_run:
        print(f"Questions will be asked with {dialog_program.value}.", file=sys.stderr)

    config = Configuration(
        announce_progress=args.announce_progress,
        honour_pace_wpm=not args.ignore_pace,
        user_speech_rate_wpm=args.rate,
        endpoints=[args.endpoint],
    )

    cancel_event = asyncio.Event()

    async def _run() -> int:
        loop = asyncio.get_running_loop()
        for signame in ("SIGINT", "SIGTERM"):
            signum = getattr(signal, signame, None)
            if signum is None:
                continue
            try:
                loop.add_signal_handler(signum, cancel_event.set)
            except NotImplementedError:  # pragma: no cover - not POSIX
                # Some event loops do not take signal handlers. Ctrl-C still
                # reaches the process; it arrives as KeyboardInterrupt, which
                # main catches, rather than as a clean cancellation.
                pass
        return await run_bridge(
            endpoint=args.endpoint,
            config=config,
            announcer=announcer,
            cancel_event=cancel_event,
            dialog_program=dialog_program,
            auto_decision=auto_decision,
        )

    try:
        status = asyncio.run(_run())
    except KeyboardInterrupt:
        status = 0

    if args.dry_run:
        print(file=sys.stderr)
        print(f"{len(announcer.spoken)} announcement(s):", file=sys.stderr)
        for spoken in announcer.spoken:
            rate = (
                f" at rate {spoken.rate} (from {spoken.rate_wpm} wpm)"
                if spoken.rate is not None else ""
            )
            print(f"  [{spoken.priority.value}] {spoken.text}{rate}", file=sys.stderr)

    return status


if __name__ == "__main__":
    raise SystemExit(main())
