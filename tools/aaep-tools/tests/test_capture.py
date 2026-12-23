# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for aaep-capture.

A capture is what somebody sends with a bug report, and what a maintainer
replays to see the problem. Two things have to hold or the capture is worse
than useless:

  every event that arrived is written, byte for byte, with tone marks and
  non-ASCII text intact. A capture that silently mangles a Yoruba summary
  turns a reproducible accessibility bug into a wild goose chase

  the file is valid JSONL at all times, flushed after each line, so a
  capture interrupted with Ctrl-C is still readable up to the last event
"""

from __future__ import annotations

import io
import json

import httpx
import pytest

from aaep_tools import capture as capture_module
from aaep_tools.capture import _matches_filters, _parse_sse_message, capture_stream


# Captured before any test patches httpx.AsyncClient, which is the module
# object itself.
_REAL_ASYNC_CLIENT = httpx.AsyncClient


def make_event(**overrides):
    event = {
        "@context": "https://aaep-protocol.org/context/v1",
        "aaep_version": "1.0.0",
        "type": "aaep:agent.session.started",
        "event_id": "evt_8a3f5b22c91e4d7a",
        "session_id": "sess_2c91a7b4d23f1e88",
        "sequence_number": 0,
        "timestamp": "2026-06-30T14:22:11.342Z",
        "producer": {
            "agent_id": "capture-tests",
            "agent_version": "1.0.3",
            "agent_name": "Capture tests",
        },
        "urgency": "normal",
        "verbosity": "normal",
        "summary_normal": "Something happened.",
    }
    event.update(overrides)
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


def serving(monkeypatch, body):
    monkeypatch.setattr(
        capture_module.httpx,
        "AsyncClient",
        mock_client_factory(lambda r: httpx.Response(200, text=body)),
    )


def lines(sink: io.StringIO) -> list[dict]:
    return [json.loads(line) for line in sink.getvalue().split("\n") if line]


# === SSE parsing ===

class TestParseSSEMessage:

    def test_parses_a_data_line(self):
        assert _parse_sse_message('data: {"a": 1}') == {"a": 1}

    def test_joins_multi_line_data(self):
        assert _parse_sse_message('data: {"a":\ndata: 1}') == {"a": 1}

    def test_ignores_the_event_field(self):
        assert _parse_sse_message('event: aaep\ndata: {"a": 1}') == {"a": 1}

    def test_returns_none_for_a_keepalive(self):
        assert _parse_sse_message(": keepalive") is None

    def test_returns_none_for_malformed_json(self):
        assert _parse_sse_message("data: {broken") is None

    def test_returns_none_for_a_non_object(self):
        assert _parse_sse_message("data: [1, 2]") is None
        assert _parse_sse_message("data: 42") is None


# === Filters ===

class TestFilters:

    def test_no_filters_captures_everything(self):
        assert _matches_filters(
            make_event(),
            filter_types=None,
            filter_urgency=None,
            filter_session=None,
        )

    def test_an_exact_type_matches(self):
        assert _matches_filters(
            make_event(),
            filter_types={"aaep:agent.session.started"},
            filter_urgency=None,
            filter_session=None,
        )

    def test_a_type_suffix_matches(self):
        # So somebody can write --filter-type tool.invoked rather than the
        # full aaep:agent.tool.invoked.
        assert _matches_filters(
            make_event(type="aaep:agent.tool.invoked"),
            filter_types={"tool.invoked"},
            filter_urgency=None,
            filter_session=None,
        )

    def test_a_non_matching_type_is_skipped(self):
        assert not _matches_filters(
            make_event(),
            filter_types={"aaep:agent.session.completed"},
            filter_urgency=None,
            filter_session=None,
        )

    def test_urgency_filters(self):
        assert _matches_filters(
            make_event(urgency="critical"),
            filter_types=None,
            filter_urgency="critical",
            filter_session=None,
        )
        assert not _matches_filters(
            make_event(urgency="normal"),
            filter_types=None,
            filter_urgency="critical",
            filter_session=None,
        )

    def test_session_filters(self):
        assert _matches_filters(
            make_event(),
            filter_types=None,
            filter_urgency=None,
            filter_session="sess_2c91a7b4d23f1e88",
        )
        assert not _matches_filters(
            make_event(session_id="sess_other"),
            filter_types=None,
            filter_urgency=None,
            filter_session="sess_2c91a7b4d23f1e88",
        )

    def test_filters_combine_with_and(self):
        event = make_event(urgency="critical")
        assert _matches_filters(
            event,
            filter_types={"session.started"},
            filter_urgency="critical",
            filter_session="sess_2c91a7b4d23f1e88",
        )
        assert not _matches_filters(
            event,
            filter_types={"session.started"},
            filter_urgency="normal",
            filter_session="sess_2c91a7b4d23f1e88",
        )

    def test_an_event_with_no_type_does_not_match_a_type_filter(self):
        event = make_event()
        del event["type"]
        assert not _matches_filters(
            event,
            filter_types={"session.started"},
            filter_urgency=None,
            filter_session=None,
        )


# === Capturing ===

class TestCaptureStream:

    async def test_writes_one_json_object_per_line(self, monkeypatch):
        events = [make_event(sequence_number=i) for i in range(3)]
        serving(monkeypatch, sse(*events))
        sink = io.StringIO()
        count, reason = await capture_stream("http://localhost:8080", sink)
        assert count == 3
        assert reason == "connection_lost"
        assert [e["sequence_number"] for e in lines(sink)] == [0, 1, 2]

    async def test_the_capture_round_trips_exactly(self, monkeypatch):
        # Byte for byte, not merely equal after some normalisation.
        events = [make_event(sequence_number=i) for i in range(3)]
        serving(monkeypatch, sse(*events))
        sink = io.StringIO()
        await capture_stream("http://localhost:8080", sink)
        assert lines(sink) == events

    async def test_non_ascii_text_is_not_escaped(self, monkeypatch):
        # ẹ in a file somebody is meant to read while debugging a Yoruba
        # announcement is unreadable, and unusable as a paste-back test case.
        event = make_event(summary_normal="Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ")
        serving(monkeypatch, sse(event))
        sink = io.StringIO()
        await capture_stream("http://localhost:8080", sink)
        assert "Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ" in sink.getvalue()
        assert lines(sink)[0]["summary_normal"] == "Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ"

    async def test_requests_the_events_path(self, monkeypatch):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            seen["accept"] = request.headers.get("accept")
            return httpx.Response(200, text="")

        monkeypatch.setattr(
            capture_module.httpx, "AsyncClient", mock_client_factory(handler)
        )
        await capture_stream("http://localhost:8080", io.StringIO())
        assert seen["url"] == "http://localhost:8080/events"
        assert seen["accept"] == "text/event-stream"

    async def test_a_trailing_slash_does_not_double_up(self, monkeypatch):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            return httpx.Response(200, text="")

        monkeypatch.setattr(
            capture_module.httpx, "AsyncClient", mock_client_factory(handler)
        )
        await capture_stream("http://localhost:8080/", io.StringIO())
        assert seen["url"] == "http://localhost:8080/events"

    async def test_stops_at_max_events(self, monkeypatch):
        events = [make_event(sequence_number=i) for i in range(10)]
        serving(monkeypatch, sse(*events))
        sink = io.StringIO()
        count, reason = await capture_stream(
            "http://localhost:8080", sink, max_events=4
        )
        assert count == 4
        assert reason == "max_events"
        assert len(lines(sink)) == 4

    async def test_max_events_counts_captured_not_received(self, monkeypatch):
        # A filtered-out event must not use up one of the slots, or
        # --max-events 5 --filter-type tool.invoked returns fewer than five.
        events = [
            make_event(type="aaep:agent.progress.updated"),
            make_event(type="aaep:agent.tool.invoked"),
            make_event(type="aaep:agent.progress.updated"),
            make_event(type="aaep:agent.tool.invoked"),
        ]
        serving(monkeypatch, sse(*events))
        sink = io.StringIO()
        count, reason = await capture_stream(
            "http://localhost:8080",
            sink,
            max_events=2,
            filter_types={"tool.invoked"},
        )
        assert count == 2
        assert reason == "max_events"
        assert all(e["type"] == "aaep:agent.tool.invoked" for e in lines(sink))

    async def test_filters_are_applied_before_writing(self, monkeypatch):
        events = [
            make_event(urgency="normal"),
            make_event(urgency="critical"),
            make_event(urgency="normal"),
        ]
        serving(monkeypatch, sse(*events))
        sink = io.StringIO()
        count, _ = await capture_stream(
            "http://localhost:8080", sink, filter_urgency="critical"
        )
        assert count == 1
        assert lines(sink)[0]["urgency"] == "critical"

    async def test_a_keepalive_is_not_captured(self, monkeypatch):
        serving(monkeypatch, ": keepalive\n\n" + sse(make_event()))
        sink = io.StringIO()
        count, _ = await capture_stream("http://localhost:8080", sink)
        assert count == 1

    async def test_a_malformed_frame_is_skipped(self, monkeypatch):
        serving(monkeypatch, "data: {broken\n\n" + sse(make_event()))
        sink = io.StringIO()
        count, _ = await capture_stream("http://localhost:8080", sink)
        assert count == 1
        assert len(lines(sink)) == 1

    async def test_progress_is_reported_as_it_goes(self, monkeypatch):
        serving(monkeypatch, sse(*[make_event() for _ in range(3)]))
        seen = []
        await capture_stream(
            "http://localhost:8080",
            io.StringIO(),
            progress_callback=lambda captured, skipped: seen.append(
                (captured, skipped)
            ),
        )
        assert seen == [(1, 0), (2, 0), (3, 0)]

    async def test_progress_reports_skipped_events_too(self, monkeypatch):
        events = [
            make_event(urgency="normal"),
            make_event(urgency="critical"),
        ]
        serving(monkeypatch, sse(*events))
        seen = []
        await capture_stream(
            "http://localhost:8080",
            io.StringIO(),
            filter_urgency="critical",
            progress_callback=lambda captured, skipped: seen.append(
                (captured, skipped)
            ),
        )
        assert seen == [(1, 1)]

    async def test_each_line_is_flushed_as_it_is_written(self, monkeypatch):
        # A capture interrupted with Ctrl-C has to be readable up to the last
        # event, not empty because everything was still in a buffer.
        flushes = []

        class CountingSink(io.StringIO):
            def flush(self):
                flushes.append(len(self.getvalue().split("\n")) - 1)
                super().flush()

        serving(monkeypatch, sse(*[make_event() for _ in range(3)]))
        sink = CountingSink()
        await capture_stream("http://localhost:8080", sink)
        assert flushes == [1, 2, 3]

    async def test_a_connection_error_is_reported_rather_than_raised(
        self, monkeypatch
    ):
        def handler(request):
            raise httpx.ConnectError("refused", request=request)

        monkeypatch.setattr(
            capture_module.httpx, "AsyncClient", mock_client_factory(handler)
        )
        count, reason = await capture_stream("http://localhost:8080", io.StringIO())
        assert count == 0
        assert reason.startswith("connection_error")

    async def test_an_http_status_is_reported_rather_than_raised(
        self, monkeypatch
    ):
        monkeypatch.setattr(
            capture_module.httpx,
            "AsyncClient",
            mock_client_factory(lambda r: httpx.Response(503)),
        )
        count, reason = await capture_stream("http://localhost:8080", io.StringIO())
        assert count == 0
        assert reason == "http_503"

    async def test_an_empty_stream_captures_nothing_without_failing(
        self, monkeypatch
    ):
        serving(monkeypatch, "")
        sink = io.StringIO()
        count, reason = await capture_stream("http://localhost:8080", sink)
        assert count == 0
        assert reason == "connection_lost"
        assert sink.getvalue() == ""


# === Command line ===

class TestMain:

    def test_endpoint_is_required(self, capsys):
        with pytest.raises(SystemExit) as exc:
            capture_module.main([])
        assert exc.value.code == 2
        assert "endpoint" in capsys.readouterr().err

    def test_version_reports_the_spec_version_too(self, capsys):
        from aaep_tools import __aaep_spec_version__

        with pytest.raises(SystemExit) as exc:
            capture_module.main(["--version"])
        assert exc.value.code == 0
        out = capsys.readouterr().out
        assert "aaep-capture" in out
        assert f"AAEP spec {__aaep_spec_version__}" in out

    def test_the_reported_version_matches_the_package(self, capsys):
        from aaep_tools import __aaep_spec_version__, __version__

        with pytest.raises(SystemExit):
            capture_module.main(["--version"])
        assert __version__ in capsys.readouterr().out

    def test_an_unknown_urgency_is_refused(self, capsys):
        with pytest.raises(SystemExit) as exc:
            capture_module.main(
                ["--endpoint", "http://localhost:8080", "--filter-urgency", "loud"]
            )
        assert exc.value.code == 2
        assert "loud" in capsys.readouterr().err

    def test_captures_to_a_file(self, monkeypatch, tmp_path):
        events = [make_event(sequence_number=i) for i in range(2)]
        serving(monkeypatch, sse(*events))
        out = tmp_path / "capture.jsonl"
        code = capture_module.main(
            [
                "--endpoint",
                "http://localhost:8080",
                "--output",
                str(out),
                "--quiet",
            ]
        )
        assert code == 0
        written = [
            json.loads(line)
            for line in out.read_text(encoding="utf-8").split("\n")
            if line
        ]
        assert written == events

    def test_a_connection_failure_is_a_non_zero_exit(self, monkeypatch, tmp_path):
        def handler(request):
            raise httpx.ConnectError("refused", request=request)

        monkeypatch.setattr(
            capture_module.httpx, "AsyncClient", mock_client_factory(handler)
        )
        code = capture_module.main(
            [
                "--endpoint",
                "http://localhost:8080",
                "--output",
                str(tmp_path / "capture.jsonl"),
                "--quiet",
            ]
        )
        assert code != 0
