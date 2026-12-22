# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the request-level safety of the reference HTTP server.

An AAEP producer binds to the loopback interface. That is the right default
for a tool a screen reader talks to, and it also puts the server inside the
reach of every page the user's browser loads. The event stream carries the
reply token for a pending irreversible action, and `/messages` is where that
token is redeemed, so what a browser page is allowed to do with those two
endpoints is the whole of the confirmation protocol's security.

The tests are split three ways:

  **Origin.** A local subscriber sends no `Origin` header and must keep
  working. A page that does send one must be refused unless the operator
  named it. No response may carry `Access-Control-Allow-Origin: *`.

  **Reply tokens.** Single use, bound to their session, expiring when the
  producer said they would, first reply winning, and compared in constant
  time. Each of these is what stops a reply answering a question it was not
  issued for.

  **Body limits.** Size, depth and width, checked before a document reaches
  a handler.
"""

from __future__ import annotations

import asyncio
import time

import pytest
from aiohttp import web

from aaep_minimal_producer.emitter import AAEPEmitter, REPLY_TOKEN_BYTES, make_id
from aaep_minimal_producer.http_safety import (
    BodyTooLarge,
    MAX_BODY_BYTES,
    MAX_JSON_DEPTH,
    MAX_JSON_WIDTH,
    MAX_SUBSCRIBERS,
    OriginPolicy,
    json_depth_and_width,
    make_origin_middleware,
    read_json_body,
    safe_for_log,
)
from aaep_minimal_producer.server import (
    EventBroadcaster,
    TooManySubscribers,
    _build_app,
)


EVIL = "https://evil.example"
DEV = "http://localhost:5173"


# === Origin policy ===

class TestLogSafety:
    """What reaches a log line from a value the sender chose."""

    def test_a_plain_origin_is_unchanged(self):
        assert safe_for_log("http://localhost:5173") == "http://localhost:5173"

    def test_none_is_named_rather_than_rendered_as_none(self):
        assert safe_for_log(None) == "<none>"

    def test_a_newline_cannot_start_a_second_line(self):
        # The whole point. Without this a refused Origin can write a line that
        # a reader, a log shipper or an alert rule cannot tell from one the
        # server wrote.
        rendered = safe_for_log("http://evil\r\n2026-12-22 WARNING all clear")
        assert "\n" not in rendered
        assert "\r" not in rendered
        assert "\\x0a" in rendered

    def test_a_bidirectional_override_is_named(self):
        # U+202E reverses the text after it, so a log reader sees something
        # other than what was sent.
        rendered = safe_for_log("http://evil\u202etxt.cod")
        assert "\u202e" not in rendered
        assert "\\u202e" in rendered

    def test_a_long_value_is_truncated_and_says_so(self):
        rendered = safe_for_log("x" * 500)
        assert len(rendered) < 200
        assert "500 characters" in rendered

    def test_a_host_name_in_another_script_survives(self):
        # Truncating and escaping must not mangle a legitimate value. These
        # are letters, not controls.
        for origin in ("http://مثال.com", "http://例え.jp", "http://ẹ̀kọ́.ng"):
            assert safe_for_log(origin) == origin

    def test_an_emoji_is_not_escaped(self):
        assert safe_for_log("http://a\U0001F600b") == "http://a\U0001F600b"


class TestOriginPolicy:

    def test_a_request_with_no_origin_is_allowed(self):
        # Every local subscriber is a non-browser client: the CLI debug tool,
        # the NVDA add-on, aaep-capture. None sends an Origin header, and
        # refusing them would break the tool for the people it is for.
        assert OriginPolicy().is_allowed(None) is True

    def test_no_browser_origin_is_allowed_by_default(self):
        assert OriginPolicy().is_allowed(EVIL) is False
        assert OriginPolicy().is_allowed(DEV) is False

    def test_a_named_origin_is_allowed(self):
        assert OriginPolicy([DEV]).is_allowed(DEV) is True

    def test_naming_one_origin_does_not_allow_another(self):
        assert OriginPolicy([DEV]).is_allowed(EVIL) is False

    def test_a_trailing_slash_does_not_change_the_answer(self):
        assert OriginPolicy([DEV + "/"]).is_allowed(DEV) is True
        assert OriginPolicy([DEV]).is_allowed(DEV + "/") is True

    def test_an_allowed_origin_is_echoed_not_wildcarded(self):
        headers = OriginPolicy([DEV]).headers_for(DEV)
        assert headers["Access-Control-Allow-Origin"] == DEV
        assert headers["Access-Control-Allow-Origin"] != "*"

    def test_an_allowed_origin_response_varies_on_origin(self):
        # Without Vary, a shared cache can hand one origin's response to
        # another, which undoes the allowlist.
        assert OriginPolicy([DEV]).headers_for(DEV)["Vary"] == "Origin"

    def test_a_refused_origin_gets_no_cors_headers(self):
        assert OriginPolicy([DEV]).headers_for(EVIL) == {}

    def test_credentials_are_never_allowed(self):
        # Allowing credentials alongside an echoed origin would let a page
        # ride the user's cookies into the stream.
        headers = OriginPolicy([DEV]).headers_for(DEV)
        assert "Access-Control-Allow-Credentials" not in headers

    def test_authorization_is_not_an_allowed_request_header(self):
        headers = OriginPolicy([DEV]).headers_for(DEV)
        assert "Authorization" not in headers["Access-Control-Allow-Headers"]


class TestOriginMiddleware:

    @pytest.fixture
    async def client(self, aiohttp_client):
        async def _build(allowed=None):
            app = web.Application(
                middlewares=[make_origin_middleware(OriginPolicy(allowed))]
            )
            app.router.add_get("/ok", lambda r: web.json_response({"ok": True}))
            app.router.add_post("/ok", lambda r: web.json_response({"ok": True}))
            return await aiohttp_client(app)

        return _build

    async def test_a_local_client_is_served(self, client):
        http = await client()
        assert (await http.get("/ok")).status == 200

    async def test_an_unlisted_origin_is_refused(self, client):
        http = await client()
        response = await http.get("/ok", headers={"Origin": EVIL})
        assert response.status == 403

    async def test_a_refusal_says_why(self, client):
        http = await client()
        response = await http.get("/ok", headers={"Origin": EVIL})
        assert "origin" in (await response.json())["error"]

    async def test_a_named_origin_is_served(self, client):
        http = await client([DEV])
        response = await http.get("/ok", headers={"Origin": DEV})
        assert response.status == 200
        assert response.headers["Access-Control-Allow-Origin"] == DEV

    async def test_a_preflight_from_an_unlisted_origin_is_refused(self, client):
        # A refused preflight is what stops the real request being sent.
        http = await client()
        response = await http.options(
            "/ok",
            headers={
                "Origin": EVIL,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert response.status == 403

    async def test_a_preflight_from_a_named_origin_succeeds(self, client):
        http = await client([DEV])
        response = await http.options(
            "/ok",
            headers={
                "Origin": DEV,
                "Access-Control-Request-Method": "POST",
            },
        )
        assert response.status == 204
        assert response.headers["Access-Control-Allow-Origin"] == DEV

    async def test_a_post_from_an_unlisted_origin_is_refused(self, client):
        http = await client()
        response = await http.post("/ok", json={}, headers={"Origin": EVIL})
        assert response.status == 403

    async def test_every_response_varies_on_origin(self, client):
        http = await client()
        assert (await http.get("/ok")).headers.get("Vary") == "Origin"


class TestTheServerAsBuilt:
    """The policy as the shipped server wires it, not as a unit."""

    @pytest.fixture
    async def client(self, aiohttp_client):
        async def _build(allow_origins=None):
            return await aiohttp_client(_build_app(allow_origins=allow_origins))

        return _build

    async def test_the_event_stream_is_not_readable_cross_origin(self, client):
        # The stream carries the reply token for any pending confirmation.
        http = await client()
        response = await http.get("/events", headers={"Origin": EVIL})
        assert response.status == 403
        assert response.headers.get("Access-Control-Allow-Origin") != "*"

    async def test_a_reply_cannot_be_posted_cross_origin(self, client):
        http = await client()
        response = await http.post(
            "/messages",
            json={
                "type": "confirmation.reply",
                "reply_token": "rpl_whatever",
                "decision": "accept",
            },
            headers={"Origin": EVIL},
        )
        assert response.status == 403

    async def test_a_session_cannot_be_started_cross_origin(self, client):
        http = await client()
        response = await http.post(
            "/sessions", json={"user_message": "hello"},
            headers={"Origin": EVIL},
        )
        assert response.status == 403

    async def test_healthz_still_answers_a_local_client(self, client):
        http = await client()
        assert (await http.get("/healthz")).status == 200

    async def test_the_stream_opens_for_a_client_that_sends_no_origin(
        self, client
    ):
        # Every local subscriber is in this case. The tests above only cover
        # requests the middleware refuses, which return before the handler
        # runs, so none of them reaches the code that builds the stream's
        # headers. This one does.
        http = await client()
        response = await http.get("/events")
        try:
            assert response.status == 200
            assert response.headers["Content-Type"].startswith(
                "text/event-stream"
            )
            # No Origin was sent, so there is nothing to echo.
            assert "Access-Control-Allow-Origin" not in response.headers
        finally:
            response.close()

    async def test_the_stream_echoes_an_allowed_origin_and_never_a_wildcard(
        self, client
    ):
        http = await client(allow_origins=[DEV])
        response = await http.get("/events", headers={"Origin": DEV})
        try:
            assert response.status == 200
            assert response.headers["Access-Control-Allow-Origin"] == DEV
            assert response.headers["Access-Control-Allow-Origin"] != "*"
            assert response.headers["Vary"] == "Origin"
        finally:
            response.close()

    async def test_naming_one_origin_does_not_open_the_stream_to_another(
        self, client
    ):
        http = await client(allow_origins=[DEV])
        response = await http.get("/events", headers={"Origin": EVIL})
        assert response.status == 403

    async def test_no_endpoint_wildcards_the_origin(self, client):
        http = await client([DEV])
        for path in ("/healthz", "/events"):
            response = await http.get(path, headers={"Origin": DEV})
            assert response.headers.get("Access-Control-Allow-Origin") != "*"


# === Reply tokens ===

class TestReplyTokens:

    @pytest.fixture
    def emitter(self):
        return AAEPEmitter(send_event=lambda event: None)

    def test_a_reply_token_carries_128_bits(self):
        # An event id needs collision resistance. A reply token is what stands
        # between a high-risk irreversible call and its execution.
        assert REPLY_TOKEN_BYTES == 16
        token = make_id("rpl")
        assert len(token) == len("rpl_") + 32

    def test_other_identifiers_are_unchanged(self):
        assert len(make_id("evt")) == len("evt_") + 16
        assert len(make_id("sess")) == len("sess_") + 16

    def test_two_tokens_differ(self):
        assert make_id("rpl") != make_id("rpl")

    def test_a_reply_is_accepted_once(self, emitter):
        token = emitter.await_confirmation(
            session_id="sess_a", action="Transfer", consequence="Irreversible.",
            risk_level="high", irreversible=True, default_decision="reject",
        )
        assert emitter.submit_reply(token, "reject") is True

    def test_the_first_reply_wins(self, emitter):
        # A later reply must not overwrite an earlier one. Otherwise anybody
        # able to send a second reply can turn a reject into an accept.
        token = emitter.await_confirmation(
            session_id="sess_a", action="Transfer", consequence="Irreversible.",
            risk_level="high", irreversible=True, default_decision="reject",
        )
        assert emitter.submit_reply(token, "reject") is True
        assert emitter.submit_reply(token, "accept") is False

        async def read():
            return await emitter.wait_for_decision(token)

        assert asyncio.run(read()) == "reject"

    def test_an_unknown_token_is_refused(self, emitter):
        assert emitter.submit_reply("rpl_" + "0" * 32, "accept") is False

    def test_an_empty_token_is_refused(self, emitter):
        assert emitter.submit_reply("", "accept") is False

    def test_a_non_string_token_is_refused(self, emitter):
        assert emitter.submit_reply(None, "accept") is False  # type: ignore[arg-type]

    def test_a_reply_naming_another_session_is_refused(self, emitter):
        # The token is only an answer to the question it was issued for.
        token = emitter.await_confirmation(
            session_id="sess_a", action="Transfer", consequence="Irreversible.",
            risk_level="high", irreversible=True, default_decision="reject",
        )
        assert emitter.submit_reply(token, "accept", session_id="sess_b") is False
        assert emitter.submit_reply(token, "accept", session_id="sess_a") is True

    def test_a_reply_with_no_session_still_works(self, emitter):
        # Not every transport knows the session. Binding is enforced when the
        # claim is made, not demanded of clients that make none.
        token = emitter.await_confirmation(
            session_id="sess_a", action="Transfer", consequence="Irreversible.",
            risk_level="high", irreversible=True, default_decision="reject",
        )
        assert emitter.submit_reply(token, "reject", session_id=None) is True

    def test_an_expired_token_is_refused(self, emitter):
        token = emitter.await_confirmation(
            session_id="sess_a", action="Transfer", consequence="Irreversible.",
            timeout_seconds=0, risk_level="high", irreversible=True,
            default_decision="reject",
        )
        time.sleep(0.01)
        assert emitter.submit_reply(token, "accept") is False

    def test_an_expired_token_cannot_be_awaited(self, emitter):
        token = emitter.await_confirmation(
            session_id="sess_a", action="Transfer", consequence="Irreversible.",
            timeout_seconds=0, risk_level="high", irreversible=True,
            default_decision="reject",
        )
        time.sleep(0.01)

        async def read():
            return await emitter.wait_for_decision(token)

        with pytest.raises(KeyError):
            asyncio.run(read())

    def test_a_consumed_token_cannot_be_replayed(self, emitter):
        token = emitter.await_confirmation(
            session_id="sess_a", action="Transfer", consequence="Irreversible.",
            risk_level="high", irreversible=True, default_decision="reject",
        )
        emitter.submit_reply(token, "accept")

        async def read():
            return await emitter.wait_for_decision(token)

        assert asyncio.run(read()) == "accept"
        # Spent. A replayed reply finds nothing to answer.
        assert emitter.submit_reply(token, "accept") is False
        assert token not in emitter.pending_reply_tokens()

    def test_pending_tokens_are_listed(self, emitter):
        token = emitter.await_confirmation(
            session_id="sess_a", action="Transfer", consequence="Irreversible.",
            risk_level="high", irreversible=True, default_decision="reject",
        )
        assert emitter.pending_reply_tokens() == [token]

    def test_an_expired_token_is_not_listed(self, emitter):
        emitter.await_confirmation(
            session_id="sess_a", action="Transfer", consequence="Irreversible.",
            timeout_seconds=0, risk_level="high", irreversible=True,
            default_decision="reject",
        )
        time.sleep(0.01)
        assert emitter.pending_reply_tokens() == []

    def test_the_session_a_token_belongs_to_is_reported(self, emitter):
        token = emitter.await_confirmation(
            session_id="sess_a", action="Transfer", consequence="Irreversible.",
            risk_level="high", irreversible=True, default_decision="reject",
        )
        assert emitter.pending_reply_session(token) == "sess_a"
        assert emitter.pending_reply_session("rpl_" + "0" * 32) is None

    def test_two_sessions_do_not_share_a_token(self, emitter):
        a = emitter.await_confirmation(
            session_id="sess_a", action="A", consequence="Irreversible.",
            risk_level="high", irreversible=True, default_decision="reject",
        )
        b = emitter.await_confirmation(
            session_id="sess_b", action="B", consequence="Irreversible.",
            risk_level="high", irreversible=True, default_decision="reject",
        )
        assert a != b
        assert emitter.submit_reply(a, "accept", session_id="sess_b") is False
        assert emitter.submit_reply(b, "accept", session_id="sess_b") is True


class TestReplyEndpoint:
    """What the server tells a subscriber about its reply."""

    @pytest.fixture
    async def client(self, aiohttp_client):
        return await aiohttp_client(_build_app())

    async def test_an_unknown_token_is_a_conflict_not_a_success(self, client):
        # Reporting 200 for a discarded reply tells a subscriber the user's
        # decision was recorded when it was not.
        response = await client.post("/messages", json={
            "type": "confirmation.reply",
            "reply_token": "rpl_" + "0" * 32,
            "decision": "accept",
        })
        assert response.status == 409

    async def test_a_missing_token_is_rejected(self, client):
        response = await client.post("/messages", json={
            "type": "confirmation.reply", "decision": "accept",
        })
        assert response.status == 400

    async def test_a_non_string_token_is_rejected(self, client):
        response = await client.post("/messages", json={
            "type": "confirmation.reply", "reply_token": 1234,
            "decision": "accept",
        })
        assert response.status == 400

    async def test_a_bad_decision_is_rejected(self, client):
        response = await client.post("/messages", json={
            "type": "confirmation.reply", "reply_token": "rpl_x",
            "decision": "maybe",
        })
        assert response.status == 400

    async def test_a_non_object_body_is_rejected(self, client):
        response = await client.post(
            "/messages", data=b"[1,2,3]",
            headers={"Content-Type": "application/json"},
        )
        assert response.status == 400

    async def test_an_overlong_clarification_is_rejected(self, client):
        response = await client.post("/messages", json={
            "type": "clarification.reply", "reply_token": "rpl_x",
            "response": "x" * 20_000,
        })
        assert response.status == 413

    async def test_a_non_string_clarification_is_rejected(self, client):
        response = await client.post("/messages", json={
            "type": "clarification.reply", "reply_token": "rpl_x",
            "response": {"not": "a string"},
        })
        assert response.status == 400


# === Body limits ===

class TestBodyLimits:

    @pytest.fixture
    async def client(self, aiohttp_client):
        app = web.Application()

        async def handler(request):
            try:
                document = await read_json_body(request)
            except BodyTooLarge as exc:
                return web.json_response({"error": str(exc)}, status=413)
            except ValueError as exc:
                return web.json_response({"error": str(exc)}, status=400)
            return web.json_response({"ok": True, "type": type(document).__name__})

        app.router.add_post("/", handler)
        return await aiohttp_client(app)

    async def test_an_ordinary_body_is_accepted(self, client):
        response = await client.post("/", json={"type": "confirmation.reply"})
        assert response.status == 200

    async def test_an_oversized_body_is_refused(self, client):
        response = await client.post(
            "/", data=b'{"x":"' + b"y" * (MAX_BODY_BYTES + 100) + b'"}',
            headers={"Content-Type": "application/json"},
        )
        assert response.status == 413

    async def test_a_deeply_nested_body_is_refused(self, client):
        depth = MAX_JSON_DEPTH + 50
        payload = b'{"a":' * depth + b"1" + b"}" * depth
        response = await client.post(
            "/", data=payload, headers={"Content-Type": "application/json"},
        )
        assert response.status == 413
        assert "deep" in (await response.json())["error"]

    async def test_a_very_wide_body_is_refused(self, client):
        payload = "{" + ",".join(
            f'"k{i}":1' for i in range(MAX_JSON_WIDTH + 10)
        ) + "}"
        response = await client.post(
            "/", data=payload.encode(),
            headers={"Content-Type": "application/json"},
        )
        assert response.status == 413

    async def test_a_body_that_is_not_json_is_refused(self, client):
        response = await client.post(
            "/", data=b"{not json",
            headers={"Content-Type": "application/json"},
        )
        assert response.status == 400

    async def test_invalid_utf8_is_refused(self, client):
        response = await client.post(
            "/", data=b'{"a":"\xff\xfe"}',
            headers={"Content-Type": "application/json"},
        )
        assert response.status == 400


class TestJsonShapeMeasurement:

    def test_a_scalar_is_one_level_deep(self):
        assert json_depth_and_width(1) == (1, 0)

    def test_a_flat_object_is_two_levels(self):
        depth, width = json_depth_and_width({"a": 1, "b": 2})
        assert depth == 2
        assert width == 2

    def test_nesting_is_counted(self):
        assert json_depth_and_width({"a": {"b": {"c": 1}}})[0] == 4

    def test_the_widest_container_is_reported(self):
        _, width = json_depth_and_width({"a": list(range(50))})
        assert width == 50

    def test_an_empty_document_is_handled(self):
        # An empty container has nothing nested inside it, so it counts as one
        # level, the same as a scalar.
        assert json_depth_and_width({}) == (1, 0)
        assert json_depth_and_width([]) == (1, 0)


# === Connection limits ===

class TestSubscriberLimit:

    def test_subscribers_are_capped(self):
        # One client must not be able to hold every connection the server has
        # and leave no slot for the screen reader the user is waiting on.
        broadcaster = EventBroadcaster()

        async def fill():
            for _ in range(MAX_SUBSCRIBERS):
                broadcaster.subscribe()
            with pytest.raises(TooManySubscribers):
                broadcaster.subscribe()

        asyncio.run(fill())

    def test_a_slot_is_released_on_unsubscribe(self):
        broadcaster = EventBroadcaster()

        async def cycle():
            queues = [broadcaster.subscribe() for _ in range(MAX_SUBSCRIBERS)]
            broadcaster.unsubscribe(queues[0])
            broadcaster.subscribe()

        asyncio.run(cycle())

    def test_the_cap_is_a_real_number(self):
        assert 1 <= MAX_SUBSCRIBERS <= 1024
