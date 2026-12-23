# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the Narrator bridge event handler.

The handler decides what Narrator says and when it interrupts. Three things
are load-bearing and tested closely:

  critical events are assertive, so an error or a confirmation request
  interrupts whatever is being read rather than queueing behind it

  a confirmation with no dialog available is rejected, and the reply is
  still sent. Silence would leave the agent waiting on a person who was
  never asked

  the handler never raises out of handle(). One malformed event must not
  take the bridge down and leave the user with no announcements at all

No Windows, Narrator or UI Automation is needed for any of this. The
announcer is a callback, so the tests record what would have been spoken.
"""

from __future__ import annotations

import pytest

from aaep_narrator_bridge.handler import (
    AnnouncementPriority,
    Configuration,
    NarratorEventHandler,
)


# === Test doubles ===

class Recorder:
    """Records announcements and replies instead of speaking or sending them."""

    def __init__(self):
        self.announcements: list[tuple[str, AnnouncementPriority, int | None]] = []
        self.replies: list[tuple[str, str, dict]] = []

    def announce(self, text, priority, rate_wpm=None):
        # rate_wpm was added in 1.1.0 alongside the pace_wpm envelope field.
        # It is None when nothing should change, which is the common case.
        self.announcements.append((text, priority, rate_wpm))

    def reply(self, reply_token, message_type, payload):
        self.replies.append((reply_token, message_type, payload))

    @property
    def spoken(self) -> list[str]:
        """Announcements Narrator would actually voice, in order."""
        return [
            text
            for text, priority, _ in self.announcements
            if priority is not AnnouncementPriority.LOG_ONLY
        ]

    @property
    def text(self) -> str:
        return " | ".join(text for text, _, _ in self.announcements)


@pytest.fixture
def recorder():
    return Recorder()


def build(recorder, *, confirm=None, clarify=None, **config_kwargs):
    return NarratorEventHandler(
        announce=recorder.announce,
        reply=recorder.reply,
        confirm_dialog=confirm,
        clarify_dialog=clarify,
        config=Configuration(**config_kwargs),
    )


class ClarifyRecorder:
    """
    Stands in for a clarification dialog, recording what it was asked.

    `answer` is what it returns. None means the user gave no answer, which the
    producer's default_response covers and is not a failure.
    """

    def __init__(self, answer: str | None = "savings"):
        self.answer = answer
        self.calls: list[tuple[str, list, list, int]] = []

    def __call__(self, question, choices, kinds, timeout_seconds):
        self.calls.append((question, choices, kinds, timeout_seconds))
        return self.answer


def make_event(event_type, **fields):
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


CORE_EVENT_TYPES = [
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
]


# === Dispatch coverage ===

class TestDispatch:

    def test_every_core_event_type_is_handled(self):
        assert set(CORE_EVENT_TYPES) == set(NarratorEventHandler._dispatch), (
            "the dispatch table has drifted from the 12 core event types"
        )

    @pytest.mark.parametrize("event_type", CORE_EVENT_TYPES)
    def test_no_core_event_type_raises(self, recorder, event_type):
        # Called with nothing but the envelope: every handler has to cope with
        # its own optional fields being absent.
        handler = build(recorder, confirm=lambda a, c, t: "reject")
        handler.handle(make_event(event_type))

    def test_an_unknown_event_type_is_still_announced(self, recorder):
        # A subscriber that stays silent on a vendor extension tells the user
        # less than one that reads the summary it was given.
        handler = build(recorder)
        handler.handle(make_event("aaep:vendor.custom.thing"))
        assert recorder.spoken == ["Something happened."]

    def test_an_unknown_event_type_with_no_summary_says_nothing(self, recorder):
        handler = build(recorder)
        handler.handle(make_event("aaep:vendor.custom.thing", summary_normal=""))
        assert recorder.announcements == []

    def test_an_event_with_no_type_does_not_raise(self, recorder):
        build(recorder).handle({"summary_normal": "No type here."})

    def test_a_handler_that_raises_does_not_escape(self, recorder):
        # One bad event must not end the bridge and silence every later one.
        def exploding_confirm(action, consequence, timeout):
            raise RuntimeError("dialog crashed")

        handler = build(recorder, confirm=exploding_confirm)
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        handler.handle(make_event("aaep:agent.session.completed"))
        assert "Something happened." in recorder.spoken


# === Priority ===

class TestPriority:

    def test_normal_urgency_queues(self, recorder):
        handler = build(recorder)
        handler.handle(make_event("aaep:agent.session.started"))
        assert recorder.announcements[0][1] is AnnouncementPriority.POLITE

    def test_critical_urgency_interrupts(self, recorder):
        handler = build(recorder)
        handler.handle(make_event("aaep:agent.session.started", urgency="critical"))
        assert recorder.announcements[0][1] is AnnouncementPriority.ASSERTIVE

    def test_an_error_interrupts_even_at_normal_urgency(self, recorder):
        # The spec marks errors critical, but a producer that gets the urgency
        # wrong should not cost the user the announcement.
        handler = build(recorder)
        handler.handle(make_event("aaep:agent.session.errored", urgency="normal"))
        assert recorder.announcements[0][1] is AnnouncementPriority.ASSERTIVE

    def test_a_confirmation_request_interrupts(self, recorder):
        handler = build(recorder, confirm=lambda a, c, t: "reject")
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert recorder.announcements[0][1] is AnnouncementPriority.ASSERTIVE

    def test_a_clarification_request_interrupts(self, recorder):
        handler = build(recorder)
        handler.handle(make_event("aaep:agent.awaiting.clarification"))
        assert recorder.announcements[0][1] is AnnouncementPriority.ASSERTIVE

    def test_a_handoff_request_interrupts(self, recorder):
        handler = build(recorder)
        handler.handle(make_event("aaep:agent.handoff.requested"))
        assert recorder.announcements[0][1] is AnnouncementPriority.ASSERTIVE

    def test_streaming_output_queues_rather_than_interrupting(self, recorder):
        # Interrupting on every chunk would make continuous output unreadable.
        handler = build(recorder)
        handler.handle(
            make_event(
                "aaep:agent.output.streaming", chunk="part one ", urgency="critical"
            )
        )
        assert recorder.announcements[0][1] is AnnouncementPriority.POLITE


# === Configuration gating ===

class TestConfiguration:

    def test_normal_events_are_announced_by_default(self, recorder):
        build(recorder).handle(make_event("aaep:agent.session.started"))
        assert recorder.spoken == ["Something happened."]

    def test_turning_normal_events_off_silences_them(self, recorder):
        handler = build(recorder, announce_normal_events=False)
        handler.handle(make_event("aaep:agent.session.started"))
        handler.handle(make_event("aaep:agent.session.completed"))
        handler.handle(make_event("aaep:agent.tool.invoked"))
        assert recorder.announcements == []

    def test_turning_normal_events_off_does_not_silence_errors(self, recorder):
        # An error is never an ordinary event.
        handler = build(recorder, announce_normal_events=False)
        handler.handle(make_event("aaep:agent.session.errored"))
        assert recorder.spoken

    def test_turning_normal_events_off_does_not_silence_confirmations(self, recorder):
        handler = build(
            recorder, announce_normal_events=False, confirm=lambda a, c, t: "reject"
        )
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert recorder.spoken

    def test_progress_is_off_by_default(self, recorder):
        handler = build(recorder)
        handler.handle(make_event("aaep:agent.progress.updated"))
        handler.handle(make_event("aaep:agent.state.changed"))
        assert recorder.announcements == []

    def test_progress_is_logged_rather_than_spoken_when_enabled(self, recorder):
        # Reading every percentage aloud buries everything else.
        handler = build(recorder, announce_progress=True)
        handler.handle(make_event("aaep:agent.progress.updated"))
        assert len(recorder.announcements) == 1
        assert recorder.announcements[0][1] is AnnouncementPriority.LOG_ONLY
        assert recorder.spoken == []

    def test_a_reduced_progress_event_is_lifted_out_of_log_only(self, recorder):
        """
        §3.4.6: a `reduced` event is given room rather than buried.

        This used to be computed and discarded. The adjustment raised the
        priority and the progress handler then announced at a hardcoded
        LOG_ONLY, so marking an event `reduced` made no difference to
        anybody, which is the opposite of what the field is for.
        """
        handler = build(recorder, announce_progress=True)
        handler.handle(
            make_event("aaep:agent.progress.updated", cognitive_load="reduced")
        )
        assert recorder.announcements[0][1] is AnnouncementPriority.POLITE

    def test_a_progress_event_with_no_load_stays_log_only(self, recorder):
        # An absent cognitive_load is not `standard`: it means the producer
        # did not assess it, so nothing changes.
        handler = build(recorder, announce_progress=True)
        handler.handle(make_event("aaep:agent.state.changed"))
        assert recorder.announcements[0][1] is AnnouncementPriority.LOG_ONLY

    def test_the_default_endpoint_is_localhost(self):
        assert Configuration().endpoints == ["http://localhost:8080"]

    def test_the_default_is_to_wait_indefinitely_for_a_person(self):
        # A non-zero auto-reject timeout would decide for someone who reads
        # slowly. Zero means wait.
        assert Configuration().auto_reject_after_seconds == 0


# === Tool events ===

class TestToolEvents:

    def test_a_failed_tool_is_announced_even_with_progress_off(self, recorder):
        handler = build(recorder, announce_progress=False)
        handler.handle(
            make_event(
                "aaep:agent.tool.completed",
                status="error",
                summary_normal="Transfer failed.",
            )
        )
        assert recorder.spoken == ["Transfer failed."]

    def test_a_successful_tool_is_quiet_with_progress_off(self, recorder):
        handler = build(recorder, announce_progress=False)
        handler.handle(make_event("aaep:agent.tool.completed", status="success"))
        assert recorder.announcements == []

    def test_a_successful_tool_is_announced_with_progress_on(self, recorder):
        handler = build(recorder, announce_progress=True)
        handler.handle(make_event("aaep:agent.tool.completed", status="success"))
        assert recorder.spoken == ["Something happened."]

    def test_a_tool_with_no_status_is_announced(self, recorder):
        # Absent is not the same as successful.
        handler = build(recorder, announce_progress=False)
        handler.handle(make_event("aaep:agent.tool.completed"))
        assert recorder.spoken == ["Something happened."]


# === Errors ===

class TestErrors:

    def test_a_recoverable_error_says_so(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event(
                "aaep:agent.session.errored",
                summary_normal="Could not reach the bank.",
                recoverable=True,
            )
        )
        assert "Recoverable" in recorder.text

    def test_an_unrecoverable_error_does_not_claim_to_be_recoverable(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.session.errored", recoverable=False)
        )
        assert "Recoverable" not in recorder.text

    def test_an_error_with_no_summary_still_says_something(self, recorder):
        handler = build(recorder)
        handler.handle(make_event("aaep:agent.session.errored", summary_normal=""))
        assert recorder.spoken == ["Agent error."]

    def test_a_cancellation_with_no_summary_still_says_something(self, recorder):
        handler = build(recorder)
        handler.handle(make_event("aaep:agent.session.cancelled", summary_normal=""))
        assert recorder.spoken == ["Session cancelled."]


# === Streaming ===

class TestStreaming:

    def test_the_chunk_is_announced_not_the_summary(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event(
                "aaep:agent.output.streaming",
                chunk="The balance is 42,000 naira.",
                summary_normal="Streaming output.",
            )
        )
        assert recorder.spoken == ["The balance is 42,000 naira."]

    def test_an_empty_chunk_says_nothing(self, recorder):
        handler = build(recorder)
        handler.handle(make_event("aaep:agent.output.streaming", chunk=""))
        assert recorder.announcements == []

    def test_chunks_are_announced_in_order(self, recorder):
        handler = build(recorder)
        for chunk in ("One. ", "Two. ", "Three."):
            handler.handle(make_event("aaep:agent.output.streaming", chunk=chunk))
        assert recorder.spoken == ["One. ", "Two. ", "Three."]


# === Confirmation: the fail-closed path ===

class TestConfirmation:

    def test_the_action_and_consequence_are_both_announced(self, recorder):
        handler = build(recorder, confirm=lambda a, c, t: "reject")
        handler.handle(
            make_event(
                "aaep:agent.awaiting.confirmation",
                reply_token="rt_abc123",
                action="Transfer 50000 NGN to Ade Bello",
                consequence="The money leaves your account immediately.",
            )
        )
        text = recorder.text
        assert "Transfer 50000 NGN to Ade Bello" in text
        assert "The money leaves your account immediately." in text

    def test_the_user_is_told_a_dialog_is_coming(self, recorder):
        handler = build(recorder, confirm=lambda a, c, t: "reject")
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert "dialog" in recorder.text.lower()

    def test_accepting_sends_accept(self, recorder):
        handler = build(recorder, confirm=lambda a, c, t: "accept")
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert recorder.replies == [
            ("rt_abc123", "confirmation.reply", {"decision": "accept"})
        ]

    def test_rejecting_sends_reject(self, recorder):
        handler = build(recorder, confirm=lambda a, c, t: "reject")
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert recorder.replies == [
            ("rt_abc123", "confirmation.reply", {"decision": "reject"})
        ]

    def test_no_dialog_means_reject(self, recorder):
        # Nobody was asked, so nothing was agreed to.
        handler = build(recorder, confirm=None)
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert recorder.replies[0][2] == {"decision": "reject"}

    def test_no_dialog_still_sends_a_reply(self, recorder):
        # Rejecting silently leaves the agent waiting until it times out.
        handler = build(recorder, confirm=None)
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert len(recorder.replies) == 1

    def test_the_decision_is_read_back(self, recorder):
        handler = build(recorder, confirm=lambda a, c, t: "accept")
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert "Accepted." in recorder.text

    def test_a_rejection_is_read_back(self, recorder):
        handler = build(recorder, confirm=lambda a, c, t: "reject")
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert "Rejected." in recorder.text

    def test_the_read_back_interrupts(self, recorder):
        # The user needs to hear which way it went before anything else.
        handler = build(recorder, confirm=lambda a, c, t: "accept")
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert recorder.announcements[-1][1] is AnnouncementPriority.ASSERTIVE

    def test_an_unexpected_decision_string_is_not_read_back_as_accepted(
        self, recorder
    ):
        handler = build(recorder, confirm=lambda a, c, t: "maybe")
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert "Rejected." in recorder.text
        assert "Accepted." not in recorder.text

    def test_no_reply_token_means_no_dialog_and_no_reply(self, recorder):
        # With no token there is nothing to reply to, so asking the user to
        # decide would waste their time on a decision that goes nowhere.
        handler = build(recorder, confirm=lambda a, c, t: "accept")
        handler.handle(make_event("aaep:agent.awaiting.confirmation"))
        assert recorder.replies == []
        assert recorder.announcements == []

    def test_the_timeout_is_passed_to_the_dialog(self, recorder):
        seen = {}

        def confirm(action, consequence, timeout):
            seen["timeout"] = timeout
            return "reject"

        handler = build(recorder, confirm=confirm)
        handler.handle(
            make_event(
                "aaep:agent.awaiting.confirmation",
                reply_token="rt_abc123",
                timeout_seconds=45,
            )
        )
        assert seen["timeout"] == 45

    def test_a_missing_timeout_defaults_to_five_minutes(self, recorder):
        seen = {}

        def confirm(action, consequence, timeout):
            seen["timeout"] = timeout
            return "reject"

        handler = build(recorder, confirm=confirm)
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert seen["timeout"] == 300


# === Clarification ===

class TestClarification:

    def test_the_question_is_announced(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.awaiting.clarification", question="Which account?")
        )
        assert "Which account?" in recorder.text

    def test_a_missing_question_falls_back_to_the_summary(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event(
                "aaep:agent.awaiting.clarification", summary_normal="Please clarify."
            )
        )
        assert "Please clarify." in recorder.text

    def test_an_answer_goes_back_to_the_producer(self, recorder):
        dialog = ClarifyRecorder(answer="savings")
        handler = build(recorder, clarify=dialog)
        handler.handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which account?",
            reply_token="rpl_abc123",
            timeout_seconds=120,
        ))
        assert recorder.replies == [
            ("rpl_abc123", "clarification.reply", {"response": "savings"}),
        ]

    def test_the_dialog_is_asked_the_producers_question(self, recorder):
        dialog = ClarifyRecorder()
        handler = build(recorder, clarify=dialog)
        handler.handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which account should I use?",
            reply_token="rpl_abc123",
            timeout_seconds=90,
        ))
        question, choices, kinds, timeout = dialog.calls[0]
        assert question == "Which account should I use?"
        assert timeout == 90

    def test_the_choices_reach_the_dialog_as_value_and_label(self, recorder):
        dialog = ClarifyRecorder(answer="acct_7821")
        handler = build(recorder, clarify=dialog)
        handler.handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which account?",
            reply_token="rpl_abc123",
            accepted_response_kinds=["multiple_choice"],
            choices=[
                {"value": "acct_7821", "label": "Current account"},
                {"value": "acct_3344", "label": "Savings"},
            ],
        ))
        _, choices, kinds, _ = dialog.calls[0]
        assert choices == [
            ("acct_7821", "Current account"),
            ("acct_3344", "Savings"),
        ]
        assert kinds == ["multiple_choice"]

    def test_the_choices_are_read_out_numbered(self, recorder):
        # A screen reader user hearing "Which account?" and nothing else has
        # to go looking for the dialog to find out what the options are.
        handler = build(recorder, clarify=ClarifyRecorder())
        handler.handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which account?",
            reply_token="rpl_abc123",
            choices=[
                {"value": "acct_7821", "label": "Current account"},
                {"value": "acct_3344", "label": "Savings"},
            ],
        ))
        assert "1: Current account" in recorder.text
        assert "2: Savings" in recorder.text

    def test_the_answer_is_confirmed_back_by_label_not_value(self, recorder):
        # The producer's value may be acct_7821 where the label was "Current
        # account". Reading the value back tells the user nothing about what
        # they just chose.
        handler = build(recorder, clarify=ClarifyRecorder(answer="acct_7821"))
        handler.handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which account?",
            reply_token="rpl_abc123",
            choices=[{"value": "acct_7821", "label": "Current account"}],
        ))
        assert "Current account" in recorder.text
        assert "acct_7821" not in recorder.text

    def test_a_free_form_answer_is_confirmed_back_as_itself(self, recorder):
        handler = build(recorder, clarify=ClarifyRecorder(answer="the blue one"))
        handler.handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which one?",
            reply_token="rpl_abc123",
        ))
        assert "the blue one" in recorder.text

    def test_the_user_is_told_the_answer_was_sent(self, recorder):
        # A reply that silently went nowhere is indistinguishable from one
        # that was never sent, and for somebody who cannot see the screen that
        # is the whole difference.
        handler = build(recorder, clarify=ClarifyRecorder(answer="savings"))
        handler.handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which account?",
            reply_token="rpl_abc123",
        ))
        assert "Answer sent" in recorder.text

    def test_declining_to_answer_sends_nothing(self, recorder):
        # Not a failure. The producer advertised a timeout and a
        # default_response, and a user who declines is exercising that.
        handler = build(recorder, clarify=ClarifyRecorder(answer=None))
        handler.handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which account?",
            reply_token="rpl_abc123",
        ))
        assert recorder.replies == []
        assert "default" in recorder.text.lower()

    def test_with_no_dialog_the_question_is_still_announced(self, recorder):
        handler = build(recorder)
        handler.handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which account?",
            reply_token="rpl_abc123",
        ))
        assert "Which account?" in recorder.text

    def test_with_no_dialog_no_answer_is_invented(self, recorder):
        # Sending something would be worse than sending nothing: the producer
        # would act on an answer the user never gave.
        handler = build(recorder)
        handler.handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which account?",
            reply_token="rpl_abc123",
        ))
        assert recorder.replies == []

    def test_with_no_dialog_the_producers_default_is_named(self, recorder):
        handler = build(recorder)
        handler.handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which account?",
            reply_token="rpl_abc123",
            default_response="savings",
            timeout_seconds=90,
        ))
        assert "savings" in recorder.text
        assert "90" in recorder.text

    def test_a_clarification_with_no_reply_token_is_still_announced(self, recorder):
        # A user hearing a question with no way to answer is better informed
        # than a user hearing silence, and the producer is at fault.
        handler = build(recorder, clarify=ClarifyRecorder())
        handler.handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which account?",
        ))
        assert "Which account?" in recorder.text
        assert recorder.replies == []

    def test_a_choice_with_no_label_is_dropped(self, recorder):
        # A button with nothing to read out is a button nobody can identify.
        dialog = ClarifyRecorder()
        handler = build(recorder, clarify=dialog)
        handler.handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which?",
            reply_token="rpl_abc123",
            choices=[
                {"value": "a", "label": "Account A"},
                {"value": "b"},
            ],
        ))
        _, choices, _, _ = dialog.calls[0]
        assert choices == [("a", "Account A")]

    def test_a_response_kind_the_host_does_not_know_is_dropped(self, recorder):
        # Forward compatibility: a host cannot offer an input method it does
        # not have, and guessing would mean offering the wrong one.
        dialog = ClarifyRecorder()
        handler = build(recorder, clarify=dialog)
        handler.handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which?",
            reply_token="rpl_abc123",
            accepted_response_kinds=["freetext", "telepathy"],
        ))
        _, _, kinds, _ = dialog.calls[0]
        assert kinds == ["freetext"]

    def test_a_yes_no_question_says_so(self, recorder):
        handler = build(recorder, clarify=ClarifyRecorder(answer="yes"))
        handler.handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Proceed?",
            reply_token="rpl_abc123",
            accepted_response_kinds=["yes_no"],
        ))
        assert "yes or no" in recorder.text

    def test_a_numeric_question_says_so(self, recorder):
        handler = build(recorder, clarify=ClarifyRecorder(answer="7"))
        handler.handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="How many?",
            reply_token="rpl_abc123",
            accepted_response_kinds=["numeric"],
        ))
        assert "a number" in recorder.text

    def test_the_question_is_announced_before_the_dialog_opens(self, recorder):
        # Narrator has to surface the question whether or not the dialog gets
        # focus. Checked by recording what had been announced at the moment
        # the dialog was asked.
        announced_when_asked: list[str] = []

        class Watching(ClarifyRecorder):
            def __call__(self, question, choices, kinds, timeout_seconds):
                announced_when_asked.append(recorder.text)
                return super().__call__(question, choices, kinds, timeout_seconds)

        handler = build(recorder, clarify=Watching())
        handler.handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which account?",
            reply_token="rpl_abc123",
        ))
        assert "Which account?" in announced_when_asked[0]


# === Handoff ===

class TestHandoff:

    def test_the_target_and_reason_are_announced(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event(
                "aaep:agent.handoff.requested",
                handoff_target="human-support",
                reason="needs a decision only you can make",
            )
        )
        text = recorder.text
        assert "human-support" in text
        assert "needs a decision only you can make" in text

    def test_a_handoff_with_no_detail_still_says_something(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.handoff.requested", summary_normal="")
        )
        assert recorder.spoken == ["Agent requesting handoff."]


# === Language selection ===

class TestLanguageSelection:

    def test_a_matching_language_uses_the_summary_directly(self, recorder):
        handler = build(recorder, preferred_languages=["en"])
        handler.handle(
            make_event(
                "aaep:agent.session.started",
                language="en",
                summary_normal="Working on it.",
            )
        )
        assert recorder.spoken == ["Working on it."]

    def test_an_event_with_no_language_is_treated_as_english(self, recorder):
        handler = build(recorder, preferred_languages=["en"])
        handler.handle(
            make_event("aaep:agent.session.started", summary_normal="Working on it.")
        )
        assert recorder.spoken == ["Working on it."]

    def test_a_non_matching_language_still_produces_text(self, recorder):
        # Whether the multilingual extension is installed or not, the user
        # gets the summary rather than silence.
        handler = build(recorder, preferred_languages=["yo"])
        handler.handle(
            make_event(
                "aaep:agent.session.started",
                language="en",
                summary_normal="Working on it.",
            )
        )
        assert recorder.spoken

    def test_the_multilingual_extension_is_used_when_installed(self, recorder):
        # With the extension installed, a Yoruba-preferring user hears Yoruba
        # even though the producer only sent English.
        pytest.importorskip("aaep_ext_african_languages")
        handler = build(recorder, preferred_languages=["yo"])
        handler.handle(
            make_event(
                "aaep:agent.session.started",
                language="en",
                summary_normal="Working on it.",
                agent_name="Helper",
            )
        )
        assert recorder.spoken
        assert recorder.spoken[0] != "Working on it."
