# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
End-to-end tests: the bridge served over HTTP, driven the way a client drives it.

The other tests in this package check risk classification, which is one piece.
What they cannot check is the part an implementer hits first: whether an MCP
client can reach the bridge over HTTP, get a session, call a tool, and see the
AAEP events that call produced come out of the event stream.

Those are different failures. A bridge whose classification is perfect and
whose HTTP wiring drops the session is a bridge that passes its tests and
works for nobody.

The bridge runs in mock mode here, which is not a limitation of the test: mock
mode is what runs when the MCP SDK is not installed, and it is the mode the
conformance suite and every CI run exercise, so it is the mode most likely to
be wrong. The MCP SDK's own transport is the SDK's business.
"""

from __future__ import annotations

import asyncio
import json
import socket

import pytest

aiohttp = pytest.importorskip("aiohttp", reason="aiohttp is needed to run the bridge")
httpx = pytest.importorskip("httpx", reason="httpx is needed to drive the bridge")

from aaep_mcp_bridge.risk import RiskConfig  # noqa: E402
from aaep_mcp_bridge.server import build_app  # noqa: E402


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
async def bridge_server():
    """
    The bridge, served over HTTP on a loopback port.

    Bound to 127.0.0.1 explicitly. A test that binds to every interface puts
    an unauthenticated tool-calling server on the network of whoever runs the
    suite.
    """
    port = free_port()
    app = build_app(
        mcp_server_cmd="echo mock-mcp-server",
        risk_config=RiskConfig(allow_unclassified=False),
    )

    # A confirmation blocks the tool call that raised it for as long as the
    # producer told the subscriber it would, which is five minutes by default
    # and correct. A test that leaves one unanswered then spends five minutes
    # in teardown waiting for aiohttp to drain the handler. Two seconds is
    # long enough for a test to answer and short enough that one which does
    # not costs nothing.
    app["bridge"].confirmation_timeout_seconds = 2

    # Bounded so a still-open event stream does not hold the suite either.
    runner = aiohttp.web.AppRunner(app, shutdown_timeout=1.0)
    await runner.setup()
    site = aiohttp.web.TCPSite(runner, "127.0.0.1", port)
    await site.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        await runner.cleanup()


async def read_events(
    endpoint: str,
    *,
    count: int,
    drive,
    until_type: str | None = None,
    timeout: float = 20.0,
):
    """
    Open the event stream, run `drive`, and collect events.

    Stops at `count` events, or as soon as an event of `until_type` arrives.
    Waiting for a count alone is brittle: the bridge emits two state changes
    around a tool call, so a test waiting for three events can stop before the
    tool event it came for. Naming the event says what the test is waiting
    for.

    The stream has to be open before anything is driven or the first events
    are missed, which is the ordering a real subscriber has to get right too.
    """
    collected: list[dict] = []
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=5.0)) as client:
        async with client.stream(
            "GET", endpoint.rstrip("/") + "/events",
            headers={"Accept": "text/event-stream"},
        ) as response:
            response.raise_for_status()
            task = asyncio.create_task(drive())
            try:
                buffer = ""
                async for chunk in response.aiter_text():
                    buffer += chunk
                    while "\n\n" in buffer:
                        message, buffer = buffer.split("\n\n", 1)
                        for line in message.split("\n"):
                            if not line.startswith("data:"):
                                continue
                            payload = line[len("data:"):].strip()
                            try:
                                event = json.loads(payload)
                            except json.JSONDecodeError:
                                continue
                            if isinstance(event, dict):
                                collected.append(event)
                                if (
                                    until_type is not None
                                    and event.get("type") == until_type
                                ):
                                    return collected
                        if len(collected) >= count:
                            return collected
            finally:
                if not task.done():
                    task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    # Expected: the line above cancelled it. Awaiting lets the
                    # task unwind before the test moves on.
                    pass
    return collected


async def post(endpoint: str, path: str, body: dict) -> httpx.Response:
    async with httpx.AsyncClient(timeout=15.0) as client:
        return await client.post(endpoint.rstrip("/") + path, json=body)


# Every test below bounds itself with asyncio.wait_for. No
# pytest.mark.timeout: pytest-timeout is not a dependency of this
# package and its pyproject sets strict markers, so the marker is a
# collection error rather than a limit. wait_for is the better bound
# anyway: it fails the one test rather than killing the run.
class TestTheBridgeOverHttp:

    async def test_the_bridge_answers_a_health_check(self, bridge_server):
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(bridge_server + "/healthz")
        assert response.status_code == 200

    async def test_a_tool_call_produces_aaep_events(self, bridge_server):
        async def drive():
            await asyncio.sleep(0.2)
            await post(bridge_server, "/mcp", {
                "method": "aaep/begin_session",
                "params": {"user_message": "List the files"},
            })
            await asyncio.sleep(0.1)
            await post(bridge_server, "/mcp", {
                "method": "tools/call",
                "params": {"name": "list_files", "arguments": {"path": "."}},
            })

        events = await asyncio.wait_for(
            read_events(
                bridge_server, count=12, drive=drive,
                until_type="aaep:agent.tool.invoked",
            ),
            timeout=45,
        )
        types = [e.get("type") for e in events]
        assert any(t == "aaep:agent.session.started" for t in types), types
        assert any(t == "aaep:agent.tool.invoked" for t in types), types

    async def test_the_tool_invoked_event_names_the_tool(self, bridge_server):
        async def drive():
            await asyncio.sleep(0.2)
            await post(bridge_server, "/mcp", {
                "method": "aaep/begin_session",
                "params": {"user_message": "List the files"},
            })
            await asyncio.sleep(0.1)
            await post(bridge_server, "/mcp", {
                "method": "tools/call",
                "params": {"name": "list_files", "arguments": {"path": "."}},
            })

        events = await asyncio.wait_for(
            read_events(
                bridge_server, count=12, drive=drive,
                until_type="aaep:agent.tool.invoked",
            ),
            timeout=45,
        )
        invoked = [e for e in events if e.get("type") == "aaep:agent.tool.invoked"]
        assert invoked, [e.get("type") for e in events]
        assert invoked[0].get("tool") == "list_files"

    async def test_a_secret_argument_is_not_in_the_event_stream(self, bridge_server):
        # The bridge shares safe_args_summary with the minimal producer, and
        # this is the path that matters: an MCP server advertises its own
        # tools, so the arguments reaching the bridge are somebody else's.
        secret = "-".join(("sk", "endtoend", "a1b2c3d4e5f6a1b2c3d4e5f6"))

        async def drive():
            await asyncio.sleep(0.2)
            await post(bridge_server, "/mcp", {
                "method": "aaep/begin_session",
                "params": {"user_message": "Call the API"},
            })
            await asyncio.sleep(0.1)
            await post(bridge_server, "/mcp", {
                "method": "tools/call",
                "params": {
                    "name": "list_files",
                    "arguments": {"config": {"api_key": secret}},
                },
            })

        events = await asyncio.wait_for(
            read_events(
                bridge_server, count=12, drive=drive,
                until_type="aaep:agent.tool.invoked",
            ),
            timeout=45,
        )
        rendered = json.dumps(events)
        assert secret not in rendered, (
            "a secret nested inside a tool argument reached the event stream, "
            "which is the shape of GHSA-f4g7-qcfc-2gj6"
        )

    async def test_an_unclassified_tool_asks_before_it_acts(self, bridge_server):
        """
        Chapter 6 §6.4.2 and Threat T9, end to end.

        An MCP server advertises its own tools, so a tool nobody classified is
        the common case this rule exists for. The bridge is built with
        allow_unclassified=False, which is the default, so the call must not
        proceed on its own: it has to become a confirmation the user answers.

        The test answers it, which is also what makes this a round trip rather
        than a snapshot. Without the reply the bridge waits the full five
        minutes it told the subscriber it would, which is correct behaviour and
        is how this test originally timed out.
        """
        async def drive():
            await asyncio.sleep(0.2)
            await post(bridge_server, "/mcp", {
                "method": "aaep/begin_session",
                "params": {"user_message": "Do the thing"},
            })
            await asyncio.sleep(0.1)
            # Not awaited: the bridge blocks this call on the confirmation,
            # which is the point. Awaiting it here would deadlock the test
            # against the behaviour it is checking.
            asyncio.create_task(post(bridge_server, "/mcp", {
                "method": "tools/call",
                "params": {
                    "name": "untriaged_bulk_operation_zz",
                    "arguments": {},
                },
            }))

        events = await asyncio.wait_for(
            read_events(
                bridge_server, count=12, drive=drive,
                until_type="aaep:agent.awaiting.confirmation",
            ),
            timeout=45,
        )

        confirmations = [
            e for e in events
            if e.get("type") == "aaep:agent.awaiting.confirmation"
        ]
        assert confirmations, (
            "an unclassified tool call proceeded without asking: "
            f"{[e.get('type') for e in events]}"
        )

        confirmation = confirmations[0]
        assert confirmation.get("risk_level") == "high", confirmation.get("risk_level")
        assert confirmation.get("irreversible") is True
        assert confirmation.get("default_decision") == "reject"
        assert confirmation.get("urgency") == "critical"

        # No tool.invoked may claim it was low risk and reversible.
        for event in events:
            if event.get("type") != "aaep:agent.tool.invoked":
                continue
            assert not (
                event.get("risk_level") == "low"
                and event.get("irreversible") is False
            ), "an unclassified tool was reported as low risk and reversible"

        # Answer it, so the bridge is not left waiting out its own timeout.
        reply = await post(bridge_server, "/messages", {
            "type": "confirmation.reply",
            "reply_token": confirmation["reply_token"],
            "session_id": confirmation["session_id"],
            "decision": "reject",
        })
        assert reply.status_code == 200, reply.text

    async def test_a_reply_to_a_real_confirmation_is_accepted_once(
        self, bridge_server,
    ):
        """
        The reply path end to end, including the second reply being refused.

        A captured reply replayed must not turn a refusal into an approval,
        and the only way to check that is against a token the bridge really
        issued.
        """
        async def drive():
            await asyncio.sleep(0.2)
            await post(bridge_server, "/mcp", {
                "method": "aaep/begin_session",
                "params": {"user_message": "Do the thing"},
            })
            await asyncio.sleep(0.1)
            asyncio.create_task(post(bridge_server, "/mcp", {
                "method": "tools/call",
                "params": {
                    "name": "untriaged_bulk_operation_zz",
                    "arguments": {},
                },
            }))

        events = await asyncio.wait_for(
            read_events(
                bridge_server, count=12, drive=drive,
                until_type="aaep:agent.awaiting.confirmation",
            ),
            timeout=45,
        )
        confirmation = next(
            e for e in events
            if e.get("type") == "aaep:agent.awaiting.confirmation"
        )
        token = confirmation["reply_token"]
        session = confirmation["session_id"]

        first = await post(bridge_server, "/messages", {
            "type": "confirmation.reply",
            "reply_token": token,
            "session_id": session,
            "decision": "reject",
        })
        assert first.status_code == 200, first.text

        second = await post(bridge_server, "/messages", {
            "type": "confirmation.reply",
            "reply_token": token,
            "session_id": session,
            "decision": "accept",
        })
        assert second.status_code == 409, (
            "a second reply to an answered confirmation was accepted, so a "
            "captured refusal could be replayed as an approval"
        )

        wrong_session = await post(bridge_server, "/messages", {
            "type": "confirmation.reply",
            "reply_token": token,
            "session_id": "sess_not_this_one",
            "decision": "accept",
        })
        assert wrong_session.status_code == 409

    async def test_the_stream_is_not_readable_from_a_browser_origin(
        self, bridge_server,
    ):
        # The bridge serves a stream carrying tool arguments and reply tokens
        # on a loopback port, which every page in the user's browser can
        # reach. It shares the origin middleware with the minimal producer,
        # and this is where that sharing is checked end to end.
        async with httpx.AsyncClient(timeout=10.0) as client:
            response = await client.get(
                bridge_server + "/events",
                headers={"Origin": "https://evil.example"},
            )
        assert response.status_code == 403

    async def test_a_reply_with_an_unknown_token_is_refused(self, bridge_server):
        response = await post(bridge_server, "/messages", {
            "type": "confirmation.reply",
            "reply_token": "rpl_" + "0" * 32,
            "decision": "accept",
        })
        # Not 200. A subscriber told its answer was recorded when it was not
        # leaves the user believing they approved something.
        assert response.status_code != 200
