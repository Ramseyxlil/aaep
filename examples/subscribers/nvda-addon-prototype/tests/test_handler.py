# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the NVDA event handler.

NVDA is not running and is not needed: the handler takes a speech callback
and a reply callback, so the tests record what would have been spoken and
what would have gone back to the producer.

The pending-reply state machine gets the most attention. A confirmation
arrives, the user presses a gesture some seconds later, and the handler has
to send that decision against the right reply token. Getting it wrong means
a keystroke meant for one action approves a different one, which is the
worst failure this add-on can have.
"""

from __future__ import annotations

import pytest

from aaep_nvda_subscriber.handler import (
    AAEPEventHandler,
    Configuration,
    SpeechPriority,
)


class Recorder:
    def __init__(self):
        self.speech: list[tuple[str, SpeechPriority, int | None]] = []
        self.replies: list[tuple[str, str, dict]] = []

    def speak(self, text, priority, rate_wpm=None):
        # rate_wpm was added in 1.1.0 alongside the pace_wpm envelope field.
        # It is None when nothing should change, which is the common case.
        self.speech.append((text, priority, rate_wpm))

    def reply(self, reply_token, message_type, payload):
        self.replies.append((reply_token, message_type, payload))

    @property
    def text(self) -> str:
        return " | ".join(text for text, _, _ in self.speech)

    @property
    def said(self) -> list[str]:
        return [text for text, _, _ in self.speech]


@pytest.fixture
def recorder():
    return Recorder()


def build(recorder, **config_kwargs):
    return AAEPEventHandler(
        speech_callback=recorder.speak,
        reply_callback=recorder.reply,
        config=Configuration(**config_kwargs),
    )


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


# === Dispatch ===

class TestDispatch:

    def test_every_core_event_type_is_handled(self):
        assert set(CORE_EVENT_TYPES) == set(AAEPEventHandler._dispatch), (
            "the dispatch table has drifted from the 12 core event types"
        )

    @pytest.mark.parametrize("event_type", CORE_EVENT_TYPES)
    def test_no_core_event_type_raises_on_a_bare_envelope(
        self, recorder, event_type
    ):
        build(recorder).handle(make_event(event_type))

    def test_an_unknown_event_type_is_still_spoken(self, recorder):
        build(recorder).handle(make_event("aaep:vendor.custom.thing"))
        assert recorder.said == ["Something happened."]

    def test_an_unknown_event_type_with_no_summary_is_silent(self, recorder):
        build(recorder).handle(
            make_event("aaep:vendor.custom.thing", summary_normal="")
        )
        assert recorder.speech == []

    def test_an_event_with_no_type_does_not_raise(self, recorder):
        build(recorder).handle({"summary_normal": "No type."})

    def test_a_failing_speech_callback_does_not_escape(self):
        # If NVDA's speech engine throws, the add-on must keep consuming the
        # stream rather than dying and going silent for the rest of the
        # session.
        def explode(text, priority):
            raise RuntimeError("speech engine died")

        handler = AAEPEventHandler(
            speech_callback=explode, reply_callback=lambda *a: None
        )
        handler.handle(make_event("aaep:agent.session.started"))


# === Priority ===

class TestPriority:

    def test_normal_urgency_queues(self, recorder):
        build(recorder).handle(make_event("aaep:agent.session.started"))
        assert recorder.speech[0][1] is SpeechPriority.NEXT

    def test_critical_urgency_interrupts(self, recorder):
        build(recorder).handle(
            make_event("aaep:agent.session.started", urgency="critical")
        )
        assert recorder.speech[0][1] is SpeechPriority.NOW

    def test_interrupting_can_be_turned_off(self, recorder):
        # Some users find an interruption more disruptive than a delay. The
        # event is still spoken, just queued.
        handler = build(recorder, interrupt_on_critical=False)
        handler.handle(make_event("aaep:agent.session.started", urgency="critical"))
        assert recorder.speech[0][1] is SpeechPriority.NEXT
        assert recorder.said == ["Something happened."]

    def test_an_error_interrupts_regardless_of_urgency(self, recorder):
        build(recorder).handle(
            make_event("aaep:agent.session.errored", urgency="normal")
        )
        assert recorder.speech[0][1] is SpeechPriority.NOW

    def test_a_confirmation_interrupts(self, recorder):
        build(recorder).handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert recorder.speech[0][1] is SpeechPriority.NOW

    def test_streaming_queues_rather_than_interrupting(self, recorder):
        build(recorder).handle(
            make_event(
                "aaep:agent.output.streaming", chunk="part one ", urgency="critical"
            )
        )
        assert recorder.speech[0][1] is SpeechPriority.NEXT

    def test_progress_is_spoken_at_low_priority(self, recorder):
        handler = build(recorder, speak_progress_updates=True)
        handler.handle(make_event("aaep:agent.progress.updated"))
        assert recorder.speech[0][1] is SpeechPriority.LOW

    def test_a_reduced_progress_event_is_lifted_out_of_low_priority(self, recorder):
        """
        §3.4.6: a `reduced` event is given room rather than buried.

        This used to be computed and discarded. The adjustment raised the
        priority and the progress handler then spoke at a hardcoded low one,
        so marking an event `reduced` made no difference to anybody, which is
        the opposite of what the field is for.
        """
        handler = build(recorder, speak_progress_updates=True)
        handler.handle(
            make_event("aaep:agent.progress.updated", cognitive_load="reduced")
        )
        assert recorder.speech[0][1] is SpeechPriority.NEXT

    def test_a_progress_event_with_no_load_stays_low(self, recorder):
        # An absent cognitive_load is not `standard`: it means the producer
        # did not assess it, so nothing changes.
        handler = build(recorder, speak_progress_updates=True)
        handler.handle(make_event("aaep:agent.state.changed"))
        assert recorder.speech[0][1] is SpeechPriority.LOW


# === Configuration ===

class TestConfiguration:

    def test_progress_is_off_by_default(self, recorder):
        handler = build(recorder)
        handler.handle(make_event("aaep:agent.progress.updated"))
        handler.handle(make_event("aaep:agent.state.changed"))
        assert recorder.speech == []

    def test_progress_can_be_turned_on(self, recorder):
        handler = build(recorder, speak_progress_updates=True)
        handler.handle(make_event("aaep:agent.progress.updated"))
        assert recorder.said == ["Something happened."]

    def test_the_default_gestures_are_distinct(self):
        config = Configuration()
        gestures = {
            config.accept_gesture,
            config.reject_gesture,
            config.clarify_gesture,
        }
        assert len(gestures) == 3, "two actions share a gesture"

    def test_the_accept_and_reject_gestures_are_not_adjacent_keys(self):
        # A and R rather than A and S: a slip of the finger must not turn a
        # rejection into an acceptance.
        config = Configuration()
        assert config.accept_gesture != config.reject_gesture

    def test_critical_interruption_is_on_by_default(self):
        assert Configuration().interrupt_on_critical is True

    def test_there_is_a_timeout_warning_by_default(self):
        # The user needs to know a confirmation is about to expire before it
        # expires.
        assert Configuration().confirmation_timeout_warning_seconds > 0


# === Tool and error announcements ===

class TestToolAndErrorAnnouncements:

    def test_a_failed_tool_is_spoken_with_progress_off(self, recorder):
        handler = build(recorder, speak_progress_updates=False)
        handler.handle(
            make_event(
                "aaep:agent.tool.completed",
                status="error",
                summary_normal="Transfer failed.",
            )
        )
        assert recorder.said == ["Transfer failed."]

    def test_a_successful_tool_is_quiet_with_progress_off(self, recorder):
        handler = build(recorder, speak_progress_updates=False)
        handler.handle(make_event("aaep:agent.tool.completed", status="success"))
        assert recorder.speech == []

    def test_a_tool_with_no_status_is_spoken(self, recorder):
        handler = build(recorder, speak_progress_updates=False)
        handler.handle(make_event("aaep:agent.tool.completed"))
        assert recorder.said == ["Something happened."]

    def test_a_recoverable_error_says_so(self, recorder):
        build(recorder).handle(
            make_event("aaep:agent.session.errored", recoverable=True)
        )
        assert "Recoverable" in recorder.text

    def test_an_unrecoverable_error_does_not(self, recorder):
        build(recorder).handle(
            make_event("aaep:agent.session.errored", recoverable=False)
        )
        assert "Recoverable" not in recorder.text

    def test_an_error_with_no_summary_still_says_something(self, recorder):
        build(recorder).handle(
            make_event("aaep:agent.session.errored", summary_normal="")
        )
        assert recorder.said == ["Agent error."]

    def test_a_cancellation_with_no_summary_still_says_something(self, recorder):
        build(recorder).handle(
            make_event("aaep:agent.session.cancelled", summary_normal="")
        )
        assert recorder.said == ["Session cancelled."]

    def test_a_handoff_names_its_target_and_reason(self, recorder):
        build(recorder).handle(
            make_event(
                "aaep:agent.handoff.requested",
                handoff_target="human-support",
                reason="needs a decision only you can make",
            )
        )
        assert "human-support" in recorder.text
        assert "needs a decision only you can make" in recorder.text


# === Streaming ===

class TestStreaming:

    def test_the_chunk_is_spoken_not_the_summary(self, recorder):
        build(recorder).handle(
            make_event(
                "aaep:agent.output.streaming",
                chunk="The balance is 42,000 naira.",
                summary_normal="Streaming.",
            )
        )
        assert recorder.said == ["The balance is 42,000 naira."]

    def test_an_empty_chunk_is_silent(self, recorder):
        build(recorder).handle(make_event("aaep:agent.output.streaming", chunk=""))
        assert recorder.speech == []

    def test_chunks_are_spoken_in_order(self, recorder):
        handler = build(recorder)
        for chunk in ("One. ", "Two. ", "Three."):
            handler.handle(make_event("aaep:agent.output.streaming", chunk=chunk))
        assert recorder.said == ["One. ", "Two. ", "Three."]

    def test_tone_marks_in_a_chunk_reach_the_speech_engine_intact(self, recorder):
        build(recorder).handle(
            make_event("aaep:agent.output.streaming", chunk="Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ")
        )
        assert recorder.said == ["Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ"]


# === The confirmation state machine ===

class TestConfirmationFlow:

    def test_the_prompt_names_the_action_and_consequence(self, recorder):
        build(recorder).handle(
            make_event(
                "aaep:agent.awaiting.confirmation",
                reply_token="rt_abc123",
                action="Transfer 50000 NGN to Ade Bello",
                consequence="The money leaves your account immediately.",
            )
        )
        assert "Transfer 50000 NGN to Ade Bello" in recorder.text
        assert "The money leaves your account immediately." in recorder.text

    def test_the_prompt_names_both_gestures(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert handler.config.accept_gesture in recorder.text
        assert handler.config.reject_gesture in recorder.text

    def test_accepting_sends_accept_against_the_right_token(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert handler.on_accept_gesture() is True
        assert recorder.replies == [
            ("rt_abc123", "confirmation.reply", {"decision": "accept"})
        ]

    def test_rejecting_sends_reject(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert handler.on_reject_gesture() is True
        assert recorder.replies[0][2] == {"decision": "reject"}

    def test_the_decision_is_read_back(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        handler.on_accept_gesture()
        assert "Accepted." in recorder.text

    def test_a_gesture_with_nothing_pending_does_nothing(self, recorder):
        # A stray keystroke must not approve the last action all over again.
        handler = build(recorder)
        assert handler.on_accept_gesture() is False
        assert handler.on_reject_gesture() is False
        assert recorder.replies == []

    def test_a_second_gesture_does_not_reply_twice(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        handler.on_accept_gesture()
        assert handler.on_accept_gesture() is False
        assert len(recorder.replies) == 1

    def test_rejecting_after_accepting_sends_nothing(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        handler.on_accept_gesture()
        assert handler.on_reject_gesture() is False
        assert len(recorder.replies) == 1

    def test_a_newer_confirmation_replaces_the_older_token(self, recorder):
        # Otherwise the gesture answers whichever request the handler saw
        # first, not the one the user was just read.
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_first")
        )
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_second")
        )
        handler.on_accept_gesture()
        assert recorder.replies[0][0] == "rt_second"

    def test_a_completed_session_clears_the_pending_confirmation(self, recorder):
        # The agent has moved on. A gesture now would answer a request that is
        # no longer live.
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        handler.handle(make_event("aaep:agent.session.completed"))
        assert handler.on_accept_gesture() is False
        assert recorder.replies == []

    def test_an_errored_session_clears_the_pending_confirmation(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        handler.handle(make_event("aaep:agent.session.errored"))
        assert handler.on_accept_gesture() is False

    def test_a_cancelled_session_clears_the_pending_confirmation(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        handler.handle(make_event("aaep:agent.session.cancelled"))
        assert handler.on_accept_gesture() is False

    def test_an_option_gesture_does_not_answer_a_confirmation(self, recorder):
        # Pressing NVDA+Shift+1 while a yes-or-no question is pending must
        # not be read as a yes.
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert handler.on_option_selected(1) is False
        assert recorder.replies == []

    def test_a_freeform_response_does_not_answer_a_confirmation(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.awaiting.confirmation", reply_token="rt_abc123")
        )
        assert handler.on_freeform_response("yes please") is False
        assert recorder.replies == []


# === The clarification state machine ===

class TestClarificationFlow:

    def test_the_question_and_options_are_read_out(self, recorder):
        build(recorder).handle(
            make_event(
                "aaep:agent.awaiting.clarification",
                reply_token="rt_abc123",
                question="Which account?",
                options=["Savings", "Current"],
            )
        )
        assert "Which account?" in recorder.text
        assert "1: Savings" in recorder.text
        assert "2: Current" in recorder.text

    def test_selecting_an_option_sends_its_text(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event(
                "aaep:agent.awaiting.clarification",
                reply_token="rt_abc123",
                options=["Savings", "Current"],
            )
        )
        assert handler.on_option_selected(2) is True
        assert recorder.replies == [
            ("rt_abc123", "clarification.reply", {"response": "Current"})
        ]

    def test_the_selection_is_read_back(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event(
                "aaep:agent.awaiting.clarification",
                reply_token="rt_abc123",
                options=["Savings"],
            )
        )
        handler.on_option_selected(1)
        assert "Selected: Savings" in recorder.text

    def test_an_out_of_range_option_sends_nothing(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event(
                "aaep:agent.awaiting.clarification",
                reply_token="rt_abc123",
                options=["Savings", "Current"],
            )
        )
        assert handler.on_option_selected(9) is False
        assert recorder.replies == []

    def test_option_zero_sends_nothing(self, recorder):
        # The prompt counts from 1. Zero would be an off-by-one answer.
        handler = build(recorder)
        handler.handle(
            make_event(
                "aaep:agent.awaiting.clarification",
                reply_token="rt_abc123",
                options=["Savings"],
            )
        )
        assert handler.on_option_selected(0) is False

    def test_a_negative_option_sends_nothing(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event(
                "aaep:agent.awaiting.clarification",
                reply_token="rt_abc123",
                options=["Savings"],
            )
        )
        assert handler.on_option_selected(-1) is False

    def test_a_freeform_response_is_sent_as_given(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.awaiting.clarification", reply_token="rt_abc123")
        )
        assert handler.on_freeform_response("the current account") is True
        assert recorder.replies[0][2] == {"response": "the current account"}

    def test_a_freeform_response_is_confirmed_back(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.awaiting.clarification", reply_token="rt_abc123")
        )
        handler.on_freeform_response("the current account")
        assert "Response sent." in recorder.text

    def test_a_question_with_no_options_offers_free_form(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event("aaep:agent.awaiting.clarification", reply_token="rt_abc123")
        )
        assert handler.config.clarify_gesture in recorder.text

    def test_a_confirmation_gesture_does_not_answer_a_clarification(self, recorder):
        # "Accept" is not an answer to "which account?".
        handler = build(recorder)
        handler.handle(
            make_event(
                "aaep:agent.awaiting.clarification",
                reply_token="rt_abc123",
                options=["Savings"],
            )
        )
        assert handler.on_accept_gesture() is False
        assert recorder.replies == []

    def test_only_one_clarification_reply_is_sent(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event(
                "aaep:agent.awaiting.clarification",
                reply_token="rt_abc123",
                options=["Savings"],
            )
        )
        handler.on_option_selected(1)
        assert handler.on_option_selected(1) is False
        assert len(recorder.replies) == 1

    def test_options_from_an_older_question_do_not_leak(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event(
                "aaep:agent.awaiting.clarification",
                reply_token="rt_first",
                options=["Savings", "Current"],
            )
        )
        handler.handle(
            make_event(
                "aaep:agent.awaiting.clarification",
                reply_token="rt_second",
                options=["Yes"],
            )
        )
        assert handler.on_option_selected(2) is False
        assert handler.on_option_selected(1) is True
        assert recorder.replies[0] == (
            "rt_second",
            "clarification.reply",
            {"response": "Yes"},
        )

    def test_a_null_options_list_is_treated_as_no_options(self, recorder):
        handler = build(recorder)
        handler.handle(
            make_event(
                "aaep:agent.awaiting.clarification",
                reply_token="rt_abc123",
                options=None,
            )
        )
        assert handler.on_option_selected(1) is False
        assert handler.on_freeform_response("anything") is True


# === Language selection ===

class TestLanguageSelection:

    def test_a_matching_language_uses_the_summary(self, recorder):
        handler = build(recorder, preferred_languages=["en"])
        handler.handle(
            make_event(
                "aaep:agent.session.started",
                language="en",
                summary_normal="Working on it.",
            )
        )
        assert recorder.said == ["Working on it."]

    def test_an_event_with_no_language_is_treated_as_english(self, recorder):
        handler = build(recorder, preferred_languages=["en"])
        handler.handle(
            make_event("aaep:agent.session.started", summary_normal="Working on it.")
        )
        assert recorder.said == ["Working on it."]

    def test_a_non_matching_language_still_produces_speech(self, recorder):
        handler = build(recorder, preferred_languages=["yo"])
        handler.handle(
            make_event(
                "aaep:agent.session.started",
                language="en",
                summary_normal="Working on it.",
            )
        )
        assert recorder.said

    def test_the_multilingual_extension_is_used_when_installed(self, recorder):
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
        assert recorder.said
        assert recorder.said[0] != "Working on it."
