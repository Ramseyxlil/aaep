# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
http_safety.py: request-level safety for the reference AAEP HTTP servers.

Every reference producer and the MCP bridge serve the same two endpoints: an
SSE stream at /events and a reply sink at /messages. They all reach this
module for the parts of that contract that are security relevant rather than
protocol relevant.

Three things live here.

**Origin policy.** An AAEP producer binds to the loopback interface, which
makes it reachable from every page the user's browser loads. A browser sends
an `Origin` header with such a request; a local subscriber such as the CLI
debug tool or an NVDA add-on does not. The policy below allows a request with
no `Origin` and refuses one whose `Origin` is not explicitly allowed, which
keeps local subscribers working while keeping a web page from reaching the
stream or the reply endpoint. No response ever carries
`Access-Control-Allow-Origin: *`.

**Body limits.** `request.json()` will parse whatever it is given. The limits
here cap the byte length and the nesting depth before the document reaches any
handler, so a small request cannot cost a large amount of work.

**Connection limits.** A cap on concurrent subscribers, so one client cannot
hold every slot and starve a real screen reader.

**Background tasks.** A request handler that starts an agent run and returns
202 has to keep a reference to the task it started. The event loop holds only
a weak one, so a task nobody else references can be collected part way
through, and the symptom is a session that stops emitting events with nothing
in the log to explain it.

Chapter 10 of the specification covers the threat model these address:
T1 forged confirmation reply, T4 denial of service via event flooding, and
T8 subscription hijacking.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Coroutine, Iterable

from aiohttp import web

logger = logging.getLogger("aaep_minimal_producer.http_safety")


#: Tasks started by a handler that does not await them. Held until each one
#: finishes, because asyncio keeps only a weak reference: see the module
#: docstring. The set is small by construction, one entry per run in flight.
_BACKGROUND_TASKS: set[asyncio.Task[Any]] = set()


def spawn_tracked(
    coro: Coroutine[Any, Any, Any], *, name: str | None = None,
) -> asyncio.Task[Any]:
    """
    Start `coro` as a task and keep a strong reference until it finishes.

    Use this anywhere a handler starts work it will not await. The returned
    task is the same one create_task would have returned, so a caller that
    wants to cancel or await it still can.
    """
    task = asyncio.create_task(coro, name=name)
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)
    return task


#: Largest inbound JSON body accepted on /messages and /sessions, in bytes.
#: A confirmation reply is a few hundred bytes; a clarification reply with a
#: free-form answer is a few thousand. 64 KiB is far above either and far
#: below anything that costs real memory to parse.
MAX_BODY_BYTES = 64 * 1024

#: Deepest nesting accepted in an inbound JSON document. AAEP messages are
#: two or three levels deep. A document nested thousands deep is not a
#: message, and refusing it before parsing avoids the recursion.
MAX_JSON_DEPTH = 20

#: Largest number of keys or items in any single object or array.
MAX_JSON_WIDTH = 1000

#: Most SSE subscribers served at once. Each holds a queue and a socket.
MAX_SUBSCRIBERS = 32

#: Largest single event written to the stream, in bytes. An event larger than
#: this is a bug in the producer rather than something a subscriber should be
#: asked to parse.
MAX_EVENT_BYTES = 256 * 1024


#: Longest a header value is allowed to be in a log line. An Origin is a
#: scheme, a host and a port; anything longer is either a mistake or an
#: attempt to push other lines out of view.
MAX_LOGGED_HEADER_CHARS = 128


def _escape(char: str) -> str:
    """Leave a printable character alone; name an unprintable one."""
    if char.isprintable():
        return char
    point = ord(char)
    # Python's own widths, so \x0a is a byte and \u202e is a codepoint and the
    # two cannot be confused with each other.
    if point <= 0xFF:
        return f"\\x{point:02x}"
    if point <= 0xFFFF:
        return f"\\u{point:04x}"
    return f"\\U{point:08x}"


def safe_for_log(value: str | None, *, limit: int = MAX_LOGGED_HEADER_CHARS) -> str:
    """
    Render an inbound header value so it cannot forge a log line.

    A refused request is logged with the Origin it sent, which the sender
    chooses. A value carrying a newline writes a second line into the log, and
    a reader, a log shipper or an alert rule has no way to tell it from a line
    the server wrote. Carriage returns, newlines and the other C0 controls are
    replaced, and the result is truncated, before it reaches the log.

    repr() alone is not enough: a logger called with %r escapes the quotes but
    the escaping depends on the formatter, and the value still reaches the
    handler at full length.
    """
    if value is None:
        return "<none>"
    cleaned = "".join(_escape(char) for char in value)
    if len(cleaned) > limit:
        cleaned = cleaned[:limit] + f"... ({len(value)} characters)"
    return cleaned


class OriginPolicy:
    """
    Decides whether a request's `Origin` is allowed to reach this server.

    The default allows no browser origin at all. That is the right default for
    a server on the loopback interface: the subscribers it is built for are
    local processes, which send no `Origin`, and a page that does send one has
    no business reading an agent's event stream.

    Pass `allowed` to permit specific origins, for instance when serving the
    React subscriber from a development server.
    """

    def __init__(self, allowed: Iterable[str] | None = None):
        self.allowed = {o.rstrip("/") for o in (allowed or ())}

    def is_allowed(self, origin: str | None) -> bool:
        """
        A request with no `Origin` is from a non-browser client and is allowed.
        A request with one is allowed only if it was named explicitly.
        """
        if origin is None:
            return True
        return origin.rstrip("/") in self.allowed

    def headers_for(self, origin: str | None) -> dict[str, str]:
        """
        CORS headers for an allowed origin.

        The origin is echoed rather than wildcarded, and `Vary: Origin` is set
        so a cache cannot serve one origin's response to another.
        """
        if origin is None or not self.is_allowed(origin):
            return {}
        return {
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers": "Content-Type",
            "Access-Control-Max-Age": "600",
            "Vary": "Origin",
        }


def make_origin_middleware(policy: OriginPolicy):
    """Build an aiohttp middleware that enforces `policy`."""

    @web.middleware
    async def origin_middleware(request: web.Request, handler):
        origin = request.headers.get("Origin")

        if not policy.is_allowed(origin):
            # 403 rather than a CORS failure, so the refusal is visible in the
            # server's own logs and not only in a browser console.
            logger.warning(
                "Refused a request from origin %s to %s. Pass --allow-origin "
                "to permit it.",
                safe_for_log(origin), safe_for_log(request.path),
            )
            return web.json_response(
                {"error": "origin not allowed"},
                status=403,
                headers={"Vary": "Origin"},
            )

        if request.method == "OPTIONS":
            return web.Response(status=204, headers=policy.headers_for(origin))

        response = await handler(request)
        response.headers.update(policy.headers_for(origin))
        if "Vary" not in response.headers:
            response.headers["Vary"] = "Origin"
        return response

    return origin_middleware


def json_depth_and_width(value: Any, _depth: int = 1) -> tuple[int, int]:
    """Return the (depth, widest container) of a parsed JSON document."""
    if isinstance(value, dict):
        width = len(value)
        depths = [_depth]
        for v in value.values():
            d, w = json_depth_and_width(v, _depth + 1)
            depths.append(d)
            width = max(width, w)
        return max(depths), width
    if isinstance(value, list):
        width = len(value)
        depths = [_depth]
        for v in value:
            d, w = json_depth_and_width(v, _depth + 1)
            depths.append(d)
            width = max(width, w)
        return max(depths), width
    return _depth, 0


#: Requests one client may make to one endpoint inside the window below.
#: The endpoints this guards are /messages and /sessions: the reply endpoint
#: because a reply token is guessed by trying, and the session endpoint
#: because each call starts an agent run.
MAX_REQUESTS_PER_WINDOW = 60

#: Length of the window, in seconds.
RATE_LIMIT_WINDOW_SECONDS = 60.0


class RateLimiter:
    """
    A fixed-window request counter, per client address.

    This is not a defence against a determined attacker: a loopback server has
    one client address for every process on the machine, and an attacker with
    code on the machine has better options than guessing. What it does is put
    a ceiling on how fast a reply token can be guessed from a browser page, so
    that the token's entropy is not the only thing standing in the way, and
    stop a loop in a buggy subscriber from starting an unbounded number of
    agent runs.

    Fixed window rather than a token bucket, because the behaviour at the
    boundary does not matter for a limit this coarse and a counter per address
    is something a reader can keep in their head.
    """

    def __init__(
        self,
        *,
        limit: int = MAX_REQUESTS_PER_WINDOW,
        window: float = RATE_LIMIT_WINDOW_SECONDS,
    ) -> None:
        self.limit = limit
        self.window = window
        self._windows: dict[str, tuple[float, int]] = {}

    def check(self, client: str, *, now: float | None = None) -> bool:
        """
        Count one request from `client`. True to serve it, False to refuse.

        A client with no identifiable address is counted under one shared key
        rather than being exempt. Being unidentifiable is not a reason to be
        unlimited.
        """
        moment = time.monotonic() if now is None else now
        key = client or "<unknown>"
        started, count = self._windows.get(key, (moment, 0))
        if moment - started >= self.window:
            started, count = moment, 0
        count += 1
        self._windows[key] = (started, count)

        if count > self.limit:
            return False

        # Keep the table from growing without bound on a long-running server.
        # A loopback server sees few distinct addresses, so this is cheap and
        # rare, but a producer reachable from a network would see many.
        if len(self._windows) > 1024:
            self._windows = {
                addr: value for addr, value in self._windows.items()
                if moment - value[0] < self.window
            }
        return True

    def retry_after(self, client: str, *, now: float | None = None) -> int:
        """Seconds until `client`'s window resets, for the Retry-After header."""
        moment = time.monotonic() if now is None else now
        started, _ = self._windows.get(client or "<unknown>", (moment, 0))
        return max(1, int(self.window - (moment - started)) + 1)


class BodyTooLarge(ValueError):
    """The request body exceeded a limit."""


async def read_json_body(request: web.Request) -> Any:
    """
    Read and parse a bounded JSON body.

    Raises BodyTooLarge when a limit is exceeded and ValueError when the body
    is not JSON. Handlers turn either into a 400 rather than letting it reach
    the client as a 500.
    """
    declared = request.content_length
    if declared is not None and declared > MAX_BODY_BYTES:
        raise BodyTooLarge(
            f"body is {declared} bytes, the limit is {MAX_BODY_BYTES}"
        )

    raw = await request.content.read(MAX_BODY_BYTES + 1)
    if len(raw) > MAX_BODY_BYTES:
        raise BodyTooLarge(
            f"body is larger than the {MAX_BODY_BYTES} byte limit"
        )

    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"body is not valid JSON: {exc}") from exc

    depth, width = json_depth_and_width(document)
    if depth > MAX_JSON_DEPTH:
        raise BodyTooLarge(
            f"body nests {depth} levels deep, the limit is {MAX_JSON_DEPTH}"
        )
    if width > MAX_JSON_WIDTH:
        raise BodyTooLarge(
            f"body contains a container of {width} entries, the limit is "
            f"{MAX_JSON_WIDTH}"
        )
    return document
