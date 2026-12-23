# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for what the Orca bridge decides to say, and at which priority.

Nothing here needs Orca, Speech Dispatcher or a sound card: the announcer,
the reply sender and the two prompts are injected, so a test hands in a list
and reads what the handler put in it.

The priority mapping gets the most attention, because Speech Dispatcher's
priorities carry queue behaviour and the wrong one is not a cosmetic mistake.
`notification` is dropped whenever anything else is speaking, so an event
mapped there can disappear entirely; `important` is never dropped, so an
event mapped there can bury everything else. The mapping has to put each
event where the consequence of its queue behaviour is the one the event
deserves.
"""

from __future__ import annotations

import pytest

from aaep_orca_bridge.announcer import Priority
from aaep_orca_bridge.handler import (
    ALWAYS_IMPORTANT,
    PROGRESS_LIKE,
    Configuration,
    OrcaEventHandler,
    _clarification_announcement,
    _label_for,
    _parse_choices,
    _parse_response_kinds,
)


def make_event(event_type: str, **fields) -> dict:
    """A conforming envelope with whatever this test needs on top."""
    event = {
        "@context": "https://aaep-protocol.org/context/v1",
        "aaep_version": "1.1.0",
        "type": event_type,
        "event_id": "evt_000000000001",
        "session_id": "ses_000000000001",
        "timestamp": "2026-12-23T00:00:00Z",
        "producer": {"name": "test-producer", "version": "1.0.0"},
        "summary_normal": "Something happened.",
    }
    event.update(fields)
    return event


class Recorder:
    """Collects everything the handler asked for."""

    def __init__(self) -> None:
        self.announced: list[tuple[str, Priority, int | None, bool]] = []
        self.replies: list[tuple[str, str, dict]] = []

    def announce(self, text, priority, rate_wpm=None, cancel_first=False):
        self.announced.append((text, priority, rate_wpm, cancel_first))

    def reply(self, reply_token, message_type, payload):
        self.replies.append((reply_token, message_type, payload))

    @property
    def texts(self):
        return [a[0] for a in self.announced]

    @property
    def priorities(self):
        return [a[1] for a in self.announced]

    @property
    def cancels(self):
        return [a[3] for a in self.announced]


def build(recorder: Recorder, **kwargs) -> OrcaEventHandler:
    return OrcaEventHandler(
        announce=recorder.announce, reply=recorder.reply, **kwargs,
    )


class TestPriorityMapping:
    """Where each event lands on Speech Dispatcher's five priorities."""

    def test_an_ordinary_event_is_a_message(self):
        recorder = Recorder()
        build(recorder).handle(make_event("aaep:agent.session.started"))
        assert recorder.priorities == [Priority.MESSAGE]

    def test_a_critical_event_is_important(self):
        recorder = Recorder()
        build(recorder).handle(
            make_event("aaep:agent.session.started", urgency="critical")
        )
        assert recorder.priorities == [Priority.IMPORTANT]

    @pytest.mark.parametrize("event_type", sorted(ALWAYS_IMPORTANT))
    def test_the_events_that_must_not_be_dropped_are_important(self, event_type):
        """
        Each of these is a failure or the agent waiting on a person.

        A producer that left urgency at the default on one of them has made a
        mistake, and the mapping is where it stops being the user's problem.
        The two awaiting events carry a reply token so they reach the branch
        that announces rather than the one that refuses.
        """
        recorder = Recorder()
        handler = build(
            recorder,
            confirm_dialog=lambda *a: "reject",
            clarify_dialog=lambda *a: None,
        )
        handler.handle(make_event(
            event_type,
            action="Do the thing", consequence="It cannot be undone.",
            question="Which one?", timeout_seconds=30,
            reply_token="rpl_0123456789abcdef0123456789abcdef",
        ))
        assert recorder.priorities[0] is Priority.IMPORTANT

    @pytest.mark.parametrize("event_type", sorted(PROGRESS_LIKE))
    def test_progress_uses_the_priority_built_for_it(self, event_type):
        # progress is the one priority whose definition matches what a
        # progress event is: intermediate messages may be skipped, the last
        # one is always spoken.
        recorder = Recorder()
        config = Configuration(announce_progress=True)
        build(recorder, config=config).handle(make_event(event_type))
        assert recorder.priorities == [Priority.PROGRESS]

    def test_streamed_output_is_document_text(self):
        # The agent's own words, at the priority Orca reads text with, so the
        # two do not fight.
        recorder = Recorder()
        build(recorder).handle(
            make_event("aaep:agent.output.streaming", chunk="the first part ")
        )
        assert recorder.priorities == [Priority.TEXT]

    def test_nothing_is_ever_mapped_to_notification(self):
        """
        notification is dropped whenever anything else is speaking.

        An AAEP event that can be dropped silently should not have been
        announced at all, so nothing is mapped there. This walks every event
        type rather than asserting it in prose.
        """
        recorder = Recorder()
        config = Configuration(announce_progress=True)
        handler = build(
            recorder, config=config,
            confirm_dialog=lambda *a: "reject",
            clarify_dialog=lambda *a: None,
        )
        for event_type in [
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
            "aaep:agent.something.unknown",
        ]:
            handler.handle(make_event(
                event_type,
                chunk="some output", status="error",
                action="Do it", consequence="Cannot be undone.",
                question="Which?", timeout_seconds=30,
                reply_token="rpl_0123456789abcdef0123456789abcdef",
            ))
        assert Priority.NOTIFICATION not in recorder.priorities
        assert recorder.announced, "nothing was announced at all"


class TestCancellation:
    """Cutting in costs whatever was being said, so it is rationed."""

    def test_a_waiting_agent_cuts_in(self):
        recorder = Recorder()
        build(recorder, confirm_dialog=lambda *a: "reject").handle(make_event(
            "aaep:agent.awaiting.confirmation",
            action="Delete things", consequence="Gone.", timeout_seconds=30,
            reply_token="rpl_0123456789abcdef0123456789abcdef",
        ))
        assert recorder.cancels[0] is True

    def test_an_ordinary_event_does_not(self):
        recorder = Recorder()
        build(recorder).handle(make_event("aaep:agent.session.started"))
        assert recorder.cancels == [False]

    def test_a_path_that_cannot_cancel_is_not_asked_to(self):
        # spd-say has no handle on its own earlier speech, so asking would be
        # a request the announcer could only ignore.
        recorder = Recorder()
        build(
            recorder, can_cancel=False, confirm_dialog=lambda *a: "reject",
        ).handle(make_event(
            "aaep:agent.awaiting.confirmation",
            action="Delete things", consequence="Gone.", timeout_seconds=30,
            reply_token="rpl_0123456789abcdef0123456789abcdef",
        ))
        assert all(cancel is False for cancel in recorder.cancels)


class TestPace:
    """§3.4.5 and §3.4.6, as they reach the announcer."""

    def test_a_hint_reaches_the_announcer_in_words_per_minute(self):
        # The conversion to Speech Dispatcher's scale belongs to the
        # announcer, so the handler passes the hint through unchanged.
        recorder = Recorder()
        build(recorder).handle(
            make_event("aaep:agent.session.started", pace_wpm=130)
        )
        assert recorder.announced[0][2] == 130

    def test_a_rate_the_user_set_leaves_the_hint_unused(self):
        recorder = Recorder()
        config = Configuration(user_speech_rate_wpm=400)
        build(recorder, config=config).handle(
            make_event("aaep:agent.session.started", pace_wpm=130)
        )
        # None means "send no rate", which leaves Speech Dispatcher at the
        # rate the user configured. §3.4.5.
        assert recorder.announced[0][2] is None

    def test_a_hint_can_be_refused_outright(self):
        recorder = Recorder()
        config = Configuration(honour_pace_wpm=False)
        build(recorder, config=config).handle(
            make_event("aaep:agent.session.started", pace_wpm=130)
        )
        assert recorder.announced[0][2] is None

    def test_a_reduced_progress_event_is_lifted_out_of_progress(self):
        """
        §3.4.6: a `reduced` event is given room rather than buried.

        progress is the priority that allows intermediate messages to be
        skipped, which is the opposite of giving one room, so a reduced event
        is moved up to message.
        """
        recorder = Recorder()
        config = Configuration(announce_progress=True)
        build(recorder, config=config).handle(make_event(
            "aaep:agent.progress.updated", cognitive_load="reduced",
        ))
        assert recorder.priorities == [Priority.MESSAGE]

    def test_a_progress_event_with_no_load_stays_at_progress(self):
        # An absent cognitive_load is not `standard`: it means the producer
        # did not assess it, so nothing changes.
        recorder = Recorder()
        config = Configuration(announce_progress=True)
        build(recorder, config=config).handle(
            make_event("aaep:agent.progress.updated")
        )
        assert recorder.priorities == [Priority.PROGRESS]

    def test_an_unknown_load_value_is_treated_as_absent(self):
        # Forward compatibility: a value from a later version must not make
        # this subscriber behave differently from one that never saw it.
        recorder = Recorder()
        config = Configuration(announce_progress=True)
        build(recorder, config=config).handle(make_event(
            "aaep:agent.progress.updated", cognitive_load="extremely-reduced",
        ))
        assert recorder.priorities == [Priority.PROGRESS]


class TestConfiguration:
    """What a person hears is decided here, not by the producer."""

    def test_progress_is_silent_by_default(self):
        recorder = Recorder()
        handler = build(recorder)
        handler.handle(make_event("aaep:agent.progress.updated"))
        handler.handle(make_event("aaep:agent.state.changed"))
        assert recorder.announced == []

    def test_normal_events_can_be_turned_off(self):
        recorder = Recorder()
        config = Configuration(announce_normal_events=False)
        build(recorder, config=config).handle(
            make_event("aaep:agent.session.started")
        )
        assert recorder.announced == []

    def test_a_successful_tool_is_quiet_and_a_failed_one_is_not(self):
        recorder = Recorder()
        handler = build(recorder)
        handler.handle(make_event("aaep:agent.tool.completed", status="success"))
        assert recorder.announced == []
        handler.handle(make_event("aaep:agent.tool.completed", status="error"))
        assert len(recorder.announced) == 1

    def test_an_unknown_event_type_is_still_announced(self):
        recorder = Recorder()
        build(recorder).handle(
            make_event("aaep:agent.something.new", summary_normal="Something new.")
        )
        assert recorder.texts == ["Something new."]

    def test_a_handler_that_raises_does_not_stop_the_stream(self):
        def explode(text, priority, rate_wpm=None, cancel_first=False):
            raise RuntimeError("the speech server fell over")

        handler = OrcaEventHandler(announce=explode, reply=lambda *a: None)
        handler.handle(make_event("aaep:agent.session.started"))


class TestConfirmation:
    """The flow where a person's answer decides what the agent does."""

    def test_the_question_is_announced_and_the_decision_is_sent(self):
        recorder = Recorder()
        build(recorder, confirm_dialog=lambda *a: "accept").handle(make_event(
            "aaep:agent.awaiting.confirmation",
            action="Send the email", consequence="It cannot be unsent.",
            timeout_seconds=60,
            reply_token="rpl_0123456789abcdef0123456789abcdef",
        ))
        assert "Send the email" in recorder.texts[0]
        assert recorder.replies[0][1] == "confirmation.reply"
        assert recorder.replies[0][2] == {"decision": "accept"}
        assert recorder.texts[-1] == "Accepted."

    def test_with_no_way_to_ask_the_answer_is_reject(self):
        recorder = Recorder()
        build(recorder).handle(make_event(
            "aaep:agent.awaiting.confirmation",
            action="Delete the repository", consequence="Gone for good.",
            timeout_seconds=60,
            reply_token="rpl_0123456789abcdef0123456789abcdef",
        ))
        assert recorder.replies[0][2] == {"decision": "reject"}

    def test_a_confirmation_with_no_reply_token_is_not_presented(self):
        recorder = Recorder()
        asked: list[tuple] = []
        build(
            recorder,
            confirm_dialog=lambda *a: asked.append(a) or "accept",
        ).handle(make_event(
            "aaep:agent.awaiting.confirmation",
            action="Delete things", consequence="Gone.", timeout_seconds=60,
        ))
        assert recorder.announced == []
        assert asked == []
        assert recorder.replies == []


class TestClarification:
    """The flow where the answer is text rather than a decision."""

    def test_an_answer_goes_back_with_its_value_not_its_label(self):
        recorder = Recorder()
        build(recorder, clarify_dialog=lambda *a: "dev").handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which branch?",
            choices=[{"value": "dev", "label": "development"}],
            accepted_response_kinds=["multiple_choice"],
            timeout_seconds=60,
            reply_token="rpl_0123456789abcdef0123456789abcdef",
        ))
        assert recorder.replies[0][2] == {"response": "dev"}
        assert recorder.texts[-1] == "Answer sent: development."

    def test_declining_to_answer_sends_nothing(self):
        recorder = Recorder()
        build(recorder, clarify_dialog=lambda *a: None).handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which branch?", timeout_seconds=60,
            default_response="main",
            reply_token="rpl_0123456789abcdef0123456789abcdef",
        ))
        assert recorder.replies == []
        assert "default" in recorder.texts[-1]

    def test_a_question_with_no_reply_token_is_still_read_out(self):
        recorder = Recorder()
        asked: list[tuple] = []
        build(
            recorder, clarify_dialog=lambda *a: asked.append(a) or "main",
        ).handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which branch?", timeout_seconds=60,
        ))
        assert "Which branch?" in recorder.texts[0]
        assert "cannot be sent back" in recorder.texts[0]
        assert asked == []
        assert recorder.replies == []


class TestChoiceParsing:
    """What the two field names and the malformed shapes turn into."""

    def test_the_1_1_field_name_is_read(self):
        assert _parse_choices(
            {"choices": [{"value": "a", "label": "Apple"}]}
        ) == [("a", "Apple")]

    def test_the_1_0_field_name_is_still_read(self):
        assert _parse_choices(
            {"options": [{"value": "a", "label": "Apple"}]}
        ) == [("a", "Apple")]

    def test_a_choice_with_no_value_is_dropped(self):
        assert _parse_choices({"choices": [{"label": "No value"}]}) == []

    def test_anything_that_is_not_a_list_is_no_choices(self):
        assert _parse_choices({"choices": "main"}) == []
        assert _parse_choices({}) == []

    def test_an_absent_kind_list_means_freetext(self):
        assert _parse_response_kinds({}) == ["freetext"]
        assert _parse_response_kinds({"accepted_response_kinds": []}) == ["freetext"]

    def test_a_label_is_found_for_an_answer(self):
        assert _label_for([("a", "Apple")], "a") == "Apple"
        assert _label_for([("a", "Apple")], "b") == "b"


class TestClarificationAnnouncement:
    """What a person hears before being asked."""

    def test_a_long_choice_list_is_cut_off_with_a_count(self):
        choices = [(str(i), f"Option {i}") for i in range(12)]
        spoken = _clarification_announcement("Pick one", choices, ["multiple_choice"])
        assert "Option 0" in spoken
        assert "7 more" in spoken
        assert "Option 11" not in spoken

    def test_each_question_shape_says_how_to_answer(self):
        assert "yes or no" in _clarification_announcement("Go?", [], ["yes_no"])
        assert "a number" in _clarification_announcement("How many?", [], ["numeric"])
        assert "own words" in _clarification_announcement("Why?", [], ["freetext"])
