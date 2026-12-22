# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
sse_client.py: SSE consumer for the NVDA AAEP subscriber.

Connects to an AAEP producer's /events SSE endpoint and feeds each parsed
event to a handler callback. Runs in a background thread so it doesn't block
NVDA's main thread.
"""

from __future__ import annotations

import json
import logging
import threading
from typing import Any, Callable
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

from aaep_nvda_subscriber.inbound import (
    MAX_EVENT_BYTES,
    EventTooLarge,
    check_event,
    check_payload_size,
)

#: Characters the SSE buffer may hold before the next message boundary. Four
#: times the single-event limit, so a producer sending events at the maximum
#: size and a little framing still fits comfortably.
MAX_BUFFERED_CHARS = MAX_EVENT_BYTES * 4

logger = logging.getLogger("aaep_nvda_subscriber.sse_client")


#: The only URL schemes an AAEP endpoint may use. urlopen will happily open
#: file:, ftp: and data: URLs, so an endpoint that reaches this client from a
#: configuration file or a command line is checked before it is opened: a
#: file:// endpoint would otherwise turn "subscribe to an agent" into "read a
#: local file and announce it".
ALLOWED_SCHEMES = frozenset({"http", "https"})


def _require_http_endpoint(endpoint: str) -> str:
    """Return the endpoint with a trailing slash removed, or raise."""
    if not isinstance(endpoint, str) or not endpoint.strip():
        raise ValueError("endpoint must be a non-empty string")
    parsed = urlparse(endpoint)
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        raise ValueError(
            f"endpoint scheme must be http or https, got {parsed.scheme!r}. "
            f"Refusing to open {endpoint!r}."
        )
    if not parsed.netloc:
        raise ValueError(f"endpoint has no host: {endpoint!r}")
    return endpoint.rstrip("/")


def _open_checked(request: Request, timeout: int):
    """
    Open a Request whose scheme has just been checked.

    The check happens here, immediately before the call, rather than only at
    construction time. urlopen will open file:, ftp: and data: URLs, and a
    reader of this line should be able to see that it cannot.
    """
    scheme = urlparse(request.full_url).scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise ValueError(
            f"refusing to open a {scheme!r} URL; only http and https are "
            f"allowed"
        )
    # The suppression below carries the test id alone. Bandit reads every
    # word after the id as another id, so the reason cannot go on that line.
    # The reason is the scheme check three lines above: B310 fires on any
    # urlopen call, and this one cannot reach file:, ftp: or data:.
    return urlopen(request, timeout=timeout)  # nosec B310


class AAEPSSEClient:
    """
    SSE consumer running in a background thread.

    Uses urllib (no extra dependencies, since NVDA's bundled Python may not
    have httpx). Reconnects with exponential backoff on connection failure.
    """

    def __init__(
        self,
        *,
        endpoint: str,
        on_event: Callable[[dict[str, Any]], None],
        on_status: Callable[[str], None] | None = None,
    ):
        self.endpoint = _require_http_endpoint(endpoint)
        self._on_event = on_event
        self._on_status = on_status or (lambda _: None)
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._connect_attempts = 0

    def start(self) -> None:
        """Start the background SSE consumer thread."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="aaep-nvda-sse-client",
            daemon=True,
        )
        self._thread.start()
        logger.info("SSE client started for %s", self.endpoint)

    def stop(self, *, timeout: float = 5.0) -> None:
        """Signal the thread to stop and wait briefly for it to finish."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
        logger.info("SSE client stopped")

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # === Internal loop ===

    def _run(self) -> None:
        """Background thread main loop: connect, consume, reconnect."""
        while not self._stop_event.is_set():
            try:
                self._consume_once()
            except (URLError, HTTPError) as e:
                logger.warning("SSE connection error: %s", e)
                self._on_status(f"disconnected: {e}")
            except Exception:
                logger.exception("Unexpected SSE error")
                self._on_status("error")

            if self._stop_event.is_set():
                break

            # Exponential backoff: 1, 2, 4, 8, 16, 32, then cap at 60
            self._connect_attempts += 1
            backoff = min(60, 2 ** min(6, self._connect_attempts - 1))
            logger.info("Reconnecting in %d seconds", backoff)
            self._on_status(f"reconnecting in {backoff}s")
            self._stop_event.wait(timeout=backoff)

    def _consume_once(self) -> None:
        """Open one SSE connection and read until disconnected or stop signaled."""
        url = f"{self.endpoint}/events"
        request = Request(url, headers={"Accept": "text/event-stream"})

        with _open_checked(request, timeout=30) as response:
            self._connect_attempts = 0
            self._on_status("connected")
            logger.info("Connected to %s", url)

            buffer = ""
            while not self._stop_event.is_set():
                chunk = response.readline()
                if not chunk:
                    logger.info("SSE stream ended")
                    return
                buffer += chunk.decode("utf-8", errors="replace")

                # An SSE message ends at a blank line. A producer that never
                # sends one grows this buffer until NVDA runs out of memory,
                # and NVDA running out of memory is a screen reader user
                # losing their machine.
                if len(buffer) > MAX_BUFFERED_CHARS:
                    logger.error(
                        "Producer sent %d characters with no message "
                        "boundary; disconnecting.", len(buffer),
                    )
                    self._on_status("disconnected: oversized message")
                    return

                while "\n\n" in buffer:
                    message, buffer = buffer.split("\n\n", 1)
                    event = _parse_sse_message(message)
                    if event is None:
                        continue

                    # Checked before the handler sees it. The handler speaks
                    # events aloud and offers confirmation gestures, so an
                    # event that cannot carry an answer back must not become
                    # a question the user is asked.
                    structural = check_event(event)
                    if structural is not None:
                        logger.warning("Discarded an event: %s", structural)
                        continue

                    try:
                        self._on_event(event)
                    except Exception:
                        logger.exception("Error in event handler")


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
            continue  # Comment / heartbeat
    if not data_parts:
        return None

    payload = "\n".join(data_parts)
    try:
        check_payload_size(payload)
    except EventTooLarge as exc:
        logger.warning("Discarded an event: %s", exc)
        return None

    try:
        result = json.loads(payload)
        return result if isinstance(result, dict) else None
    except json.JSONDecodeError:
        return None


def send_reply(
    *,
    endpoint: str,
    reply_token: str,
    message_type: str,
    payload: dict[str, Any],
) -> bool:
    """
    POST a reply message to /messages. Synchronous (called from NVDA's
    main thread typically; the call is short-lived).

    Returns True on success, False on failure.
    """
    import urllib.request
    from datetime import datetime, timezone

    url = _require_http_endpoint(endpoint) + "/messages"
    body = {
        "type": message_type,
        "reply_token": reply_token,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        **payload,
    }
    data = json.dumps(body).encode("utf-8")

    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with _open_checked(request, timeout=10) as response:
            return response.status < 400
    except (URLError, HTTPError) as e:
        logger.warning("Reply POST failed: %s", e)
        return False
