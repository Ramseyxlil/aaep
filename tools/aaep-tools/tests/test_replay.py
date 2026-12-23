# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for aaep-replay.

Replay is how a maintainer reproduces somebody else's accessibility bug
without their agent, their API keys or their bank account. For that to be
worth anything the replayed stream has to be the captured stream: same
events, same order, same text, and the original timing unless the operator
asks for something else.

The timing matters more than it looks. A screen reader bug about two
announcements landing on top of each other only reproduces if the gap
between them is preserved, so _compute_delays is tested closely, including
what it does with a capture whose timestamps are missing or malformed.
"""

from __future__ import annotations

import asyncio
import json

import pytest
from aiohttp import web

from aaep_tools import replay as replay_module
from aaep_tools.replay import (
    ReplayState,
    _compute_delays,
    _parse_timestamp,
    handle_events,
    handle_healthz,
    load_events,
    origin_middleware,
    run_replay,
)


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
            "agent_id": "replay-tests",
            "agent_version": "1.0.3",
            "agent_name": "Replay tests",
        },
        "urgency": "normal",
        "verbosity": "normal",
        "summary_normal": "Something happened.",
    }
    event.update(overrides)
    return event


def write_capture(path, events):
    path.write_text(
        "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events),
        encoding="utf-8",
    )
    return path


# === Loading a capture ===

class TestLoadEvents:

    def test_loads_every_line(self, tmp_path):
        events = [make_event(sequence_number=i) for i in range(3)]
        path = write_capture(tmp_path / "capture.jsonl", events)
        assert load_events(path) == events

    def test_preserves_order(self, tmp_path):
        events = [make_event(sequence_number=i) for i in range(10)]
        path = write_capture(tmp_path / "capture.jsonl", events)
        assert [e["sequence_number"] for e in load_events(path)] == list(range(10))

    def test_preserves_non_ascii_text(self, tmp_path):
        event = make_event(summary_normal="Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ")
        path = write_capture(tmp_path / "capture.jsonl", [event])
        assert load_events(path)[0]["summary_normal"] == "Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ"

    def test_skips_blank_lines(self, tmp_path):
        path = tmp_path / "capture.jsonl"
        path.write_text(
            json.dumps(make_event()) + "\n\n   \n" + json.dumps(make_event()) + "\n",
            encoding="utf-8",
        )
        assert len(load_events(path)) == 2

    def test_an_empty_file_loads_as_no_events(self, tmp_path):
        path = tmp_path / "capture.jsonl"
        path.write_text("", encoding="utf-8")
        assert load_events(path) == []

    def test_a_malformed_line_names_the_line_number(self, tmp_path):
        # Silently dropping a line would replay a stream that is not the one
        # in the file, and the difference is exactly what somebody is trying
        # to debug.
        path = tmp_path / "capture.jsonl"
        path.write_text(
            json.dumps(make_event()) + "\n{broken\n", encoding="utf-8"
        )
        with pytest.raises(ValueError) as exc:
            load_events(path)
        assert "capture.jsonl:2" in str(exc.value)

    def test_a_non_object_line_is_refused(self, tmp_path):
        path = tmp_path / "capture.jsonl"
        path.write_text("[1, 2]\n", encoding="utf-8")
        with pytest.raises(ValueError) as exc:
            load_events(path)
        assert "list" in str(exc.value)

    def test_a_missing_file_raises(self, tmp_path):
        with pytest.raises(OSError):
            load_events(tmp_path / "nope.jsonl")


# === Timestamps ===

class TestParseTimestamp:

    def test_parses_a_z_suffix(self):
        parsed = _parse_timestamp("2026-06-30T14:22:11.342Z")
        assert parsed.tzinfo is not None
        assert parsed.utcoffset().total_seconds() == 0

    def test_parses_an_explicit_offset(self):
        parsed = _parse_timestamp("2026-06-30T15:22:11.342+01:00")
        assert parsed.utcoffset().total_seconds() == 3600

    def test_the_two_forms_describe_the_same_instant(self):
        assert _parse_timestamp("2026-06-30T14:22:11.342Z") == _parse_timestamp(
            "2026-06-30T15:22:11.342+01:00"
        )

    def test_rejects_nonsense(self):
        with pytest.raises(ValueError):
            _parse_timestamp("not a timestamp")


# === Delays ===

class TestComputeDelays:

    def test_the_first_event_is_immediate(self):
        assert _compute_delays([make_event()], speed=1.0) == [0.0]

    def test_gaps_come_from_the_timestamps(self):
        events = [
            make_event(timestamp="2026-06-30T14:22:11.000Z"),
            make_event(timestamp="2026-06-30T14:22:13.500Z"),
            make_event(timestamp="2026-06-30T14:22:14.000Z"),
        ]
        assert _compute_delays(events, speed=1.0) == [0.0, 2.5, 0.5]

    def test_speed_divides_the_gaps(self):
        events = [
            make_event(timestamp="2026-06-30T14:22:11.000Z"),
            make_event(timestamp="2026-06-30T14:22:21.000Z"),
        ]
        assert _compute_delays(events, speed=10.0) == [0.0, 1.0]

    def test_a_slower_speed_stretches_the_gaps(self):
        # Useful when the bug is that an announcement is too fast to follow.
        events = [
            make_event(timestamp="2026-06-30T14:22:11.000Z"),
            make_event(timestamp="2026-06-30T14:22:12.000Z"),
        ]
        assert _compute_delays(events, speed=0.5) == [0.0, 2.0]

    def test_an_out_of_order_timestamp_does_not_go_backwards(self):
        # A negative sleep would raise. Clamping to zero replays the pair back
        # to back, which is the closest honest thing to do.
        events = [
            make_event(timestamp="2026-06-30T14:22:13.000Z"),
            make_event(timestamp="2026-06-30T14:22:11.000Z"),
        ]
        assert _compute_delays(events, speed=1.0) == [0.0, 0.0]

    def test_identical_timestamps_replay_back_to_back(self):
        events = [make_event(), make_event()]
        assert _compute_delays(events, speed=1.0) == [0.0, 0.0]

    def test_a_missing_timestamp_is_immediate(self):
        event = make_event()
        del event["timestamp"]
        assert _compute_delays([make_event(), event], speed=1.0) == [0.0, 0.0]

    def test_a_malformed_timestamp_is_immediate(self):
        events = [make_event(), make_event(timestamp="not a timestamp")]
        assert _compute_delays(events, speed=1.0) == [0.0, 0.0]

    def test_timing_resumes_after_a_malformed_timestamp(self):
        # The event after a bad one has nothing to measure from, so it is
        # immediate too; the one after that starts measuring again.
        events = [
            make_event(timestamp="2026-06-30T14:22:11.000Z"),
            make_event(timestamp="broken"),
            make_event(timestamp="2026-06-30T14:22:20.000Z"),
            make_event(timestamp="2026-06-30T14:22:23.000Z"),
        ]
        assert _compute_delays(events, speed=1.0) == [0.0, 0.0, 0.0, 3.0]

    def test_a_non_string_timestamp_is_immediate(self):
        events = [make_event(), make_event(timestamp=1234567890)]
        assert _compute_delays(events, speed=1.0) == [0.0, 0.0]

    def test_there_is_one_delay_per_event(self):
        events = [make_event() for _ in range(7)]
        assert len(_compute_delays(events, speed=1.0)) == 7

    def test_no_events_means_no_delays(self):
        assert _compute_delays([], speed=1.0) == []

    def test_an_offset_timestamp_mixes_with_a_z_one(self):
        events = [
            make_event(timestamp="2026-06-30T14:22:11.000Z"),
            make_event(timestamp="2026-06-30T15:22:14.000+01:00"),
        ]
        assert _compute_delays(events, speed=1.0) == [0.0, 3.0]


# === The replay loop ===

class TestRunReplay:

    async def test_every_event_reaches_a_subscriber(self):
        state = ReplayState()
        queue: asyncio.Queue = asyncio.Queue()
        state.subscribers.add(queue)
        events = [make_event(sequence_number=i) for i in range(3)]

        await run_replay(state, events, [0.0, 0.0, 0.0], loop_forever=False)

        received = []
        while not queue.empty():
            item = queue.get_nowait()
            if item is None:
                break
            received.append(item)
        assert [e["sequence_number"] for e in received] == [0, 1, 2]

    async def test_the_replayed_events_are_the_captured_events(self):
        state = ReplayState()
        queue: asyncio.Queue = asyncio.Queue()
        state.subscribers.add(queue)
        events = [make_event(summary_normal="Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ")]

        await run_replay(state, events, [0.0], loop_forever=False)
        assert queue.get_nowait() == events[0]

    async def test_every_subscriber_gets_every_event(self):
        state = ReplayState()
        queues = [asyncio.Queue() for _ in range(3)]
        for q in queues:
            state.subscribers.add(q)

        await run_replay(state, [make_event()], [0.0], loop_forever=False)
        for q in queues:
            assert q.get_nowait()["type"] == "aaep:agent.session.started"

    async def test_the_emitted_count_is_tracked(self):
        state = ReplayState()
        await run_replay(
            state, [make_event() for _ in range(5)], [0.0] * 5, loop_forever=False
        )
        assert state.events_emitted == 5

    async def test_replay_done_is_set_at_the_end(self):
        state = ReplayState()
        assert state.replay_done is False
        await run_replay(state, [make_event()], [0.0], loop_forever=False)
        assert state.replay_done is True

    async def test_each_subscriber_gets_a_sentinel(self):
        # Without it the SSE handler waits 30 seconds for a keepalive timeout
        # before noticing the replay ended.
        state = ReplayState()
        queue: asyncio.Queue = asyncio.Queue()
        state.subscribers.add(queue)
        await run_replay(state, [make_event()], [0.0], loop_forever=False)
        items = []
        while not queue.empty():
            items.append(queue.get_nowait())
        assert items[-1] is None

    async def test_a_replay_with_no_subscribers_still_finishes(self):
        state = ReplayState()
        await run_replay(state, [make_event()], [0.0], loop_forever=False)
        assert state.replay_done is True

    async def test_an_empty_capture_finishes_immediately(self):
        state = ReplayState()
        await run_replay(state, [], [], loop_forever=False)
        assert state.replay_done is True
        assert state.events_emitted == 0

    async def test_the_delays_are_honoured(self):
        state = ReplayState()
        slept = []

        async def fake_sleep(seconds):
            slept.append(seconds)

        original = asyncio.sleep
        asyncio.sleep = fake_sleep
        try:
            await run_replay(
                state,
                [make_event() for _ in range(3)],
                [0.0, 1.5, 0.25],
                loop_forever=False,
            )
        finally:
            asyncio.sleep = original
        # The zero delay before the first event is a yield, not a wait: the
        # loop has to give the SSE handlers a turn even when it has nothing
        # to wait for.
        assert slept == [0, 1.5, 0.25]

    @pytest.mark.timeout(10)
    async def test_looping_restarts_the_capture(self):
        state = ReplayState()
        queue: asyncio.Queue = asyncio.Queue()
        state.subscribers.add(queue)
        events = [make_event(sequence_number=i) for i in range(2)]

        task = asyncio.create_task(
            run_replay(state, events, [0.0, 0.0], loop_forever=True)
        )
        # Wait until more events have been emitted than the capture holds.
        # This only terminates because run_replay yields on a zero delay; a
        # loop that never awaits would starve this coroutine for ever.
        for _ in range(1000):
            if state.events_emitted > len(events):
                break
            await asyncio.sleep(0)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            # Expected: the line above cancelled it. Awaiting lets the task
            # unwind before the test moves on.
            pass
        assert state.events_emitted > len(events)

    @pytest.mark.timeout(10)
    async def test_looping_an_empty_capture_does_not_spin(self):
        # Every delay would be absent, so a loop with no yield and nothing to
        # emit would hold the event loop for ever.
        state = ReplayState()
        await run_replay(state, [], [], loop_forever=True)
        assert state.replay_done is True


# === The HTTP surface ===

class TestServer:

    @pytest.fixture
    async def client(self, aiohttp_client):
        async def _build(state, allow_origins=None):
            app = web.Application(middlewares=[origin_middleware])
            app["state"] = state
            app["allow_origins"] = allow_origins or set()
            app.router.add_get("/events", handle_events)
            app.router.add_get("/healthz", handle_healthz)
            return await aiohttp_client(app)

        return _build

    async def test_healthz_reports_the_replay_state(self, client):
        state = ReplayState()
        state.events_emitted = 7
        http = await client(state)
        response = await http.get("/healthz")
        assert response.status == 200
        body = await response.json()
        assert body["status"] == "ok"
        assert body["events_emitted"] == 7
        assert body["replay_done"] is False
        assert body["active_subscribers"] == 0

    async def test_healthz_reports_a_finished_replay(self, client):
        state = ReplayState()
        state.replay_done = True
        http = await client(state)
        body = await (await http.get("/healthz")).json()
        assert body["replay_done"] is True

    async def test_events_serves_an_sse_content_type(self, client):
        state = ReplayState()
        state.replay_done = True
        http = await client(state)
        response = await http.get("/events")
        assert response.status == 200
        assert response.headers["Content-Type"].startswith("text/event-stream")

    async def test_events_disables_caching(self, client):
        # A cached event stream would replay stale events, or none at all.
        state = ReplayState()
        state.replay_done = True
        http = await client(state)
        response = await http.get("/events")
        assert response.headers["Cache-Control"] == "no-cache"
        assert response.headers["X-Accel-Buffering"] == "no"

    async def test_events_does_not_wildcard_the_origin(self, client):
        # aaep-replay binds to the loopback interface, where every page in the
        # user's browser can reach it, and serves a recording of whatever the
        # original session carried. A wildcard would let any site read it.
        state = ReplayState()
        state.replay_done = True
        http = await client(state)
        response = await http.get("/events")
        assert response.headers.get("Access-Control-Allow-Origin") != "*"
        assert response.headers.get("Vary") == "Origin"

    async def test_a_local_subscriber_with_no_origin_is_served(self, client):
        # Every local subscriber sends no Origin header, so refusing those
        # would break the tool for its actual users.
        state = ReplayState()
        state.replay_done = True
        http = await client(state)
        response = await http.get("/events")
        assert response.status == 200

    async def test_an_unlisted_browser_origin_is_refused(self, client):
        state = ReplayState()
        state.replay_done = True
        http = await client(state)
        response = await http.get(
            "/events", headers={"Origin": "https://evil.example"}
        )
        assert response.status == 403

    async def test_a_named_browser_origin_is_served(self, client):
        state = ReplayState()
        state.replay_done = True
        http = await client(state, allow_origins={"http://localhost:5173"})
        response = await http.get(
            "/events", headers={"Origin": "http://localhost:5173"}
        )
        assert response.status == 200
        assert response.headers["Access-Control-Allow-Origin"] == (
            "http://localhost:5173"
        )

    async def test_a_subscriber_receives_queued_events(self, client):
        state = ReplayState()
        http = await client(state)
        response = await http.get("/events")

        # Wait for the handler to register its queue.
        for _ in range(200):
            if state.subscribers:
                break
            await asyncio.sleep(0.01)
        assert state.subscribers

        queue = next(iter(state.subscribers))
        event = make_event(summary_normal="Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ")
        queue.put_nowait(event)
        queue.put_nowait(None)

        body = await response.content.read(4096)
        text = body.decode("utf-8")
        assert text.startswith("data: ")
        assert json.loads(text[len("data: "):].strip()) == event

    async def test_a_subscriber_is_counted_while_connected(self, client):
        state = ReplayState()
        http = await client(state)
        await http.get("/events")
        for _ in range(200):
            if state.subscribers:
                break
            await asyncio.sleep(0.01)
        body = await (await http.get("/healthz")).json()
        assert body["active_subscribers"] == 1


# === Command line ===

class TestMain:

    def test_the_file_is_required(self, capsys):
        with pytest.raises(SystemExit) as exc:
            replay_module.main([])
        assert exc.value.code == 2
        assert "file" in capsys.readouterr().err.lower()

    def test_version_reports_the_spec_version_too(self, capsys):
        from aaep_tools import __aaep_spec_version__

        with pytest.raises(SystemExit) as exc:
            replay_module.main(["--version"])
        assert exc.value.code == 0
        out = capsys.readouterr().out
        assert "aaep-replay" in out
        assert f"AAEP spec {__aaep_spec_version__}" in out

    def test_the_reported_version_matches_the_package(self, capsys):
        from aaep_tools import __aaep_spec_version__, __version__

        with pytest.raises(SystemExit):
            replay_module.main(["--version"])
        assert __version__ in capsys.readouterr().out

    def test_a_missing_capture_is_a_non_zero_exit(self, tmp_path, capsys):
        code = replay_module.main(["--file", str(tmp_path / "nope.jsonl")])
        assert code != 0

    def test_a_malformed_capture_is_a_non_zero_exit(self, tmp_path):
        path = tmp_path / "capture.jsonl"
        path.write_text("{broken\n", encoding="utf-8")
        assert replay_module.main(["--file", str(path)]) != 0
