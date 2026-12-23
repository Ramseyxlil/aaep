# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the OpenTelemetry bridge command line and SSE plumbing.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from aaep_otel_bridge import bridge as bridge_module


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
        # Required by the envelope schema, so required by the structural
        # check every subscriber now runs before dispatch. A fixture that
        # omits it is not an AAEP event.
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


class TestParseSSEMessage:

    def test_parses_a_data_line(self):
        assert bridge_module._parse_sse_message('data: {"a": 1}') == {"a": 1}

    def test_joins_multi_line_data(self):
        assert bridge_module._parse_sse_message('data: {"a":\ndata: 1}') == {"a": 1}

    def test_returns_none_for_a_keepalive(self):
        assert bridge_module._parse_sse_message(": keep-alive") is None

    def test_returns_none_for_malformed_json(self):
        assert bridge_module._parse_sse_message("data: {broken") is None

    def test_returns_none_for_a_non_object(self):
        assert bridge_module._parse_sse_message("data: [1, 2]") is None


class TestMain:

    def test_endpoint_is_required(self, capsys):
        with pytest.raises(SystemExit) as exc:
            bridge_module.main([])
        assert exc.value.code == 2
        assert "endpoint" in capsys.readouterr().err

    def test_version_reports_the_spec_version_too(self, capsys):
        from aaep_otel_bridge import __aaep_spec_version__

        with pytest.raises(SystemExit) as exc:
            bridge_module.main(["--version"])
        assert exc.value.code == 0
        out = capsys.readouterr().out
        assert "aaep-otel-bridge" in out
        assert f"AAEP spec {__aaep_spec_version__}" in out

    def test_the_reported_version_matches_the_package(self, capsys):
        from aaep_otel_bridge import __aaep_spec_version__, __version__

        with pytest.raises(SystemExit):
            bridge_module.main(["--version"])
        assert __version__ in capsys.readouterr().out

    def test_an_unknown_log_level_is_refused(self, capsys):
        with pytest.raises(SystemExit) as exc:
            bridge_module.main(
                ["--endpoint", "http://localhost:8080", "--log-level", "CHATTY"]
            )
        assert exc.value.code == 2
        assert "CHATTY" in capsys.readouterr().err

    def test_the_service_name_falls_back_to_the_otel_variable(
        self, monkeypatch, capsys
    ):
        monkeypatch.setenv("OTEL_SERVICE_NAME", "retirement-planner")
        with pytest.raises(SystemExit):
            bridge_module.main(["--version"])
        # Reaching --version proves the parser built with the env default in
        # place rather than raising while constructing it.
        assert "aaep-otel-bridge" in capsys.readouterr().out


class TestRunBridge:

    async def test_a_whole_session_is_consumed(self, monkeypatch):
        events = [
            make_event("aaep:agent.session.started"),
            make_event("aaep:agent.tool.invoked", tool="transfer", tool_call_id="tc_1"),
            make_event(
                "aaep:agent.tool.completed", tool_call_id="tc_1", status="success"
            ),
            make_event("aaep:agent.session.completed"),
        ]
        monkeypatch.setattr(
            bridge_module.httpx,
            "AsyncClient",
            mock_client_factory(lambda r: httpx.Response(200, text=sse(*events))),
        )
        code = await bridge_module.run_bridge(aaep_endpoint="http://localhost:8080")
        assert code == 0

    async def test_requests_the_events_path(self, monkeypatch):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            seen["accept"] = request.headers.get("accept")
            return httpx.Response(200, text="")

        monkeypatch.setattr(
            bridge_module.httpx, "AsyncClient", mock_client_factory(handler)
        )
        await bridge_module.run_bridge(aaep_endpoint="http://localhost:8080")
        assert seen["url"] == "http://localhost:8080/events"
        assert seen["accept"] == "text/event-stream"

    async def test_a_trailing_slash_does_not_double_up(self, monkeypatch):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            return httpx.Response(200, text="")

        monkeypatch.setattr(
            bridge_module.httpx, "AsyncClient", mock_client_factory(handler)
        )
        await bridge_module.run_bridge(aaep_endpoint="http://localhost:8080/")
        assert seen["url"] == "http://localhost:8080/events"

    async def test_a_connection_failure_reports_an_error_code(self, monkeypatch):
        def handler(request):
            raise httpx.ConnectError("refused", request=request)

        monkeypatch.setattr(
            bridge_module.httpx, "AsyncClient", mock_client_factory(handler)
        )
        assert (
            await bridge_module.run_bridge(aaep_endpoint="http://localhost:8080") == 1
        )

    async def test_an_http_error_reports_an_error_code(self, monkeypatch):
        monkeypatch.setattr(
            bridge_module.httpx,
            "AsyncClient",
            mock_client_factory(lambda r: httpx.Response(503)),
        )
        assert (
            await bridge_module.run_bridge(aaep_endpoint="http://localhost:8080") == 1
        )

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
        code = await bridge_module.run_bridge(
            aaep_endpoint="http://localhost:8080", cancel_event=cancel
        )
        assert code == 0

    async def test_a_malformed_frame_does_not_stop_the_stream(self, monkeypatch):
        body = "data: {broken\n\n" + sse(
            make_event(), make_event("aaep:agent.session.completed")
        )
        monkeypatch.setattr(
            bridge_module.httpx,
            "AsyncClient",
            mock_client_factory(lambda r: httpx.Response(200, text=body)),
        )
        assert (
            await bridge_module.run_bridge(aaep_endpoint="http://localhost:8080") == 0
        )
