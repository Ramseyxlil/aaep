# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for what the VoiceOver bridge decides to say.

The handler is where this bridge's behaviour lives, and none of it needs a
screen reader: the announcer, the reply sender and the two dialogs are all
injected, so a test hands in a list and reads what the handler put in it.

The cases that matter most are the ones where getting it wrong takes
something away from a person rather than failing to add something:

  A confirmation that cannot be answered must not be presented as a question.
  Somebody who hears "a dialog will open" and sees nothing open has been told
  the agent is waiting on them when it is not.

  A rate the user set must survive every hint. §3.4.5.

  A reply that did not arrive must be said so. For somebody who cannot see
  the screen, an answer that silently went nowhere is indistinguishable from
  one that was never sent.
"""

from __future__ import annotations

import pytest

from aaep_voiceover_bridge.handler import (
    Configuration,
    SpeechPriority,
    VoiceOverEventHandler,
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
        self.announced: list[tuple[str, SpeechPriority, int | None]] = []
        self.replies: list[tuple[str, str, dict]] = []

    def announce(self, text, priority, rate_wpm=None):
        self.announced.append((text, priority, rate_wpm))

    def reply(self, reply_token, message_type, payload):
        self.replies.append((reply_token, message_type, payload))

    @property
    def texts(self) -> list[str]:
        return [text for text, _, _ in self.announced]

    @property
    def priorities(self) -> list[SpeechPriority]:
        return [priority for _, priority, _ in self.announced]


def build(recorder: Recorder, **kwargs) -> VoiceOverEventHandler:
    return VoiceOverEventHandler(
        announce=recorder.announce,
        reply=recorder.reply,
        **kwargs,
    )


class TestPriority:
    """Interruption costs whatever VoiceOver was saying, so it is rationed."""

    def test_a_normal_event_queues(self):
        recorder = Recorder()
        build(recorder).handle(make_event("aaep:agent.session.started"))
        assert recorder.priorities == [SpeechPriority.POLITE]

    def test_a_critical_event_interrupts(self):
        recorder = Recorder()
        build(recorder).handle(
            make_event("aaep:agent.session.started", urgency="critical")
        )
        assert recorder.priorities == [SpeechPriority.ASSERTIVE]

    def test_an_error_interrupts_whatever_its_urgency_says(self):
        # A producer that left urgency at the default on a failed session has
        # made a mistake the user should not pay for.
        recorder = Recorder()
        build(recorder).handle(
            make_event("aaep:agent.session.errored", summary_normal="It failed.")
        )
        assert recorder.priorities == [SpeechPriority.ASSERTIVE]

    def test_a_recoverable_error_says_so(self):
        recorder = Recorder()
        build(recorder).handle(
            make_event(
                "aaep:agent.session.errored",
                summary_normal="It failed.", recoverable=True,
            )
        )
        assert "Recoverable" in recorder.texts[0]


class TestWhatIsAnnouncedAtAll:
    """Configuration decides what a person hears, not the producer."""

    def test_progress_is_silent_by_default(self):
        recorder = Recorder()
        build(recorder).handle(make_event("aaep:agent.progress.updated"))
        assert recorder.announced == []

    def test_progress_is_logged_only_when_turned_on(self):
        recorder = Recorder()
        config = Configuration(announce_progress=True)
        build(recorder, config=config).handle(
            make_event("aaep:agent.progress.updated")
        )
        assert recorder.priorities == [SpeechPriority.LOG_ONLY]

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
        # A subscriber ignores fields it does not recognise, not events. The
        # summary was written for a person to hear.
        recorder = Recorder()
        build(recorder).handle(
            make_event("aaep:agent.something.new", summary_normal="Something new.")
        )
        assert recorder.texts == ["Something new."]

    def test_a_handler_that_raises_does_not_stop_the_stream(self):
        def explode(text, priority, rate_wpm=None):
            raise RuntimeError("the speech engine fell over")

        handler = VoiceOverEventHandler(announce=explode, reply=lambda *a: None)
        # No exception reaches the caller: the next event still has to be
        # read, and one broken announcement must not end the session.
        handler.handle(make_event("aaep:agent.session.started"))


class TestPace:
    """§3.4.5 and §3.4.6, as they reach the announcer."""

    def test_a_hint_reaches_the_announcer(self):
        recorder = Recorder()
        build(recorder).handle(
            make_event("aaep:agent.session.started", pace_wpm=130)
        )
        assert recorder.announced[0][2] == 130

    def test_a_rate_the_user_set_outranks_the_hint(self):
        recorder = Recorder()
        config = Configuration(user_speech_rate_wpm=400)
        build(recorder, config=config).handle(
            make_event("aaep:agent.session.started", pace_wpm=130)
        )
        assert recorder.announced[0][2] == 400

    def test_a_path_that_cannot_set_a_rate_asks_for_none(self):
        # The VoiceOver path carries no rate. Passing one through would
        # record a rate nothing applied.
        recorder = Recorder()
        build(recorder, path_honours_rate=False).handle(
            make_event("aaep:agent.session.started", pace_wpm=130)
        )
        assert recorder.announced[0][2] is None

    def test_a_hint_can_be_refused_outright(self):
        recorder = Recorder()
        config = Configuration(honour_pace_wpm=False)
        build(recorder, config=config).handle(
            make_event("aaep:agent.session.started", pace_wpm=130)
        )
        assert recorder.announced[0][2] is None

    def test_a_reduced_event_is_not_left_unspoken(self):
        # §3.4.6: a reduced event is given room rather than buried, and
        # LOG_ONLY is where an announcement goes to not be heard.
        recorder = Recorder()
        config = Configuration(announce_progress=True)
        build(recorder, config=config).handle(
            make_event(
                "aaep:agent.progress.updated", cognitive_load="reduced",
            )
        )
        assert recorder.priorities == [SpeechPriority.POLITE]


class TestConfirmation:
    """The flow where a person's answer decides what the agent does."""

    def test_the_question_is_announced_before_the_dialog_opens(self):
        recorder = Recorder()
        asked: list[tuple] = []

        def confirm(action, consequence, timeout):
            asked.append((action, consequence, timeout))
            return "accept"

        build(recorder, confirm_dialog=confirm).handle(make_event(
            "aaep:agent.awaiting.confirmation",
            action="Delete 400 files",
            consequence="They cannot be recovered.",
            timeout_seconds=60,
            reply_token="rpl_0123456789abcdef0123456789abcdef",
        ))

        assert "Delete 400 files" in recorder.texts[0]
        assert "cannot be recovered" in recorder.texts[0]
        assert asked == [("Delete 400 files", "They cannot be recovered.", 60)]

    def test_an_accepted_action_sends_accept_and_says_so(self):
        recorder = Recorder()
        build(recorder, confirm_dialog=lambda *a: "accept").handle(make_event(
            "aaep:agent.awaiting.confirmation",
            action="Send the email", consequence="It cannot be unsent.",
            timeout_seconds=60,
            reply_token="rpl_0123456789abcdef0123456789abcdef",
        ))
        token, message_type, payload = recorder.replies[0]
        assert message_type == "confirmation.reply"
        assert payload == {"decision": "accept"}
        assert recorder.texts[-1] == "Accepted."

    def test_with_no_way_to_ask_the_answer_is_reject(self):
        # An action the producer called irreversible does not happen because
        # nobody could be asked.
        recorder = Recorder()
        build(recorder).handle(make_event(
            "aaep:agent.awaiting.confirmation",
            action="Delete the repository", consequence="Gone for good.",
            timeout_seconds=60,
            reply_token="rpl_0123456789abcdef0123456789abcdef",
        ))
        assert recorder.replies[0][2] == {"decision": "reject"}

    def test_a_confirmation_with_no_reply_token_is_not_presented(self):
        # Announcing it would tell somebody the agent is waiting on them when
        # no answer can reach it.
        recorder = Recorder()
        asked: list[tuple] = []

        def confirm(action, consequence, timeout):
            asked.append((action,))
            return "accept"

        build(recorder, confirm_dialog=confirm).handle(make_event(
            "aaep:agent.awaiting.confirmation",
            action="Delete things", consequence="Gone.", timeout_seconds=60,
        ))
        assert recorder.announced == []
        assert asked == []
        assert recorder.replies == []


class TestClarification:
    """The flow where the answer is text rather than a decision."""

    def test_the_choices_are_read_out(self):
        recorder = Recorder()
        build(recorder, clarify_dialog=lambda *a: None).handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which branch?",
            choices=[
                {"value": "main", "label": "main"},
                {"value": "dev", "label": "development"},
            ],
            accepted_response_kinds=["multiple_choice"],
            timeout_seconds=60,
            reply_token="rpl_0123456789abcdef0123456789abcdef",
        ))
        assert "Which branch?" in recorder.texts[0]
        assert "development" in recorder.texts[0]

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
        assert recorder.replies[0][1] == "clarification.reply"
        assert recorder.replies[0][2] == {"response": "dev"}
        # Confirmed back by label, which is the word the person heard.
        assert recorder.texts[-1] == "Answer sent: development."

    def test_declining_to_answer_sends_nothing(self):
        # The producer advertised a default_response. Inventing an answer
        # would mean it acting on something nobody said.
        recorder = Recorder()
        build(recorder, clarify_dialog=lambda *a: None).handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which branch?", timeout_seconds=60,
            default_response="main",
            reply_token="rpl_0123456789abcdef0123456789abcdef",
        ))
        assert recorder.replies == []
        assert "default" in recorder.texts[-1]

    def test_with_no_way_to_ask_the_default_is_explained(self):
        recorder = Recorder()
        build(recorder).handle(make_event(
            "aaep:agent.awaiting.clarification",
            question="Which branch?", timeout_seconds=90,
            default_response="main",
            reply_token="rpl_0123456789abcdef0123456789abcdef",
        ))
        assert recorder.replies == []
        assert "main" in recorder.texts[-1]
        assert "90" in recorder.texts[-1]

    def test_a_question_with_no_reply_token_is_still_read_out(self):
        # Unlike a confirmation, hearing the question is useful on its own:
        # the user learns what the agent is stuck on. What must not happen is
        # being asked for an answer that cannot be sent.
        recorder = Recorder()
        asked: list[tuple] = []

        def clarify(*args):
            asked.append(args)
            return "main"

        build(recorder, clarify_dialog=clarify).handle(make_event(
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
        # A subscriber meets producers of both versions.
        assert _parse_choices(
            {"options": [{"value": "a", "label": "Apple"}]}
        ) == [("a", "Apple")]

    def test_choices_wins_when_a_producer_sends_both(self):
        parsed = _parse_choices({
            "choices": [{"value": "new", "label": "New"}],
            "options": [{"value": "old", "label": "Old"}],
        })
        assert parsed == [("new", "New")]

    def test_a_bare_string_is_its_own_value_and_label(self):
        assert _parse_choices({"choices": ["yes"]}) == [("yes", "yes")]

    def test_a_choice_with_no_value_is_dropped(self):
        # Sending a reply the producer cannot match is worse than offering
        # one fewer option.
        assert _parse_choices({"choices": [{"label": "No value"}]}) == []

    def test_a_missing_label_falls_back_to_the_value(self):
        assert _parse_choices({"choices": [{"value": "a"}]}) == [("a", "a")]

    def test_anything_that_is_not_a_list_is_no_choices(self):
        assert _parse_choices({"choices": "main"}) == []
        assert _parse_choices({}) == []

    def test_an_absent_kind_list_means_freetext(self):
        assert _parse_response_kinds({}) == ["freetext"]
        assert _parse_response_kinds({"accepted_response_kinds": []}) == ["freetext"]
        assert _parse_response_kinds(
            {"accepted_response_kinds": "yes_no"}
        ) == ["freetext"]

    def test_a_label_is_found_for_an_answer(self):
        assert _label_for([("a", "Apple")], "a") == "Apple"
        assert _label_for([("a", "Apple")], "b") == "b"


class TestClarificationAnnouncement:
    """What a person hears before the dialog opens."""

    def test_a_long_choice_list_is_cut_off_with_a_count(self):
        choices = [(str(i), f"Option {i}") for i in range(12)]
        spoken = _clarification_announcement("Pick one", choices, ["multiple_choice"])
        assert "Option 0" in spoken
        assert "7 more" in spoken
        assert "Option 11" not in spoken

    def test_a_yes_or_no_question_says_so(self):
        assert "yes or no" in _clarification_announcement("Continue?", [], ["yes_no"])

    def test_a_numeric_question_says_so(self):
        assert "a number" in _clarification_announcement("How many?", [], ["numeric"])

    def test_a_free_question_says_so(self):
        assert "own words" in _clarification_announcement("Why?", [], ["freetext"])
