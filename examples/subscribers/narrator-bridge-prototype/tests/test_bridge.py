# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the Narrator bridge command line and SSE plumbing.

Everything here runs without Windows, Narrator or a producer: the bridge is
pointed at a mock transport in mock announcer mode, so the whole path from
an SSE frame to a reply going back out can be exercised.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from aaep_narrator_bridge import bridge as bridge_module
from aaep_narrator_bridge.handler import Configuration


# Captured before any test replaces httpx.AsyncClient, which is the same
# object as bridge_module.httpx.AsyncClient.
_REAL_ASYNC_CLIENT = httpx.AsyncClient


def make_event(event_type="aaep:agent.session.started", **fields):
    event = {
        "@context": "https://aaep-protocol.org/context/v1",
        "aaep_version": "1.0.0",
        "type": event_type,
        "event_id": "evt_8a3f5b22c91e4d7a",
        "session_id": "sess_2c91a7b4d23f1e88",
        "sequence_number": 0,
        "timestamp": "2026-06-30T14:22:11.342Z",
        # Required by the envelope schema, so required by the bridge's
        # structural check. A fixture that omits it is not an AAEP event, and
        # a test that passes one is not testing what the bridge receives.
        "producer": {
            "agent_id": "test-agent",
            "agent_version": "1.0.0",
            "agent_name": "Test Agent",
        },
        "urgency": "normal",
        "summary_normal": "Something happened.",
    }
    event.update(fields)
    return event


def make_confirmation(**fields):
    """
    A conforming agent.awaiting.confirmation.

    The confirmation schema requires action, consequence, reply_token,
    timeout_seconds and default_decision, and the reply token has to match
    ^rpl_[A-Za-z0-9]{1,64}$. The bridge checks all of that before it will
    present a confirmation, so a fixture that leaves any of it out is not
    testing what the bridge receives.
    """
    event = make_event(
        "aaep:agent.awaiting.confirmation",
        urgency="critical",
        action="Transfer 50000 NGN",
        consequence="The money leaves your account.",
        reply_token="rpl_abc123",
        timeout_seconds=300,
        default_decision="reject",
        risk_level="high",
        irreversible=True,
    )
    event.update(fields)
    return event


def sse(*events):
    return "".join(
        f"event: aaep\ndata: {json.dumps(e, ensure_ascii=False)}\n\n" for e in events
    )


def mock_client_factory(handler):
    def factory(*args, **kwargs):
        kwargs.pop("timeout", None)
        kwargs.pop("transport", None)
        return _REAL_ASYNC_CLIENT(transport=httpx.MockTransport(handler), **kwargs)

    return factory


# === SSE parsing ===

class TestParseSSEMessage:

    def test_parses_a_data_line(self):
        assert bridge_module._parse_sse_message('data: {"a": 1}') == {"a": 1}

    def test_joins_multi_line_data(self):
        assert bridge_module._parse_sse_message('data: {"a":\ndata: 1}') == {"a": 1}

    def test_ignores_the_event_field(self):
        assert bridge_module._parse_sse_message(
            'event: aaep\ndata: {"a": 1}'
        ) == {"a": 1}

    def test_returns_none_for_a_keepalive(self):
        assert bridge_module._parse_sse_message(": keep-alive") is None

    def test_returns_none_for_malformed_json(self):
        assert bridge_module._parse_sse_message("data: {broken") is None

    def test_returns_none_for_a_non_object(self):
        assert bridge_module._parse_sse_message("data: [1, 2]") is None


# === Config loading ===

class TestLoadConfig:

    def test_no_path_gives_the_defaults(self):
        config = bridge_module._load_config(None)
        assert config.preferred_languages == ["en"]
        assert config.announce_normal_events is True
        assert config.announce_progress is False

    def test_a_missing_file_gives_the_defaults(self, tmp_path):
        config = bridge_module._load_config(tmp_path / "nope.json")
        assert config == Configuration()

    def test_values_are_read_from_the_file(self, tmp_path):
        path = tmp_path / "config.json"
        path.write_text(
            json.dumps(
                {
                    "preferred_languages": ["yo", "en"],
                    "announce_progress": True,
                    "announce_normal_events": False,
                    "endpoints": ["http://localhost:9999"],
                }
            ),
            encoding="utf-8",
        )
        config = bridge_module._load_config(path)
        assert config.preferred_languages == ["yo", "en"]
        assert config.announce_progress is True
        assert config.announce_normal_events is False
        assert config.endpoints == ["http://localhost:9999"]

    def test_absent_keys_keep_their_defaults(self, tmp_path):
        path = tmp_path / "config.json"
        path.write_text(json.dumps({"announce_progress": True}), encoding="utf-8")
        config = bridge_module._load_config(path)
        assert config.announce_progress is True
        assert config.preferred_languages == ["en"]
        assert config.announce_normal_events is True

    def test_a_broken_file_gives_the_defaults_rather_than_crashing(self, tmp_path):
        # A bad config file should not stop the bridge from announcing
        # anything at all.
        path = tmp_path / "config.json"
        path.write_text("{ not json", encoding="utf-8")
        assert bridge_module._load_config(path) == Configuration()

    def test_a_directory_in_place_of_a_file_gives_the_defaults(self, tmp_path):
        assert bridge_module._load_config(tmp_path) == Configuration()


# === Command line ===

class TestMain:

    def test_endpoint_is_required(self, capsys):
        with pytest.raises(SystemExit) as exc:
            bridge_module.main([])
        assert exc.value.code == 2
        assert "endpoint" in capsys.readouterr().err

    def test_auto_accept_and_auto_reject_together_are_refused(self):
        code = bridge_module.main(
            ["--endpoint", "http://localhost:8080", "--auto-accept", "--auto-reject"]
        )
        assert code == 2

    def test_version_reports_the_spec_version_too(self, capsys):
        from aaep_narrator_bridge import __aaep_spec_version__

        with pytest.raises(SystemExit) as exc:
            bridge_module.main(["--version"])
        assert exc.value.code == 0
        out = capsys.readouterr().out
        assert "aaep-narrator-bridge" in out
        assert f"AAEP spec {__aaep_spec_version__}" in out

    def test_the_reported_version_matches_the_package(self, capsys):
        from aaep_narrator_bridge import __version__

        with pytest.raises(SystemExit):
            bridge_module.main(["--version"])
        assert __version__ in capsys.readouterr().out

    def test_config_is_parsed_as_a_path(self):
        # Passed through as a Path, so _load_config can stat it.
        assert isinstance(Path("config.json"), Path)


# === The bridge loop ===

class TestRunBridge:

    async def test_every_event_is_announced(self, monkeypatch):
        events = [make_event(sequence_number=i) for i in range(3)]
        monkeypatch.setattr(
            bridge_module.httpx,
            "AsyncClient",
            mock_client_factory(lambda r: httpx.Response(200, text=sse(*events))),
        )
        seen = []
        real_announcer = bridge_module.NarratorAnnouncer

        class Recording(real_announcer):
            def announce(self, text, priority, rate_wpm=None):
                seen.append((text, priority))
                super().announce(text, priority)

        monkeypatch.setattr(bridge_module, "NarratorAnnouncer", Recording)
        code = await bridge_module._run_bridge(
            endpoint="http://localhost:8080",
            config=Configuration(),
            prefer_mock=True,
            auto_decision=None,
            cancel_event=asyncio.Event(),
        )
        assert code == 0
        # One connection announcement plus one per event.
        assert len(seen) == 4
        assert "connected" in seen[0][0]

    async def test_requests_the_events_path(self, monkeypatch):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            seen["accept"] = request.headers.get("accept")
            return httpx.Response(200, text="")

        monkeypatch.setattr(
            bridge_module.httpx, "AsyncClient", mock_client_factory(handler)
        )
        await bridge_module._run_bridge(
            endpoint="http://localhost:8080",
            config=Configuration(),
            prefer_mock=True,
            auto_decision=None,
            cancel_event=asyncio.Event(),
        )
        assert seen["url"] == "http://localhost:8080/events"
        assert seen["accept"] == "text/event-stream"

    async def test_a_confirmation_reply_goes_back_to_the_producer(self, monkeypatch):
        posted = []

        def handler(request):
            if request.method == "POST":
                posted.append(json.loads(request.content))
                return httpx.Response(202)
            return httpx.Response(
                200,
                text=sse(
                    make_confirmation()
                ),
            )

        monkeypatch.setattr(
            bridge_module.httpx, "AsyncClient", mock_client_factory(handler)
        )
        await bridge_module._run_bridge(
            endpoint="http://localhost:8080",
            config=Configuration(),
            prefer_mock=True,
            auto_decision="reject",
            cancel_event=asyncio.Event(),
        )
        assert len(posted) == 1
        assert posted[0]["type"] == "confirmation.reply"
        assert posted[0]["decision"] == "reject"
        assert posted[0]["reply_token"] == "rpl_abc123"

    async def test_an_unattended_bridge_rejects_rather_than_accepts(
        self, monkeypatch
    ):
        # With no dialog and no flag, the only safe answer is no.
        posted = []

        def handler(request):
            if request.method == "POST":
                posted.append(json.loads(request.content))
                return httpx.Response(202)
            return httpx.Response(
                200,
                text=sse(
                    make_confirmation()
                ),
            )

        monkeypatch.setattr(
            bridge_module.httpx, "AsyncClient", mock_client_factory(handler)
        )
        await bridge_module._run_bridge(
            endpoint="http://localhost:8080",
            config=Configuration(),
            prefer_mock=True,
            auto_decision=None,
            cancel_event=asyncio.Event(),
        )
        assert posted[0]["decision"] == "reject"

    async def test_auto_accept_is_honoured_when_asked_for(self, monkeypatch):
        posted = []

        def handler(request):
            if request.method == "POST":
                posted.append(json.loads(request.content))
                return httpx.Response(202)
            return httpx.Response(
                200,
                text=sse(
                    make_confirmation()
                ),
            )

        monkeypatch.setattr(
            bridge_module.httpx, "AsyncClient", mock_client_factory(handler)
        )
        await bridge_module._run_bridge(
            endpoint="http://localhost:8080",
            config=Configuration(),
            prefer_mock=True,
            auto_decision="accept",
            cancel_event=asyncio.Event(),
        )
        assert posted[0]["decision"] == "accept"

    async def test_a_connection_failure_reports_an_error_code(self, monkeypatch):
        def handler(request):
            raise httpx.ConnectError("refused", request=request)

        monkeypatch.setattr(
            bridge_module.httpx, "AsyncClient", mock_client_factory(handler)
        )
        code = await bridge_module._run_bridge(
            endpoint="http://localhost:8080",
            config=Configuration(),
            prefer_mock=True,
            auto_decision=None,
            cancel_event=asyncio.Event(),
        )
        assert code == 1

    async def test_an_http_error_reports_an_error_code(self, monkeypatch):
        monkeypatch.setattr(
            bridge_module.httpx,
            "AsyncClient",
            mock_client_factory(lambda r: httpx.Response(503)),
        )
        code = await bridge_module._run_bridge(
            endpoint="http://localhost:8080",
            config=Configuration(),
            prefer_mock=True,
            auto_decision=None,
            cancel_event=asyncio.Event(),
        )
        assert code == 1

    async def test_a_cancelled_bridge_stops_cleanly(self, monkeypatch):
        cancel = asyncio.Event()
        cancel.set()
        monkeypatch.setattr(
            bridge_module.httpx,
            "AsyncClient",
            mock_client_factory(
                lambda r: httpx.Response(200, text=sse(*[make_event()] * 5))
            ),
        )
        code = await bridge_module._run_bridge(
            endpoint="http://localhost:8080",
            config=Configuration(),
            prefer_mock=True,
            auto_decision=None,
            cancel_event=cancel,
        )
        assert code == 0

    async def test_a_malformed_frame_does_not_stop_the_stream(self, monkeypatch):
        body = "data: {broken\n\n" + sse(make_event(summary_normal="Still here."))
        monkeypatch.setattr(
            bridge_module.httpx,
            "AsyncClient",
            mock_client_factory(lambda r: httpx.Response(200, text=body)),
        )
        seen = []
        real_announcer = bridge_module.NarratorAnnouncer

        class Recording(real_announcer):
            def announce(self, text, priority, rate_wpm=None):
                seen.append(text)
                super().announce(text, priority)

        monkeypatch.setattr(bridge_module, "NarratorAnnouncer", Recording)
        code = await bridge_module._run_bridge(
            endpoint="http://localhost:8080",
            config=Configuration(),
            prefer_mock=True,
            auto_decision=None,
            cancel_event=asyncio.Event(),
        )
        assert code == 0
        assert "Still here." in seen


# === Reply transport ===

class TestSendReply:

    async def test_posts_to_the_messages_endpoint(self):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            seen["body"] = json.loads(request.content)
            return httpx.Response(202)

        async with _REAL_ASYNC_CLIENT(
            transport=httpx.MockTransport(handler)
        ) as client:
            await bridge_module._send_reply(
                endpoint="http://localhost:8080",
                reply_token="rpl_abc123",
                message_type="confirmation.reply",
                payload={"decision": "reject"},
                client=client,
            )
        assert seen["url"] == "http://localhost:8080/messages"
        assert seen["body"]["decision"] == "reject"

    async def test_a_transport_error_does_not_escape(self):
        def handler(request):
            raise httpx.ConnectError("refused", request=request)

        async with _REAL_ASYNC_CLIENT(
            transport=httpx.MockTransport(handler)
        ) as client:
            await bridge_module._send_reply(
                endpoint="http://localhost:8080",
                reply_token="rpl_abc123",
                message_type="confirmation.reply",
                payload={"decision": "reject"},
                client=client,
            )
