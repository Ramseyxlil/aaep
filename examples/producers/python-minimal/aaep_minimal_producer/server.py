# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
HTTP/SSE server exposing the AAEP minimal producer.

Endpoints:
  POST /sessions   - Start a new agent session
  GET  /events     - Server-Sent Events stream of AAEP events
  POST /messages   - Receive confirmation/clarification replies
  GET  /healthz    - Liveness check

This server is intentionally minimal. For production, add authentication,
rate limiting, structured logging, and your preferred observability stack.
The agent logic in agent.py is transport-independent.

Run with:
  python -m aaep_minimal_producer.server --port 8080
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from typing import Any

from aiohttp import web

from aaep_minimal_producer.agent import AgentLoop
from aaep_minimal_producer.emitter import AAEPEmitter
from aaep_minimal_producer.http_safety import (
    MAX_EVENT_BYTES,
    MAX_SUBSCRIBERS,
    BodyTooLarge,
    OriginPolicy,
    RateLimiter,
    make_origin_middleware,
    read_json_body,
    safe_for_log,
)
from aaep_minimal_producer.tasks import spawn_tracked


logger = logging.getLogger("aaep_minimal_producer.server")


# === SSE event broadcaster ===

class TooManySubscribers(RuntimeError):
    """The subscriber limit is already reached."""


class EventBroadcaster:
    """
    Broadcasts AAEP events to all connected SSE subscribers.

    Each subscriber has its own asyncio.Queue. The broadcaster pushes
    events into all queues; each subscriber drains its queue independently.
    Slow subscribers can drop events when their queue fills.
    """

    QUEUE_MAX_SIZE = 1000

    #: How long one write to one subscriber may take before that subscriber is
    #: treated as gone. A client that opens the stream and then stops reading
    #: lets the kernel send buffer fill, and the write blocks for as long as
    #: the client likes. Without a bound, a handful of such connections hold
    #: every subscriber slot and the screen reader the user is waiting on gets
    #: a 503. Ten seconds is far longer than a local subscriber ever needs.
    WRITE_TIMEOUT_SECONDS = 10.0

    def __init__(self) -> None:
        self._subscribers: list[asyncio.Queue] = []

    def subscribe(self) -> asyncio.Queue:
        """
        Create a new subscriber queue.

        Raises TooManySubscribers past MAX_SUBSCRIBERS. Without a cap one
        client can open every connection the server will ever hold and leave
        no slot for the screen reader the user is actually waiting on.
        """
        if len(self._subscribers) >= MAX_SUBSCRIBERS:
            raise TooManySubscribers(
                f"{MAX_SUBSCRIBERS} subscribers are already connected"
            )
        q: asyncio.Queue = asyncio.Queue(maxsize=self.QUEUE_MAX_SIZE)
        self._subscribers.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        """Remove a subscriber queue."""
        if q in self._subscribers:
            self._subscribers.remove(q)

    def publish(self, event: dict[str, Any]) -> None:
        """Push an event to all subscribers, dropping for slow consumers."""
        for q in self._subscribers:
            try:
                q.put_nowait(event)
            except asyncio.QueueFull:
                # Critical events MUST NOT be dropped (Chapter 5 §5.6.3)
                if event.get("urgency") == "critical":
                    self._make_room_for_critical(q, event)

    @staticmethod
    def _make_room_for_critical(q: asyncio.Queue, event: dict[str, Any]) -> None:
        """
        Evict one non-critical event so a critical one can be queued.

        The queue is full and the incoming event is critical, which Chapter 5
        §5.6.3 says must not be dropped. Taking the head of the queue would
        satisfy that for the incoming event by breaking it for whatever was at
        the head, which can be another confirmation the user has not answered
        yet. So the queue is walked and the oldest event that is not critical
        is the one that goes.

        If every queued event is critical there is nothing to evict. The
        incoming event is kept in that case and the oldest critical one is
        dropped, because a subscriber this far behind cannot be given all of
        them and the newest confirmation is the one the user is being asked
        about now. That case is logged, because it means a subscriber stopped
        reading during a run of confirmations.
        """
        held: list[dict[str, Any]] = []
        while True:
            try:
                held.append(q.get_nowait())
            except asyncio.QueueEmpty:
                break

        victim_index = next(
            (i for i, queued in enumerate(held)
             if queued.get("urgency") != "critical"),
            None,
        )
        if victim_index is None:
            logger.warning(
                "Subscriber is behind on %d critical events; dropping the "
                "oldest to make room for %s.",
                len(held), event.get("event_id"),
            )
            victim_index = 0
        else:
            logger.info(
                "Subscriber queue full; dropped one non-critical event to "
                "make room for critical event %s.", event.get("event_id"),
            )
        del held[victim_index]
        held.append(event)

        for queued in held:
            try:
                q.put_nowait(queued)
            except asyncio.QueueFull:
                # Cannot happen: exactly one event was removed for the one
                # added. Logged rather than raised, because a broadcaster that
                # raises here takes the producer down with it.
                logger.error(
                    "Could not requeue event %s after making room.",
                    queued.get("event_id"),
                )
                break

    @property
    def subscriber_count(self) -> int:
        return len(self._subscribers)


# === Application state ===

def _build_app(allow_origins: list[str] | None = None) -> web.Application:
    app = web.Application()
    broadcaster = EventBroadcaster()
    emitter = AAEPEmitter(send_event=broadcaster.publish)
    agent = AgentLoop(emitter)

    app["broadcaster"] = broadcaster
    app["emitter"] = emitter
    app["agent"] = agent
    app["session_tasks"] = {}

    app.router.add_post("/sessions", handle_start_session)
    app.router.add_get("/events", handle_events_sse)
    app.router.add_post("/messages", handle_reply_message)
    app.router.add_get("/healthz", handle_healthz)

    # Origin policy. With no --allow-origin the server serves local
    # subscribers, which send no Origin header, and refuses any browser
    # origin. See http_safety.OriginPolicy.
    policy = OriginPolicy(allow_origins)
    app["origin_policy"] = policy
    app.middlewares.append(make_origin_middleware(policy))

    # A ceiling on how fast one client can post to /messages and /sessions.
    # The reply endpoint because a reply token is guessed by trying, and the
    # session endpoint because each call starts an agent run. The event stream
    # is not rate limited: it is bounded by MAX_SUBSCRIBERS instead, and a
    # screen reader reconnecting after a dropped connection should not be made
    # to wait.
    app["rate_limiter"] = RateLimiter()

    return app


def _rate_limited(request: web.Request) -> web.Response | None:
    """A 429 response when this client has had its share, otherwise None."""
    limiter: RateLimiter | None = request.app.get("rate_limiter")
    if limiter is None:
        return None
    client = request.remote or ""
    if limiter.check(client):
        return None
    retry_after = limiter.retry_after(client)
    logger.warning(
        "Rate limit reached for %s on %s; refusing for %ds.",
        safe_for_log(client), safe_for_log(request.path), retry_after,
    )
    return web.json_response(
        {"error": "too many requests"},
        status=429,
        headers={"Retry-After": str(retry_after)},
    )


#: Built by _build_app and shared with every producer that reuses this
#: server. Replaced when --allow-origin names an origin.
_DEFAULT_ORIGIN_POLICY = OriginPolicy()

#: The middleware the other reference producers import. It refuses a request
#: carrying a browser Origin unless that origin was named explicitly, and
#: allows a request with no Origin, which is what every local subscriber
#: sends. See http_safety.OriginPolicy for why.
_cors_middleware = make_origin_middleware(_DEFAULT_ORIGIN_POLICY)


def _cors_headers(request: web.Request) -> dict[str, str]:
    """
    Response headers for a request that the origin policy has already allowed.

    The middleware adds these to ordinary responses, but an SSE stream sends
    its headers from the handler, before the middleware sees a response to
    annotate, so the handler asks the policy directly. The policy echoes the
    one origin it was given rather than returning a wildcard, so a page from
    any other origin cannot read the stream.
    """
    policy: OriginPolicy = request.app.get("origin_policy", _DEFAULT_ORIGIN_POLICY)
    return policy.headers_for(request.headers.get("Origin"))


# === Request handlers ===

async def handle_start_session(request: web.Request) -> web.Response:
    """POST /sessions { "user_message": "..." } -> { "session_id": "..." }"""
    refused = _rate_limited(request)
    if refused is not None:
        return refused

    try:
        payload = await read_json_body(request)
    except BodyTooLarge as exc:
        return web.json_response({"error": str(exc)}, status=413)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)

    if not isinstance(payload, dict):
        return web.json_response(
            {"error": "body must be a JSON object"}, status=400
        )

    user_message = payload.get("user_message", "")
    if not isinstance(user_message, str) or not user_message.strip():
        return web.json_response(
            {"error": "user_message must be a non-empty string"}, status=400
        )

    user_id = payload.get("user_id")
    agent: AgentLoop = request.app["agent"]

    async def _run():
        try:
            await agent.run(user_message, user_id=user_id)
        except Exception as exc:
            logger.exception("Session failed: %s", exc)

    spawn_tracked(_run(), name=f"aaep-session-{user_id or 'anonymous'}")
    # Wait briefly for the first event to capture the session_id
    await asyncio.sleep(0.05)

    return web.json_response({
        "status": "started",
        "user_message": user_message,
    }, status=202)


async def handle_events_sse(request: web.Request) -> web.StreamResponse:
    """GET /events - Server-Sent Events stream of AAEP events."""
    response = web.StreamResponse(
        status=200,
        reason="OK",
        headers={
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            **_cors_headers(request),
        },
    )
    await response.prepare(request)

    broadcaster: EventBroadcaster = request.app["broadcaster"]
    try:
        queue = broadcaster.subscribe()
    except TooManySubscribers as exc:
        return web.json_response(
            {"error": str(exc)}, status=503, headers={"Retry-After": "5"}
        )
    logger.info("New SSE subscriber (total: %d)", broadcaster.subscriber_count)

    write_timeout = EventBroadcaster.WRITE_TIMEOUT_SECONDS

    async def write_bounded(payload: bytes) -> None:
        """
        Write to this subscriber, or give up on it.

        response.write waits for the transport to accept the bytes. A client
        that opens the stream and then stops reading lets the send buffer
        fill, and the write then waits for as long as that client likes, with
        this coroutine holding a subscriber slot the whole time. The timeout
        turns a stalled reader into a disconnect.
        """
        await asyncio.wait_for(response.write(payload), timeout=write_timeout)

    try:
        # Send a heartbeat comment so the client knows the connection is alive
        await write_bounded(b": connected\n\n")

        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=30.0)
            except asyncio.TimeoutError:
                # Nothing to send. Heartbeat to keep the connection alive, and
                # to notice a client that has gone away without saying so.
                try:
                    await write_bounded(b": heartbeat\n\n")
                except asyncio.TimeoutError:
                    logger.warning(
                        "Subscriber did not accept a heartbeat within %.0fs; "
                        "closing the connection.", write_timeout,
                    )
                    break
                except ConnectionResetError:
                    break
                continue

            payload = json.dumps(event, ensure_ascii=False)
            encoded = f"data: {payload}\n\n".encode("utf-8")
            if len(encoded) > MAX_EVENT_BYTES:
                # An event this large is a producer bug. Dropping it beats
                # asking every subscriber, including a screen reader, to
                # parse it.
                logger.error(
                    "Dropped event %s: %d bytes exceeds the %d byte limit.",
                    event.get("event_id"), len(encoded), MAX_EVENT_BYTES,
                )
                continue

            try:
                # SSE format: "data: <json>\n\n"
                await write_bounded(encoded)
            except asyncio.TimeoutError:
                logger.warning(
                    "Subscriber did not accept event %s within %.0fs; closing "
                    "the connection so the slot is free for a reader that "
                    "will.", event.get("event_id"), write_timeout,
                )
                break
            except ConnectionResetError:
                break

    except asyncio.CancelledError:
        # The subscriber went away or the server is shutting down. Either
        # way the finally block below releases the slot, which is the only
        # thing this handler owns.
        pass
    finally:
        broadcaster.unsubscribe(queue)
        logger.info("SSE subscriber disconnected (total: %d)",
                    broadcaster.subscriber_count)

    return response


async def handle_reply_message(request: web.Request) -> web.Response:
    """
    POST /messages - Receive confirmation.reply or clarification.reply.

    The body is read with a size and depth limit, then checked field by field
    before anything reaches the emitter. A refused reply gets a 4xx rather
    than a 200, so a subscriber can tell the difference between "your answer
    was recorded" and "your answer was discarded", which matters when the
    question was whether to perform an irreversible action.

    Rate limited, because a reply token is guessed by trying. The token is 16
    random bytes and guessing it is not feasible either way; the limit is here
    so the entropy is not the only thing in the way.
    """
    refused = _rate_limited(request)
    if refused is not None:
        return refused

    try:
        message = await read_json_body(request)
    except BodyTooLarge as exc:
        return web.json_response({"error": str(exc)}, status=413)
    except ValueError as exc:
        return web.json_response({"error": str(exc)}, status=400)

    if not isinstance(message, dict):
        return web.json_response(
            {"error": "body must be a JSON object"}, status=400
        )

    msg_type = message.get("type", "")
    reply_token = message.get("reply_token", "")
    session_id = message.get("session_id")

    if not isinstance(reply_token, str) or not reply_token:
        return web.json_response(
            {"error": "reply_token is required"}, status=400
        )
    if session_id is not None and not isinstance(session_id, str):
        return web.json_response(
            {"error": "session_id must be a string"}, status=400
        )

    emitter: AAEPEmitter = request.app["emitter"]

    if msg_type == "confirmation.reply":
        decision = message.get("decision", "")
        if decision not in ("accept", "reject"):
            return web.json_response(
                {"error": f"decision must be 'accept' or 'reject', got {decision!r}"},
                status=400,
            )
        accepted = emitter.submit_reply(
            reply_token, decision, session_id=session_id
        )
        if not accepted:
            return web.json_response(
                {"error": "reply not accepted: unknown, expired, already "
                          "answered, or for a different session"},
                status=409,
            )
        return web.json_response({"status": "received"})

    if msg_type == "clarification.reply":
        response = message.get("response")
        if response is None:
            return web.json_response(
                {"error": "response field required for clarification.reply"},
                status=400,
            )
        if not isinstance(response, (str, list)):
            return web.json_response(
                {"error": "response must be a string or an array of strings"},
                status=400,
            )
        if isinstance(response, str) and len(response) > 10_000:
            return web.json_response(
                {"error": "response is longer than 10000 characters"},
                status=413,
            )
        accepted = emitter.submit_reply(
            reply_token, str(response), session_id=session_id
        )
        if not accepted:
            return web.json_response(
                {"error": "reply not accepted: unknown, expired, already "
                          "answered, or for a different session"},
                status=409,
            )
        return web.json_response({"status": "received"})

    return web.json_response(
        {"error": f"unsupported message type: {msg_type}"}, status=400
    )


async def handle_healthz(request: web.Request) -> web.Response:
    """GET /healthz - liveness check."""
    broadcaster: EventBroadcaster = request.app["broadcaster"]
    return web.json_response({
        "status": "ok",
        "subscribers": broadcaster.subscriber_count,
        "aaep_version": "1.1.0",
    })


# === CLI entry point ===

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="aaep-minimal-producer",
        description="Run the AAEP minimal producer HTTP/SSE server",
    )
    parser.add_argument(
        "--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)"
    )
    parser.add_argument(
        "--port", type=int, default=8080, help="Bind port (default: 8080)"
    )
    parser.add_argument(
        "--allow-origin", action="append", default=[], metavar="ORIGIN",
        help=(
            "Permit a browser origin to reach this server, for example "
            "http://localhost:5173 when developing against the React "
            "subscriber. Repeatable. With none given, no browser origin is "
            "allowed and only local subscribers can connect."
        ),
    )
    parser.add_argument(
        "--log-level", default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level (default: INFO)",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(name)s [%(levelname)s] %(message)s",
    )

    app = _build_app(allow_origins=args.allow_origin)
    if args.allow_origin:
        logger.warning(
            "Allowing browser origins: %s. Anything served from one of "
            "these can read this agent's event stream and answer its "
            "confirmations.", ", ".join(args.allow_origin),
        )
    logger.info("Starting AAEP minimal producer on http://%s:%d", args.host, args.port)
    logger.info("Endpoints:")
    logger.info("  POST   /sessions   - start a session")
    logger.info("  GET    /events     - SSE event stream")
    logger.info("  POST   /messages   - reply messages")
    logger.info("  GET    /healthz    - health check")

    web.run_app(app, host=args.host, port=args.port, print=None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
