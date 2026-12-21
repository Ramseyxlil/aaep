# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the CLI debug subscriber.

This subscriber is the one an implementer runs first, so what it prints is
how most people form their idea of what an AAEP stream looks like. Two
things matter more than the rest and are tested hardest here:

  the formatter never drops a field it claims to show, because a missing
  consequence line on a confirmation is the difference between an informed
  decision and a blind one

  an unanswered confirmation is a rejection, never an acceptance. Pressing
  Enter, closing the terminal and sending EOF all have to mean reject, or
  someone who cannot answer in time has an irreversible action taken for
  them
"""

from __future__ import annotations

import asyncio
import io
import json
from datetime import datetime, timezone

import httpx
import pytest

from aaep_cli_debug import listener


# === Fixtures ===

@pytest.fixture(autouse=True)
def no_color():
    """Colors off, so assertions compare text rather than escape codes."""
    listener.disable_color()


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


def sse(*events: dict) -> str:
    return "".join(
        f"event: aaep\ndata: {json.dumps(e, ensure_ascii=False)}\n\n" for e in events
    )


# Captured before any test patches httpx.AsyncClient. listener.httpx is the
# httpx module itself, so patching the attribute there patches it everywhere,
# including inside the factory below.
_REAL_ASYNC_CLIENT = httpx.AsyncClient


def mock_client_factory(handler):
    """Return a replacement for httpx.AsyncClient bound to a mock transport."""

    def factory(*args, **kwargs):
        kwargs.pop("timeout", None)
        kwargs.pop("transport", None)
        return _REAL_ASYNC_CLIENT(transport=httpx.MockTransport(handler), **kwargs)

    return factory


# === format_event: the headline ===

class TestFormatEventHeadline:

    def test_includes_the_event_type(self):
        out = listener.format_event(make_event())
        assert "aaep:agent.session.started" in out

    def test_includes_the_normal_summary(self):
        out = listener.format_event(make_event())
        assert "Assistant is processing your request." in out

    def test_formats_the_timestamp_as_wall_clock(self):
        out = listener.format_event(make_event())
        assert "[14:22:11.342]" in out

    def test_survives_an_unparseable_timestamp(self):
        out = listener.format_event(make_event(timestamp="not a timestamp"))
        assert "aaep:agent.session.started" in out

    def test_survives_a_missing_timestamp(self):
        event = make_event()
        del event["timestamp"]
        out = listener.format_event(event)
        assert "aaep:agent.session.started" in out

    def test_survives_a_missing_type(self):
        event = make_event()
        del event["type"]
        assert "<unknown>" in listener.format_event(event)

    def test_marks_critical_urgency(self):
        normal = listener.format_event(make_event(urgency="normal"))
        critical = listener.format_event(make_event(urgency="critical"))
        assert critical.startswith("!!")
        assert not normal.startswith("!!")

    def test_critical_marker_survives_colour_being_off(self):
        # With colours stripped, a marker built only out of escape codes would
        # vanish and a critical event would read as an ordinary one.
        critical = listener.format_event(make_event(urgency="critical"))
        assert "!!" in critical


# === format_event: the detail fields ===

class TestFormatEventDetails:

    def test_shows_every_declared_field_for_a_confirmation(self):
        event = make_event(
            type="aaep:agent.awaiting.confirmation",
            action="Transfer 50000 NGN to Ade Bello",
            consequence="The money leaves your account immediately.",
            risk_level="high",
            irreversible=True,
            default_decision="reject",
            timeout_seconds=120,
        )
        out = listener.format_event(event)
        for field in listener._DETAIL_FIELDS["aaep:agent.awaiting.confirmation"]:
            assert field in out, f"{field} was not shown"

    def test_shows_the_consequence_text_itself(self):
        # The field name alone is not enough: someone has to be able to read
        # what will happen.
        event = make_event(
            type="aaep:agent.awaiting.confirmation",
            consequence="The money leaves your account immediately.",
        )
        assert "The money leaves your account immediately." in listener.format_event(event)

    def test_shows_irreversible_even_when_false(self):
        event = make_event(type="aaep:agent.awaiting.confirmation", irreversible=False)
        assert "irreversible" in listener.format_event(event)
        assert "False" in listener.format_event(event)

    def test_shows_zero_progress(self):
        # 0 is falsy. A formatter that tested truthiness would hide the start
        # of every progress bar.
        event = make_event(type="aaep:agent.progress.updated", progress_percent=0)
        out = listener.format_event(event)
        assert "progress_percent" in out
        assert "0" in out

    def test_omits_fields_that_are_absent(self):
        event = make_event(type="aaep:agent.awaiting.confirmation", action="Delete file")
        out = listener.format_event(event)
        assert "action" in out
        assert "consequence" not in out

    def test_omits_fields_that_are_null(self):
        event = make_event(
            type="aaep:agent.tool.completed", tool="fetch_balance", error_message=None
        )
        out = listener.format_event(event)
        assert "tool" in out
        assert "error_message" not in out

    def test_joins_list_values(self):
        event = make_event(tools_available=["fetch_balance", "draft_plan"])
        assert "fetch_balance, draft_plan" in listener.format_event(event)

    def test_renders_clarification_options(self):
        event = make_event(
            type="aaep:agent.awaiting.clarification",
            question="Which account?",
            options=["Savings", "Current"],
        )
        out = listener.format_event(event)
        assert "Which account?" in out
        assert "Savings, Current" in out

    def test_truncates_a_very_long_value(self):
        event = make_event(type="aaep:agent.session.started", request_text="x" * 500)
        out = listener.format_event(event)
        assert "..." in out
        assert len(max(out.split("\n"), key=len)) < 300

    def test_shows_no_details_for_an_unknown_type(self):
        event = make_event(type="aaep:vendor.custom.thing", action="something")
        out = listener.format_event(event)
        assert out.count("\n") == 0

    def test_every_core_event_type_has_a_detail_list(self):
        core = {
            "aaep:agent.session.started",
            "aaep:agent.session.completed",
            "aaep:agent.session.errored",
            "aaep:agent.session.cancelled",
            "aaep:agent.state.changed",
            "aaep:agent.progress.updated",
            "aaep:agent.tool.invoked",
            "aaep:agent.tool.completed",
            "aaep:agent.output.streaming",
            "aaep:agent.awaiting.confirmation",
            "aaep:agent.awaiting.clarification",
            "aaep:agent.handoff.requested",
        }
        assert core == set(listener._DETAIL_FIELDS), (
            "the formatter's detail map has drifted from the 12 core event types"
        )


# === format_event: compact mode ===

class TestCompactMode:

    def test_emits_one_line(self):
        out = listener.format_event(make_event(), compact=True)
        assert "\n" not in out

    def test_round_trips_through_json(self):
        event = make_event()
        assert json.loads(listener.format_event(event, compact=True)) == event

    def test_keeps_non_ascii_text_readable(self):
        # Escaped \uXXXX in a Yoruba summary is unreadable in a terminal and
        # unusable as a paste-back-in test case.
        event = make_event(summary_normal="Ẹ jọ̀wọ́, dúró díẹ̀.")
        out = listener.format_event(event, compact=True)
        assert "Ẹ jọ̀wọ́" in out


# === SSE parsing ===

class TestParseSSEMessage:

    def test_parses_a_data_line(self):
        assert listener._parse_sse_message('data: {"a": 1}') == {"a": 1}

    def test_strips_one_leading_space_only(self):
        assert listener._parse_sse_message('data:  {"a": 1}') == {"a": 1}

    def test_joins_multi_line_data(self):
        message = 'data: {"a":\ndata: 1}'
        assert listener._parse_sse_message(message) == {"a": 1}

    def test_ignores_the_event_field(self):
        message = 'event: aaep\ndata: {"a": 1}'
        assert listener._parse_sse_message(message) == {"a": 1}

    def test_ignores_comment_lines(self):
        message = ': keep-alive\ndata: {"a": 1}'
        assert listener._parse_sse_message(message) == {"a": 1}

    def test_returns_none_for_a_keepalive_with_no_data(self):
        assert listener._parse_sse_message(": keep-alive") is None

    def test_returns_none_for_malformed_json(self):
        assert listener._parse_sse_message("data: {not json") is None

    def test_returns_none_for_a_json_array(self):
        # An AAEP event is an object. A bare array would break every caller
        # that does event.get(...).
        assert listener._parse_sse_message("data: [1, 2]") is None

    def test_returns_none_for_a_json_scalar(self):
        assert listener._parse_sse_message("data: 42") is None


# === Filters ===

class TestMakeFilter:

    def test_no_filters_accepts_everything(self):
        assert listener.make_filter()(make_event()) is True

    def test_filters_by_exact_type(self):
        f = listener.make_filter(filter_types={"aaep:agent.session.started"})
        assert f(make_event()) is True
        assert f(make_event(type="aaep:agent.session.completed")) is False

    def test_filters_by_type_suffix(self):
        f = listener.make_filter(filter_types={"session.started"})
        assert f(make_event()) is True

    def test_filters_by_urgency(self):
        f = listener.make_filter(filter_urgency="critical")
        assert f(make_event(urgency="critical")) is True
        assert f(make_event(urgency="normal")) is False

    def test_filters_by_session(self):
        f = listener.make_filter(filter_session="sess_2c91a7b4d23f1e88")
        assert f(make_event()) is True
        assert f(make_event(session_id="sess_other")) is False

    def test_filters_combine_with_and(self):
        f = listener.make_filter(
            filter_types={"aaep:agent.session.started"}, filter_urgency="critical"
        )
        assert f(make_event(urgency="critical")) is True
        assert f(make_event(urgency="normal")) is False

    def test_an_event_with_no_type_does_not_match_a_type_filter(self):
        f = listener.make_filter(filter_types={"aaep:agent.session.started"})
        event = make_event()
        del event["type"]
        assert f(event) is False


# === Confirmation prompting: the fail-closed path ===

class TestPromptForConfirmation:

    def test_y_accepts(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda: "y")
        assert listener.prompt_for_confirmation(make_event()) == "accept"

    def test_yes_accepts(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda: "yes")
        assert listener.prompt_for_confirmation(make_event()) == "accept"

    def test_is_case_insensitive(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda: "YES")
        assert listener.prompt_for_confirmation(make_event()) == "accept"

    def test_ignores_surrounding_whitespace(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda: "  y  ")
        assert listener.prompt_for_confirmation(make_event()) == "accept"

    def test_n_rejects(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda: "n")
        assert listener.prompt_for_confirmation(make_event()) == "reject"

    def test_pressing_enter_rejects(self, monkeypatch):
        # The default has to be the safe one.
        monkeypatch.setattr("builtins.input", lambda: "")
        assert listener.prompt_for_confirmation(make_event()) == "reject"

    def test_eof_rejects(self, monkeypatch):
        def raise_eof():
            raise EOFError

        monkeypatch.setattr("builtins.input", raise_eof)
        assert listener.prompt_for_confirmation(make_event()) == "reject"

    def test_interrupt_rejects(self, monkeypatch):
        def raise_interrupt():
            raise KeyboardInterrupt

        monkeypatch.setattr("builtins.input", raise_interrupt)
        assert listener.prompt_for_confirmation(make_event()) == "reject"

    def test_question_mark_shows_the_event_then_asks_again(self, monkeypatch, capsys):
        replies = iter(["?", "y"])
        monkeypatch.setattr("builtins.input", lambda: next(replies))
        event = make_event(
            type="aaep:agent.awaiting.confirmation",
            consequence="The money leaves your account immediately.",
        )
        assert listener.prompt_for_confirmation(event) == "accept"
        assert "The money leaves your account immediately." in capsys.readouterr().err

    def test_an_unrecognised_answer_asks_again_rather_than_accepting(
        self, monkeypatch
    ):
        replies = iter(["maybe", "later", "n"])
        monkeypatch.setattr("builtins.input", lambda: next(replies))
        assert listener.prompt_for_confirmation(make_event()) == "reject"

    def test_prompts_on_stderr_so_the_event_stream_stays_pipeable(
        self, monkeypatch, capsys
    ):
        monkeypatch.setattr("builtins.input", lambda: "n")
        listener.prompt_for_confirmation(make_event())
        captured = capsys.readouterr()
        assert "Accept this action?" in captured.err
        assert "Accept this action?" not in captured.out


# === Clarification prompting ===

class TestPromptForClarification:

    def test_selects_an_option_by_number(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda: "2")
        event = make_event(options=["Savings", "Current"])
        assert listener.prompt_for_clarification(event) == "Current"

    def test_lists_the_options_for_the_user(self, monkeypatch, capsys):
        monkeypatch.setattr("builtins.input", lambda: "1")
        listener.prompt_for_clarification(make_event(options=["Savings", "Current"]))
        err = capsys.readouterr().err
        assert "1. Savings" in err
        assert "2. Current" in err

    def test_multi_select_returns_every_chosen_option(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda: "1,2")
        event = make_event(options=["Savings", "Current"], multi_select=True)
        assert listener.prompt_for_clarification(event) == ["Savings", "Current"]

    def test_multi_select_tolerates_spaces(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda: " 2 , 1 ")
        event = make_event(options=["Savings", "Current"], multi_select=True)
        assert listener.prompt_for_clarification(event) == ["Current", "Savings"]

    def test_multi_select_drops_out_of_range_numbers(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda: "1,9")
        event = make_event(options=["Savings", "Current"], multi_select=True)
        assert listener.prompt_for_clarification(event) == ["Savings"]

    def test_out_of_range_single_choice_falls_back_to_free_form(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda: "9")
        event = make_event(options=["Savings"], free_form_allowed=True)
        assert listener.prompt_for_clarification(event) == "9"

    def test_out_of_range_single_choice_is_dropped_when_free_form_is_not_allowed(
        self, monkeypatch
    ):
        monkeypatch.setattr("builtins.input", lambda: "9")
        event = make_event(options=["Savings"], free_form_allowed=False)
        assert listener.prompt_for_clarification(event) is None

    def test_free_text_when_there_are_no_options(self, monkeypatch):
        monkeypatch.setattr("builtins.input", lambda: "the current account")
        assert listener.prompt_for_clarification(make_event()) == "the current account"

    def test_eof_returns_none_rather_than_a_guess(self, monkeypatch):
        def raise_eof():
            raise EOFError

        monkeypatch.setattr("builtins.input", raise_eof)
        assert listener.prompt_for_clarification(make_event(options=["A", "B"])) is None

    def test_eof_on_free_text_returns_none(self, monkeypatch):
        def raise_eof():
            raise EOFError

        monkeypatch.setattr("builtins.input", raise_eof)
        assert listener.prompt_for_clarification(make_event()) is None


# === Reply transport ===

class TestSendReply:

    async def test_posts_to_the_messages_endpoint(self):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            seen["body"] = json.loads(request.content)
            return httpx.Response(202)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            ok = await listener.send_reply(
                endpoint="http://localhost:8080",
                reply_token="rt_abc123",
                message_type="confirmation.reply",
                payload={"decision": "reject"},
                client=client,
            )

        assert ok is True
        assert seen["url"] == "http://localhost:8080/messages"
        assert seen["body"]["type"] == "confirmation.reply"
        assert seen["body"]["reply_token"] == "rt_abc123"
        assert seen["body"]["decision"] == "reject"
        # The reply timestamp has to be UTC with a Z suffix, like every other
        # AAEP timestamp, not a naive local time.
        stamp = seen["body"]["timestamp"]
        assert stamp.endswith("Z"), stamp
        parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        assert parsed.tzinfo is not None
        assert abs((datetime.now(timezone.utc) - parsed).total_seconds()) < 60

    async def test_does_not_double_the_slash_on_a_trailing_slash_endpoint(self):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            return httpx.Response(202)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await listener.send_reply(
                endpoint="http://localhost:8080/",
                reply_token="rt_abc123",
                message_type="confirmation.reply",
                payload={"decision": "reject"},
                client=client,
            )
        assert seen["url"] == "http://localhost:8080/messages"

    async def test_reports_failure_on_a_4xx(self):
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(404))
        ) as client:
            ok = await listener.send_reply(
                endpoint="http://localhost:8080",
                reply_token="rt_abc123",
                message_type="confirmation.reply",
                payload={"decision": "reject"},
                client=client,
            )
        assert ok is False

    async def test_reports_failure_rather_than_raising_on_a_transport_error(self):
        def handler(request):
            raise httpx.ConnectError("refused", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            ok = await listener.send_reply(
                endpoint="http://localhost:8080",
                reply_token="rt_abc123",
                message_type="confirmation.reply",
                payload={"decision": "reject"},
                client=client,
            )
        assert ok is False


# === The SSE consumer ===

class TestListen:

    async def test_consumes_every_event_and_reports_the_count(self, monkeypatch):
        events = [make_event(sequence_number=i) for i in range(3)]
        monkeypatch.setattr(
            listener.httpx,
            "AsyncClient",
            mock_client_factory(lambda r: httpx.Response(200, text=sse(*events))),
        )
        seen = []
        count, reason = await listener.listen(
            "http://localhost:8080", on_event=seen.append
        )
        assert count == 3
        assert reason == "completed"
        assert [e["sequence_number"] for e in seen] == [0, 1, 2]

    async def test_requests_the_events_path(self, monkeypatch):
        seen = {}

        def handler(request):
            seen["url"] = str(request.url)
            seen["accept"] = request.headers.get("accept")
            return httpx.Response(200, text="")

        monkeypatch.setattr(
            listener.httpx, "AsyncClient", mock_client_factory(handler)
        )
        await listener.listen("http://localhost:8080")
        assert seen["url"] == "http://localhost:8080/events"
        assert seen["accept"] == "text/event-stream"

    async def test_awaits_an_async_callback(self, monkeypatch):
        monkeypatch.setattr(
            listener.httpx,
            "AsyncClient",
            mock_client_factory(
                lambda r: httpx.Response(200, text=sse(make_event()))
            ),
        )
        seen = []

        async def on_event(event):
            await asyncio.sleep(0)
            seen.append(event)

        count, _ = await listener.listen("http://localhost:8080", on_event=on_event)
        assert count == 1
        assert len(seen) == 1

    async def test_saves_one_json_object_per_line(self, monkeypatch):
        events = [make_event(sequence_number=i) for i in range(2)]
        monkeypatch.setattr(
            listener.httpx,
            "AsyncClient",
            mock_client_factory(lambda r: httpx.Response(200, text=sse(*events))),
        )
        sink = io.StringIO()
        await listener.listen("http://localhost:8080", save_stream=sink)
        lines = [line for line in sink.getvalue().split("\n") if line]
        assert len(lines) == 2
        assert [json.loads(line)["sequence_number"] for line in lines] == [0, 1]

    async def test_saved_non_ascii_text_is_not_escaped(self, monkeypatch):
        event = make_event(summary_normal="Ẹ jọ̀wọ́, dúró díẹ̀.")
        monkeypatch.setattr(
            listener.httpx,
            "AsyncClient",
            mock_client_factory(lambda r: httpx.Response(200, text=sse(event))),
        )
        sink = io.StringIO()
        await listener.listen("http://localhost:8080", save_stream=sink)
        assert "Ẹ jọ̀wọ́" in sink.getvalue()

    async def test_skips_keepalives_without_counting_them(self, monkeypatch):
        body = ": keep-alive\n\n" + sse(make_event()) + ": keep-alive\n\n"
        monkeypatch.setattr(
            listener.httpx,
            "AsyncClient",
            mock_client_factory(lambda r: httpx.Response(200, text=body)),
        )
        count, reason = await listener.listen("http://localhost:8080")
        assert count == 1
        assert reason == "completed"

    async def test_skips_a_malformed_message_and_keeps_going(self, monkeypatch):
        body = "data: {broken\n\n" + sse(make_event())
        monkeypatch.setattr(
            listener.httpx,
            "AsyncClient",
            mock_client_factory(lambda r: httpx.Response(200, text=body)),
        )
        count, reason = await listener.listen("http://localhost:8080")
        assert count == 1
        assert reason == "completed"

    async def test_reports_a_connection_error_rather_than_raising(self, monkeypatch):
        def handler(request):
            raise httpx.ConnectError("refused", request=request)

        monkeypatch.setattr(
            listener.httpx, "AsyncClient", mock_client_factory(handler)
        )
        count, reason = await listener.listen("http://localhost:8080")
        assert count == 0
        assert reason.startswith("connection_error")

    async def test_reports_an_http_status_rather_than_raising(self, monkeypatch):
        monkeypatch.setattr(
            listener.httpx,
            "AsyncClient",
            mock_client_factory(lambda r: httpx.Response(503)),
        )
        count, reason = await listener.listen("http://localhost:8080")
        assert count == 0
        assert reason == "http_503"

    async def test_stops_when_the_cancel_event_is_set(self, monkeypatch):
        cancel = asyncio.Event()
        cancel.set()
        monkeypatch.setattr(
            listener.httpx,
            "AsyncClient",
            mock_client_factory(
                lambda r: httpx.Response(200, text=sse(*[make_event()] * 5))
            ),
        )
        count, reason = await listener.listen(
            "http://localhost:8080", cancel_event=cancel
        )
        assert reason == "interrupted"
        assert count == 0


# === Validation hook ===

class TestValidator:

    def test_is_none_when_aaep_tools_is_not_installed(self, monkeypatch):
        import builtins

        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name.startswith("aaep_tools"):
                raise ImportError("not installed")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", fake_import)
        assert listener._make_validator() is None

    def test_accepts_a_valid_event_when_aaep_tools_is_installed(self):
        pytest.importorskip("aaep_tools.validate")
        validate = listener._make_validator()
        assert validate is not None
        assert validate(make_event()) is None

    def test_describes_an_invalid_event(self):
        pytest.importorskip("aaep_tools.validate")
        validate = listener._make_validator()
        assert validate is not None
        message = validate(make_event(event_id="not-an-id"))
        assert message is not None
        assert "event_id" in message
