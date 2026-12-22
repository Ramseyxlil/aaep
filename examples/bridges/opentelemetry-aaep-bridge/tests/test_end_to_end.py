# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
End-to-end tests: this bridge against a real minimal producer.

Every other test in this package drives the bridge with events a test wrote.
That checks the translation and nothing else. What it cannot check is the part
between the two: whether the bridge can connect to a producer that is actually
running, read its SSE framing, and turn what arrives into spans.

Those are different failures, and the ones this catches are the ones an
implementer hits first. A bridge that translates perfectly and cannot parse
the framing a producer emits is a bridge that works in its tests and nowhere
else.

The producer is the real one: `aaep_minimal_producer.server`, started on a
loopback port, driven through its own HTTP API. Nothing is mocked between the
two, which is the point.

Skipped when the producer is not installed, because this bridge does not
depend on it at runtime and should not: a bridge is meant to work against any
producer.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket

import pytest

from aaep_otel_bridge.translator import AAEPToOTELTranslator

aiohttp = pytest.importorskip("aiohttp", reason="aiohttp is needed to run the producer")
httpx = pytest.importorskip("httpx", reason="httpx is needed to read the stream")

_build_app = pytest.importorskip(
    "aaep_minimal_producer.server",
    reason="the minimal producer is not installed",
)._build_app


def free_port() -> int:
    """A port nothing is listening on, for this test's producer."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
async def producer():
    """
    A real minimal producer on a loopback port.

    Bound to 127.0.0.1 explicitly. A test that binds to every interface puts
    an unauthenticated agent server on the network of whoever runs the suite.
    """
    port = free_port()
    app = _build_app()
    runner = aiohttp.web.AppRunner(app)
    await runner.setup()
    site = aiohttp.web.TCPSite(runner, "127.0.0.1", port)
    await site.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        await runner.cleanup()


async def collect_spans(endpoint: str, *, expected: int, timeout: float = 15.0):
    """
    Run the bridge's own read loop against a live producer and collect spans.

    This drives the translator through the same path run_bridge uses, rather
    than calling run_bridge itself, because run_bridge configures a global
    OpenTelemetry tracer provider and runs until cancelled. What is being
    tested here is that the framing a real producer emits reaches the
    translator; the exporter is OpenTelemetry's business.
    """
    from aaep_otel_bridge.bridge import _parse_sse_message

    translator = AAEPToOTELTranslator()
    translated: list[dict] = []
    original_translate = translator.translate

    def recording_translate(event):
        translated.append(event)
        return original_translate(event)

    translator.translate = recording_translate  # type: ignore[method-assign]

    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=5.0)) as client:
        async with client.stream(
            "GET", endpoint.rstrip("/") + "/events",
            headers={"Accept": "text/event-stream"},
        ) as response:
            response.raise_for_status()

            # The producer only emits once a session is running, and the
            # stream has to be open first or the first events are missed.
            async def drive():
                await asyncio.sleep(0.2)
                async with httpx.AsyncClient(timeout=10.0) as driver:
                    await driver.post(
                        endpoint.rstrip("/") + "/sessions",
                        json={"user_message": "Read the file notes.txt"},
                    )

            driver_task = asyncio.create_task(drive())
            try:
                buffer = ""
                async for chunk in response.aiter_text():
                    buffer += chunk
                    while "\n\n" in buffer:
                        message, buffer = buffer.split("\n\n", 1)
                        event = _parse_sse_message(message)
                        if event is None:
                            continue
                        translator.translate(event)
                        if len(translated) >= expected:
                            return translated
            finally:
                driver_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await driver_task

    return translated


# Every test below bounds itself with asyncio.wait_for. No
# pytest.mark.timeout: pytest-timeout is not a dependency of this
# package and its pyproject sets strict markers, so the marker is a
# collection error rather than a limit. wait_for is the better bound
# anyway: it fails the one test rather than killing the run.
class TestAgainstARealProducer:

    async def test_the_bridge_reaches_a_running_producer(self, producer):
        events = await asyncio.wait_for(
            collect_spans(producer, expected=1), timeout=30,
        )
        assert events, "the bridge read nothing from a running producer"

    async def test_a_whole_session_is_translated(self, producer):
        events = await asyncio.wait_for(
            collect_spans(producer, expected=4), timeout=30,
        )
        types = [e.get("type") for e in events]
        assert "aaep:agent.session.started" in types, types

    async def test_the_translator_does_not_raise_on_real_events(self, producer):
        # The translation tests use events a person wrote. A real producer
        # emits fields nobody thought to put in a fixture, and a translator
        # that raises on one of them takes the bridge down.
        events = await asyncio.wait_for(
            collect_spans(producer, expected=4), timeout=30,
        )
        translator = AAEPToOTELTranslator()
        for event in events:
            translator.translate(event)

    async def test_the_1_1_hint_fields_arrive_and_are_handled(self, producer):
        # pace_wpm and cognitive_load were added to the envelope in 1.1.0. The
        # minimal producer emits cognitive_load on every event, and a bridge
        # that chokes on a field it was not written for is a bridge that
        # breaks on a minor version.
        events = await asyncio.wait_for(
            collect_spans(producer, expected=2), timeout=30,
        )
        assert any("cognitive_load" in e for e in events), (
            "the producer emitted no cognitive_load, so this test checked nothing"
        )
        translator = AAEPToOTELTranslator()
        for event in events:
            translator.translate(event)

    async def test_the_producer_refuses_the_bridge_from_a_browser_origin(
        self, producer,
    ):
        # Not a bridge test exactly, and worth having here: the bridge reaches
        # the producer because it sends no Origin header, and a page in a
        # browser cannot. If that ever stops being true the bridge keeps
        # working and the security property is gone, so this is where the two
        # meet.
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                producer.rstrip("/") + "/events",
                headers={"Origin": "https://evil.example"},
            )
            assert response.status_code == 403
