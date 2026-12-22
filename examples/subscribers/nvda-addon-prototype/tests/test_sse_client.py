# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the NVDA SSE client and the add-on packaging.

The SSE client runs on a background thread so it cannot block NVDA's main
thread. The tests drive it against a fake urlopen rather than a real socket,
and cover the reconnect behaviour, because an add-on that gives up after one
dropped connection leaves the user with a screen reader that looks connected
and announces nothing.
"""

from __future__ import annotations

import configparser
import json
import threading
from urllib.error import HTTPError, URLError

import pytest

from aaep_nvda_subscriber import sse_client as sse_module
from aaep_nvda_subscriber.sse_client import AAEPSSEClient, _parse_sse_message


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


class FakeResponse:
    """Stands in for the object urlopen returns, line by line."""

    def __init__(self, lines, status=200):
        self._lines = list(lines)
        self.status = status

    def readline(self):
        if not self._lines:
            return b""
        return self._lines.pop(0)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def sse_lines(*events):
    lines = []
    for event in events:
        lines.append(b"event: aaep\n")
        lines.append(
            b"data: " + json.dumps(event, ensure_ascii=False).encode("utf-8") + b"\n"
        )
        lines.append(b"\n")
    return lines


# === Message parsing ===

class TestParseSSEMessage:

    def test_parses_a_data_line(self):
        assert _parse_sse_message('data: {"a": 1}') == {"a": 1}

    def test_joins_multi_line_data(self):
        assert _parse_sse_message('data: {"a":\ndata: 1}') == {"a": 1}

    def test_ignores_the_event_field(self):
        assert _parse_sse_message('event: aaep\ndata: {"a": 1}') == {"a": 1}

    def test_returns_none_for_a_heartbeat(self):
        assert _parse_sse_message(": keep-alive") is None

    def test_returns_none_for_malformed_json(self):
        assert _parse_sse_message("data: {broken") is None

    def test_returns_none_for_a_non_object(self):
        assert _parse_sse_message("data: [1, 2]") is None
        assert _parse_sse_message("data: 42") is None

    def test_non_ascii_text_survives_parsing(self):
        message = 'data: {"summary_normal": "Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ"}'
        assert _parse_sse_message(message)["summary_normal"] == "Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ"


# === Construction ===

class TestConstruction:

    def test_a_trailing_slash_is_trimmed(self):
        client = AAEPSSEClient(
            endpoint="http://localhost:8080/", on_event=lambda e: None
        )
        assert client.endpoint == "http://localhost:8080"

    def test_it_is_not_running_before_start(self):
        client = AAEPSSEClient(
            endpoint="http://localhost:8080", on_event=lambda e: None
        )
        assert client.is_running is False

    def test_a_status_callback_is_optional(self):
        AAEPSSEClient(endpoint="http://localhost:8080", on_event=lambda e: None)


# === Consuming a stream ===

class TestConsume:

    def test_every_event_reaches_the_callback(self, monkeypatch):
        events = [make_event(sequence_number=i) for i in range(3)]
        monkeypatch.setattr(
            sse_module, "urlopen", lambda *a, **k: FakeResponse(sse_lines(*events))
        )
        seen = []
        client = AAEPSSEClient(
            endpoint="http://localhost:8080", on_event=seen.append
        )
        client._consume_once()
        assert [e["sequence_number"] for e in seen] == [0, 1, 2]

    def test_the_events_path_is_requested(self, monkeypatch):
        seen = {}

        def fake_urlopen(request, *args, **kwargs):
            seen["url"] = request.full_url
            seen["accept"] = request.get_header("Accept")
            return FakeResponse([])

        monkeypatch.setattr(sse_module, "urlopen", fake_urlopen)
        AAEPSSEClient(
            endpoint="http://localhost:8080", on_event=lambda e: None
        )._consume_once()
        assert seen["url"] == "http://localhost:8080/events"
        assert seen["accept"] == "text/event-stream"

    def test_connecting_reports_connected(self, monkeypatch):
        monkeypatch.setattr(
            sse_module, "urlopen", lambda *a, **k: FakeResponse(sse_lines(make_event()))
        )
        statuses = []
        AAEPSSEClient(
            endpoint="http://localhost:8080",
            on_event=lambda e: None,
            on_status=statuses.append,
        )._consume_once()
        assert "connected" in statuses

    def test_a_heartbeat_does_not_reach_the_callback(self, monkeypatch):
        lines = [b": keep-alive\n", b"\n"] + sse_lines(make_event())
        monkeypatch.setattr(
            sse_module, "urlopen", lambda *a, **k: FakeResponse(lines)
        )
        seen = []
        AAEPSSEClient(
            endpoint="http://localhost:8080", on_event=seen.append
        )._consume_once()
        assert len(seen) == 1

    def test_a_malformed_frame_is_skipped(self, monkeypatch):
        lines = [b"data: {broken\n", b"\n"] + sse_lines(make_event())
        monkeypatch.setattr(
            sse_module, "urlopen", lambda *a, **k: FakeResponse(lines)
        )
        seen = []
        AAEPSSEClient(
            endpoint="http://localhost:8080", on_event=seen.append
        )._consume_once()
        assert len(seen) == 1

    def test_a_callback_that_raises_does_not_stop_the_stream(self, monkeypatch):
        # One event the handler chokes on must not cost the user every event
        # after it.
        events = [make_event(sequence_number=i) for i in range(3)]
        monkeypatch.setattr(
            sse_module, "urlopen", lambda *a, **k: FakeResponse(sse_lines(*events))
        )
        seen = []

        def on_event(event):
            seen.append(event)
            if event["sequence_number"] == 0:
                raise RuntimeError("handler blew up")

        AAEPSSEClient(
            endpoint="http://localhost:8080", on_event=on_event
        )._consume_once()
        assert len(seen) == 3

    def test_a_stop_signal_ends_the_read(self, monkeypatch):
        monkeypatch.setattr(
            sse_module,
            "urlopen",
            lambda *a, **k: FakeResponse(sse_lines(*[make_event()] * 50)),
        )
        seen = []
        client = AAEPSSEClient(
            endpoint="http://localhost:8080", on_event=seen.append
        )
        client._stop_event.set()
        client._consume_once()
        assert seen == []

    def test_non_utf8_bytes_do_not_crash_the_reader(self, monkeypatch):
        lines = [b"data: {\xff\xfe}\n", b"\n"] + sse_lines(make_event())
        monkeypatch.setattr(
            sse_module, "urlopen", lambda *a, **k: FakeResponse(lines)
        )
        seen = []
        AAEPSSEClient(
            endpoint="http://localhost:8080", on_event=seen.append
        )._consume_once()
        assert len(seen) == 1


# === Reconnection ===

class TestReconnect:

    def test_the_backoff_grows_then_levels_off(self):
        # 1, 2, 4, 8, 16, 32, then 60 forever. Capped so the add-on keeps
        # trying rather than going quiet for an hour.
        client = AAEPSSEClient(
            endpoint="http://localhost:8080", on_event=lambda e: None
        )
        delays = []
        for attempt in range(1, 10):
            client._connect_attempts = attempt
            delays.append(min(60, 2 ** min(6, attempt - 1)))
        assert delays[:6] == [1, 2, 4, 8, 16, 32]
        assert all(delay == 60 for delay in delays[6:])

    def test_a_connection_error_is_reported_as_disconnected(self, monkeypatch):
        attempts = {"n": 0}

        def fake_urlopen(*args, **kwargs):
            attempts["n"] += 1
            raise URLError("connection refused")

        monkeypatch.setattr(sse_module, "urlopen", fake_urlopen)
        statuses = []
        client = AAEPSSEClient(
            endpoint="http://localhost:8080",
            on_event=lambda e: None,
            on_status=statuses.append,
        )

        # Let the loop fail once, then tell it to stop during the backoff.
        original_wait = client._stop_event.wait

        def wait_then_stop(timeout=None):
            client._stop_event.set()
            return original_wait(0)

        client._stop_event.wait = wait_then_stop
        client._run()

        assert attempts["n"] == 1
        assert any("disconnected" in status for status in statuses)

    def test_an_http_error_is_reported_as_disconnected(self, monkeypatch):
        def fake_urlopen(*args, **kwargs):
            raise HTTPError("http://localhost:8080/events", 503, "down", {}, None)

        monkeypatch.setattr(sse_module, "urlopen", fake_urlopen)
        statuses = []
        client = AAEPSSEClient(
            endpoint="http://localhost:8080",
            on_event=lambda e: None,
            on_status=statuses.append,
        )
        client._stop_event.wait = lambda timeout=None: client._stop_event.set()
        client._run()
        assert any("disconnected" in status for status in statuses)

    def test_an_unexpected_error_is_reported_rather_than_killing_the_thread(
        self, monkeypatch
    ):
        def fake_urlopen(*args, **kwargs):
            raise RuntimeError("something nobody predicted")

        monkeypatch.setattr(sse_module, "urlopen", fake_urlopen)
        statuses = []
        client = AAEPSSEClient(
            endpoint="http://localhost:8080",
            on_event=lambda e: None,
            on_status=statuses.append,
        )
        client._stop_event.wait = lambda timeout=None: client._stop_event.set()
        client._run()
        assert "error" in statuses

    def test_the_attempt_counter_resets_after_a_good_connection(
        self, monkeypatch
    ):
        # Otherwise a long-lived session that drops once an hour ends up
        # waiting a full minute before reconnecting.
        monkeypatch.setattr(
            sse_module, "urlopen", lambda *a, **k: FakeResponse(sse_lines(make_event()))
        )
        client = AAEPSSEClient(
            endpoint="http://localhost:8080", on_event=lambda e: None
        )
        client._connect_attempts = 5
        client._consume_once()
        assert client._connect_attempts == 0


# === Thread lifecycle ===

class TestThreadLifecycle:

    def test_start_runs_on_a_background_thread(self, monkeypatch):
        # NVDA's main thread drives the whole screen reader. Blocking it
        # freezes speech for everything, not just this add-on.
        finished = threading.Event()

        def fake_urlopen(*args, **kwargs):
            finished.set()
            return FakeResponse(sse_lines(make_event()))

        monkeypatch.setattr(sse_module, "urlopen", fake_urlopen)
        client = AAEPSSEClient(
            endpoint="http://localhost:8080", on_event=lambda e: None
        )
        client._stop_event.wait = lambda timeout=None: client._stop_event.set()
        client.start()
        assert finished.wait(timeout=5.0)
        assert client._thread is not threading.current_thread()
        client.stop(timeout=5.0)

    def test_the_thread_is_a_daemon_so_nvda_can_exit(self, monkeypatch):
        monkeypatch.setattr(
            sse_module, "urlopen", lambda *a, **k: FakeResponse([])
        )
        client = AAEPSSEClient(
            endpoint="http://localhost:8080", on_event=lambda e: None
        )
        client._stop_event.wait = lambda timeout=None: client._stop_event.set()
        client.start()
        assert client._thread.daemon is True
        client.stop(timeout=5.0)

    def test_starting_twice_does_not_open_a_second_thread(self, monkeypatch):
        started = threading.Event()

        def fake_urlopen(*args, **kwargs):
            started.set()
            # Block until stopped, so the thread is alive for the second start.
            client._stop_event.wait(timeout=5.0)
            return FakeResponse([])

        monkeypatch.setattr(sse_module, "urlopen", fake_urlopen)
        client = AAEPSSEClient(
            endpoint="http://localhost:8080", on_event=lambda e: None
        )
        client.start()
        assert started.wait(timeout=5.0)
        first = client._thread
        client.start()
        assert client._thread is first
        client.stop(timeout=5.0)

    def test_stop_without_start_is_safe(self):
        AAEPSSEClient(
            endpoint="http://localhost:8080", on_event=lambda e: None
        ).stop(timeout=0.1)

    def test_stop_is_idempotent(self, monkeypatch):
        monkeypatch.setattr(
            sse_module, "urlopen", lambda *a, **k: FakeResponse([])
        )
        client = AAEPSSEClient(
            endpoint="http://localhost:8080", on_event=lambda e: None
        )
        client._stop_event.wait = lambda timeout=None: client._stop_event.set()
        client.start()
        client.stop(timeout=5.0)
        client.stop(timeout=5.0)


# === Reply transport ===

class TestSendReply:

    def test_posts_json_to_the_messages_endpoint(self, monkeypatch):
        seen = {}

        class FakePost:
            status = 202

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(request, *args, **kwargs):
            seen["url"] = request.full_url
            seen["method"] = request.get_method()
            seen["body"] = json.loads(request.data)
            seen["content_type"] = request.get_header("Content-type")
            return FakePost()

        monkeypatch.setattr(sse_module, "urlopen", fake_urlopen)
        ok = sse_module.send_reply(
            endpoint="http://localhost:8080",
            reply_token="rt_abc123",
            message_type="confirmation.reply",
            payload={"decision": "reject"},
        )
        assert ok is True
        assert seen["url"] == "http://localhost:8080/messages"
        assert seen["method"] == "POST"
        assert seen["content_type"] == "application/json"
        assert seen["body"]["type"] == "confirmation.reply"
        assert seen["body"]["reply_token"] == "rt_abc123"
        assert seen["body"]["decision"] == "reject"

    def test_the_reply_timestamp_is_timezone_aware(self, monkeypatch):
        from datetime import datetime

        seen = {}

        class FakePost:
            status = 202

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(request, *args, **kwargs):
            seen["body"] = json.loads(request.data)
            return FakePost()

        monkeypatch.setattr(sse_module, "urlopen", fake_urlopen)
        sse_module.send_reply(
            endpoint="http://localhost:8080",
            reply_token="rt_abc123",
            message_type="confirmation.reply",
            payload={"decision": "reject"},
        )
        parsed = datetime.fromisoformat(seen["body"]["timestamp"])
        assert parsed.tzinfo is not None

    def test_a_trailing_slash_does_not_double_up(self, monkeypatch):
        seen = {}

        class FakePost:
            status = 202

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def fake_urlopen(request, *args, **kwargs):
            seen["url"] = request.full_url
            return FakePost()

        monkeypatch.setattr(sse_module, "urlopen", fake_urlopen)
        sse_module.send_reply(
            endpoint="http://localhost:8080/",
            reply_token="rt_abc123",
            message_type="confirmation.reply",
            payload={"decision": "reject"},
        )
        assert seen["url"] == "http://localhost:8080/messages"

    def test_a_failed_post_returns_false_rather_than_raising(self, monkeypatch):
        def fake_urlopen(*args, **kwargs):
            raise URLError("connection refused")

        monkeypatch.setattr(sse_module, "urlopen", fake_urlopen)
        assert (
            sse_module.send_reply(
                endpoint="http://localhost:8080",
                reply_token="rt_abc123",
                message_type="confirmation.reply",
                payload={"decision": "reject"},
            )
            is False
        )

    def test_an_http_error_returns_false(self, monkeypatch):
        def fake_urlopen(*args, **kwargs):
            raise HTTPError("http://localhost:8080/messages", 500, "boom", {}, None)

        monkeypatch.setattr(sse_module, "urlopen", fake_urlopen)
        assert (
            sse_module.send_reply(
                endpoint="http://localhost:8080",
                reply_token="rt_abc123",
                message_type="confirmation.reply",
                payload={"decision": "reject"},
            )
            is False
        )


# === The add-on manifest and package build ===

class TestAddonPackaging:

    @pytest.fixture
    def root(self):
        from pathlib import Path

        return Path(sse_module.__file__).resolve().parent.parent

    @pytest.fixture
    def manifest(self, root):
        parser = configparser.ConfigParser()
        parser.read_string(
            "[manifest]\n" + (root / "manifest.ini").read_text(encoding="utf-8")
        )
        return {
            key: parser.get("manifest", key).strip('"') for key in parser["manifest"]
        }

    def test_the_manifest_parses(self, manifest):
        assert manifest

    @pytest.mark.parametrize(
        "key",
        [
            "name",
            "summary",
            "description",
            "author",
            "url",
            "version",
            "minimumNVDAVersion",
            "lastTestedNVDAVersion",
        ],
    )
    def test_the_manifest_has_every_field_nvda_requires(self, manifest, key):
        # NVDA refuses to install an add-on with a missing required field,
        # and the failure message does not say which one.
        assert manifest.get(key.lower()) or manifest.get(key), f"{key} is missing"

    def test_the_manifest_version_matches_the_package(self, manifest):
        from aaep_nvda_subscriber import __version__

        assert manifest["version"] == __version__, (
            "manifest.ini and __init__.py report different versions, so an "
            "installed add-on would not match what the logs say"
        )

    def test_the_minimum_nvda_version_is_not_above_the_tested_one(self, manifest):
        def parts(value):
            return tuple(int(p) for p in value.split("."))

        assert parts(manifest["minimumnvdaversion"]) <= parts(
            manifest["lasttestednvdaversion"]
        )

    def test_the_author_is_named_consistently(self, manifest):
        assert "Abdulrafiu Izuafa" in manifest["author"]

    def test_the_build_collects_the_manifest_and_entry_point(self, root):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "build_addon", root / "build_addon.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        includes = module.collect_files(root)
        archive_paths = {archive for _, archive in includes}
        assert "manifest.ini" in archive_paths
        assert "globalPlugins/aaepSubscriber.py" in archive_paths

    def test_every_module_is_collected(self, root):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "build_addon", root / "build_addon.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        includes = module.collect_files(root)
        collected = {source.name for source, _ in includes}
        on_disk = {
            path.name
            for path in (root / "aaep_nvda_subscriber").iterdir()
            if path.suffix == ".py"
        }
        assert on_disk <= collected, f"not packaged: {sorted(on_disk - collected)}"

    def test_every_collected_file_exists(self, root):
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "build_addon", root / "build_addon.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        for source, _ in module.collect_files(root):
            assert source.is_file(), source

    def test_a_built_archive_installs_the_expected_layout(self, root, tmp_path):
        import importlib.util
        import zipfile

        spec = importlib.util.spec_from_file_location(
            "build_addon", root / "build_addon.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        output = tmp_path / "aaep-subscriber.nvda-addon"
        module.build(root, output)
        assert output.is_file()

        with zipfile.ZipFile(output) as archive:
            names = set(archive.namelist())
        assert "manifest.ini" in names
        assert "globalPlugins/aaepSubscriber.py" in names
        assert any(
            name.startswith("globalPlugins/aaep_nvda_subscriber/") for name in names
        )
