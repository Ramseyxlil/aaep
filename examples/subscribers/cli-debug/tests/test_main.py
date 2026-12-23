# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the aaep-listen command line surface.

The flags here decide whether a confirmation is answered by a person or by
the tool, so the tests concentrate on which decision each flag produces and
on refusing a combination that has no single answer.
"""

from __future__ import annotations

import argparse
import json

import httpx
import pytest

from aaep_cli_debug import listener, main as main_module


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
            "agent_id": "cli-debug-tests",
            "agent_version": "1.0.0",
            "agent_name": "CLI debug tests",
        },
        "urgency": "normal",
        "summary_normal": "Assistant is processing your request.",
    }
    event.update(overrides)
    return event


def make_args(**overrides):
    args = argparse.Namespace(
        endpoint="http://localhost:8080",
        save=None,
        validate=False,
        filter_urgency=None,
        filter_type=[],
        filter_session=None,
        auto_reject=False,
        auto_accept=False,
        no_color=True,
        quiet=False,
    )
    for key, value in overrides.items():
        setattr(args, key, value)
    return args


class ReplyRecorder:
    """Captures what the subscriber sends back to the producer."""

    def __init__(self):
        self.replies = []

    def handler(self, request):
        self.replies.append(json.loads(request.content))
        return httpx.Response(202)


# === Argument parsing ===

class TestArgumentParsing:

    def test_endpoint_is_required(self, capsys):
        with pytest.raises(SystemExit) as exc:
            main_module.main([])
        assert exc.value.code == 2
        assert "endpoint" in capsys.readouterr().err

    def test_auto_accept_and_auto_reject_together_are_refused(self, capsys):
        # There is no sensible answer to "accept everything and reject
        # everything", and guessing one would decide an irreversible action.
        code = main_module.main(
            ["--endpoint", "http://localhost:8080", "--auto-accept", "--auto-reject"]
        )
        assert code == 2
        assert "mutually exclusive" in capsys.readouterr().err

    def test_version_reports_the_spec_version_too(self, capsys):
        from aaep_cli_debug import __aaep_spec_version__

        with pytest.raises(SystemExit) as exc:
            main_module.main(["--version"])
        assert exc.value.code == 0
        out = capsys.readouterr().out
        assert "aaep-listen" in out
        assert f"AAEP spec {__aaep_spec_version__}" in out

    def test_filter_type_is_repeatable(self, capsys):
        with pytest.raises(SystemExit):
            main_module.main(
                [
                    "--endpoint",
                    "http://localhost:8080",
                    "--filter-type",
                    "a",
                    "--filter-type",
                    "b",
                    "--version",
                ]
            )
        assert "aaep-listen" in capsys.readouterr().out

    def test_filter_urgency_rejects_an_unknown_value(self, capsys):
        with pytest.raises(SystemExit) as exc:
            main_module.main(
                ["--endpoint", "http://localhost:8080", "--filter-urgency", "loud"]
            )
        assert exc.value.code == 2
        assert "loud" in capsys.readouterr().err


# === Event handling ===

class TestHandleEvent:

    @pytest.fixture(autouse=True)
    def no_color(self):
        listener.disable_color()

    async def test_prints_an_event_that_passes_the_filter(self, capsys):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(202))
        ) as client:
            await main_module._handle_event(
                make_event(),
                args=make_args(),
                filter_predicate=lambda e: True,
                http_client=client,
                compact=False,
            )
        assert "aaep:agent.session.started" in capsys.readouterr().out

    async def test_prints_nothing_for_an_event_the_filter_drops(self, capsys):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(202))
        ) as client:
            await main_module._handle_event(
                make_event(),
                args=make_args(),
                filter_predicate=lambda e: False,
                http_client=client,
                compact=False,
            )
        assert capsys.readouterr().out == ""

    async def test_a_filtered_out_confirmation_sends_no_reply(self):
        # A filter is a display choice. It must not silently answer on the
        # user's behalf for events they were never shown.
        recorder = ReplyRecorder()
        event = make_event(
            type="aaep:agent.awaiting.confirmation", reply_token="rt_abc123"
        )
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(recorder.handler)
        ) as client:
            await main_module._handle_event(
                event,
                args=make_args(auto_accept=True),
                filter_predicate=lambda e: False,
                http_client=client,
                compact=False,
            )
        assert recorder.replies == []

    async def test_auto_reject_sends_a_rejection(self):
        recorder = ReplyRecorder()
        event = make_event(
            type="aaep:agent.awaiting.confirmation", reply_token="rt_abc123"
        )
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(recorder.handler)
        ) as client:
            await main_module._handle_event(
                event,
                args=make_args(auto_reject=True),
                filter_predicate=lambda e: True,
                http_client=client,
                compact=False,
            )
        assert len(recorder.replies) == 1
        assert recorder.replies[0]["type"] == "confirmation.reply"
        assert recorder.replies[0]["decision"] == "reject"
        assert recorder.replies[0]["reply_token"] == "rt_abc123"

    async def test_auto_accept_sends_an_acceptance(self):
        recorder = ReplyRecorder()
        event = make_event(
            type="aaep:agent.awaiting.confirmation", reply_token="rt_abc123"
        )
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(recorder.handler)
        ) as client:
            await main_module._handle_event(
                event,
                args=make_args(auto_accept=True),
                filter_predicate=lambda e: True,
                http_client=client,
                compact=False,
            )
        assert recorder.replies[0]["decision"] == "accept"

    async def test_without_an_auto_flag_the_user_is_asked(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda: "y")
        recorder = ReplyRecorder()
        event = make_event(
            type="aaep:agent.awaiting.confirmation", reply_token="rt_abc123"
        )
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(recorder.handler)
        ) as client:
            await main_module._handle_event(
                event,
                args=make_args(),
                filter_predicate=lambda e: True,
                http_client=client,
                compact=False,
            )
        assert recorder.replies[0]["decision"] == "accept"

    async def test_a_confirmation_with_no_reply_token_gets_no_reply(self):
        recorder = ReplyRecorder()
        event = make_event(type="aaep:agent.awaiting.confirmation")
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(recorder.handler)
        ) as client:
            await main_module._handle_event(
                event,
                args=make_args(auto_reject=True),
                filter_predicate=lambda e: True,
                http_client=client,
                compact=False,
            )
        assert recorder.replies == []

    async def test_an_ordinary_event_gets_no_reply(self):
        recorder = ReplyRecorder()
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(recorder.handler)
        ) as client:
            await main_module._handle_event(
                make_event(reply_token="rt_abc123"),
                args=make_args(auto_reject=True),
                filter_predicate=lambda e: True,
                http_client=client,
                compact=False,
            )
        assert recorder.replies == []

    async def test_a_clarification_is_answered_from_user_input(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda: "2")
        recorder = ReplyRecorder()
        event = make_event(
            type="aaep:agent.awaiting.clarification",
            reply_token="rt_abc123",
            question="Which account?",
            options=["Savings", "Current"],
        )
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(recorder.handler)
        ) as client:
            await main_module._handle_event(
                event,
                args=make_args(),
                filter_predicate=lambda e: True,
                http_client=client,
                compact=False,
            )
        assert recorder.replies[0]["type"] == "clarification.reply"
        assert recorder.replies[0]["response"] == "Current"

    async def test_an_unanswerable_clarification_still_unblocks_the_agent(
        self, monkeypatch
    ):
        # An empty answer is not a good answer, but leaving the agent waiting
        # for a reply that will never come is worse.
        def raise_eof():
            raise EOFError

        monkeypatch.setattr("builtins.input", raise_eof)
        recorder = ReplyRecorder()
        event = make_event(
            type="aaep:agent.awaiting.clarification", reply_token="rt_abc123"
        )
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(recorder.handler)
        ) as client:
            await main_module._handle_event(
                event,
                args=make_args(),
                filter_predicate=lambda e: True,
                http_client=client,
                compact=False,
            )
        assert recorder.replies[0]["response"] == ""

    async def test_auto_mode_answers_a_clarification_with_nothing(self):
        recorder = ReplyRecorder()
        event = make_event(
            type="aaep:agent.awaiting.clarification",
            reply_token="rt_abc123",
            options=["Savings", "Current"],
        )
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(recorder.handler)
        ) as client:
            await main_module._handle_event(
                event,
                args=make_args(auto_reject=True),
                filter_predicate=lambda e: True,
                http_client=client,
                compact=False,
            )
        assert recorder.replies[0]["response"] == ""

    async def test_compact_mode_prints_one_json_line(self, capsys):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(202))
        ) as client:
            await main_module._handle_event(
                make_event(),
                args=make_args(quiet=True),
                filter_predicate=lambda e: True,
                http_client=client,
                compact=True,
            )
        out = capsys.readouterr().out.strip()
        assert json.loads(out)["type"] == "aaep:agent.session.started"

    async def test_a_failed_reply_is_reported_rather_than_swallowed(self, capsys):
        event = make_event(
            type="aaep:agent.awaiting.confirmation", reply_token="rt_abc123"
        )
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(500))
        ) as client:
            await main_module._handle_event(
                event,
                args=make_args(auto_reject=True),
                filter_predicate=lambda e: True,
                http_client=client,
                compact=False,
            )
        assert "not delivered" in capsys.readouterr().err
