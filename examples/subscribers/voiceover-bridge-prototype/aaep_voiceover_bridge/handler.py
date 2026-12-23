# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
handler.py: AAEP event routing for the VoiceOver bridge.

Decides what to say and how, and leaves saying it to the announcer. Every
decision in here can be tested without VoiceOver running, which is the point:
a change to what the bridge announces should not need a Mac with a screen
reader turned on to verify.

Two things are shaped by VoiceOver rather than by AAEP.

**Interruption is coarse.** VoiceOver's scripting interface can stop speaking
and it can queue text. It cannot insert text ahead of a queue, so an
assertive announcement is "stop, then say", and anything already being said
is lost rather than resumed. That makes interruption expensive, so only
`critical` urgency and the events that have stopped the agent use it.

**The rate is the user's.** The VoiceOver path carries no rate, so a
`pace_wpm` hint cannot be acted on there. Chapter 3 §3.4.5 asks for the
user's own rate to win anyway, so this is the behaviour the specification
wants and not a gap. The bridge says so once, at startup, rather than per
event, because a person does not need to hear about it eleven times.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Protocol

from aaep_voiceover_bridge.pacing import (
    PACE_WPM_MAX,
    PACE_WPM_MIN,
    speech_adjustments,
)

logger = logging.getLogger("aaep_voiceover_bridge.handler")

#: Event types that say where the agent has got to rather than what has
#: happened. They are written down rather than spoken unless the user asked
#: for them, and §3.4.6 can lift one back out of that.
PROGRESS_LIKE = frozenset({
    "aaep:agent.progress.updated",
    "aaep:agent.state.changed",
})


class SpeechPriority(Enum):
    """What the announcer should do with a string."""

    POLITE = "polite"        # Queue behind whatever VoiceOver is saying
    ASSERTIVE = "assertive"  # Stop VoiceOver, then say this
    LOG_ONLY = "log_only"    # Write it down, say nothing


@dataclass
class Configuration:
    """User preferences for the VoiceOver bridge."""

    preferred_languages: list[str] = field(default_factory=lambda: ["en"])
    announce_normal_events: bool = True
    announce_progress: bool = False
    log_file_path: str | None = None
    endpoints: list[str] = field(default_factory=lambda: ["http://localhost:8080"])

    #: Whether to act on a producer's `pace_wpm` hint at all. On the VoiceOver
    #: path this changes nothing, because that path carries no rate.
    honour_pace_wpm: bool = True

    #: The rate the user has set, if they have set one. When this is not None
    #: no producer hint changes it: §3.4.5 says the user's own setting
    #: outranks the recommendation.
    user_speech_rate_wpm: int | None = None

    #: The range the fallback speech path can reach. `say` accepts a wide
    #: range, so these are the schema's bounds rather than an engine limit.
    engine_rate_min_wpm: int = PACE_WPM_MIN
    engine_rate_max_wpm: int = PACE_WPM_MAX


class AnnouncerCallback(Protocol):
    """Interface for speaking one string."""

    def __call__(
        self,
        text: str,
        priority: SpeechPriority,
        rate_wpm: int | None = None,
    ) -> None:
        """Speak `text` at `priority`, at `rate_wpm` if the path can."""


class ReplyCallback(Protocol):
    """Interface for sending a reply message back to the producer."""

    def __call__(
        self,
        reply_token: str,
        message_type: str,
        payload: dict[str, Any],
    ) -> None:
        """Send one reply message back to the producer."""


class ConfirmCallback(Protocol):
    """Interface for asking the user to approve an action."""

    def __call__(
        self,
        action: str,
        consequence: str,
        timeout_seconds: int,
    ) -> str:
        """Ask the user to confirm. Returns "accept" or "reject"."""


class ClarifyCallback(Protocol):
    """
    Interface for asking the user the producer's question.

    Returns the answer, or None if the user gave none. Returning None is not
    a failure: the producer advertised a timeout and a default_response, and a
    user who declines to answer is exercising that.

    `choices` is the structured list from the event, as `(value, label)`
    pairs. The label is what a person hears; the value is what goes back to
    the producer. An empty list means the question is free-form.

    `kinds` is the event's accepted_response_kinds, so the dialog can offer
    the right input.
    """

    def __call__(
        self,
        question: str,
        choices: list[tuple[str, str]],
        kinds: list[str],
        timeout_seconds: int,
    ) -> str | None:
        """Ask the question. Returns the answer, or None if there was none."""


def _parse_choices(event: dict[str, Any]) -> list[tuple[str, str]]:
    """
    The event's choices as `(value, label)` pairs.

    1.0.0 named this field `options` and 1.1.0 names it `choices`; both are
    read, because a subscriber meets producers of both versions. A choice
    without a value is dropped rather than guessed at: sending a reply the
    producer cannot match is worse than offering one fewer option.
    """
    raw = event.get("choices")
    if not isinstance(raw, list):
        raw = event.get("options")
    if not isinstance(raw, list):
        return []

    pairs: list[tuple[str, str]] = []
    for entry in raw:
        if isinstance(entry, str):
            pairs.append((entry, entry))
            continue
        if not isinstance(entry, dict):
            continue
        value = entry.get("value")
        if not isinstance(value, str) or not value:
            continue
        label = entry.get("label")
        pairs.append((value, label if isinstance(label, str) and label else value))
    return pairs


def _parse_response_kinds(event: dict[str, Any]) -> list[str]:
    """
    The response kinds the producer will accept.

    An absent or malformed list means freetext, which is what a subscriber
    with no information can always offer.
    """
    raw = event.get("accepted_response_kinds")
    if not isinstance(raw, list):
        return ["freetext"]
    kinds = [k for k in raw if isinstance(k, str) and k]
    return kinds or ["freetext"]


def _clarification_announcement(
    question: str,
    choices: list[tuple[str, str]],
    kinds: list[str],
) -> str:
    """
    What to say when the agent has stopped to ask something.

    The choices are read out because a person who cannot see the dialog has
    no other way to know what the options are, and because hearing them
    before the dialog opens means knowing the answer before being asked for
    it. Long lists are cut off with a count, since a dialog nobody can
    remember the start of is not accessible either.
    """
    parts = [question]
    if choices:
        spoken = [label for _, label in choices[:5]]
        listed = ", ".join(spoken)
        if len(choices) > 5:
            listed += f", and {len(choices) - 5} more"
        parts.append(f"Choices: {listed}.")
    elif "yes_no" in kinds:
        parts.append("Answer yes or no.")
    elif "numeric" in kinds:
        parts.append("Answer with a number.")
    else:
        parts.append("Answer in your own words.")
    return " ".join(parts)


def _label_for(choices: list[tuple[str, str]], answer: str) -> str:
    """The label matching an answer, or the answer itself."""
    for value, label in choices:
        if value == answer:
            return label
    return answer


class VoiceOverEventHandler:
    """
    Turns AAEP events into announcements, confirmations and replies.

    The announcer, the reply sender and the two dialogs are injected, so the
    tests drive the whole handler with no screen reader, no network and no
    dialog.
    """

    def __init__(
        self,
        *,
        announce: AnnouncerCallback,
        reply: ReplyCallback,
        confirm_dialog: ConfirmCallback | None = None,
        clarify_dialog: ClarifyCallback | None = None,
        config: Configuration | None = None,
        path_honours_rate: bool = True,
    ) -> None:
        self.config = config or Configuration()
        self._announce_callback = announce
        self._reply = reply
        self._confirm_dialog = confirm_dialog
        self._clarify_dialog = clarify_dialog
        #: Whether the speech path can act on a rate at all. False on the
        #: VoiceOver path, where the user's own rate governs everything.
        self.path_honours_rate = path_honours_rate
        #: Rate for the event currently being handled, set by handle().
        self._rate_wpm: int | None = None

    def _announce(self, text: str, priority: SpeechPriority) -> None:
        """Announce one string at the rate the current event asked for."""
        self._announce_callback(text, priority, self._rate_wpm)

    def handle(self, event: dict[str, Any]) -> None:
        """Process one AAEP event."""
        event_type = event.get("type", "")
        urgency = event.get("urgency", "normal")
        priority = self._priority_for(event_type, urgency)
        text = self._select_text(event)

        # pace_wpm and cognitive_load, added to the envelope in 1.1.0. The
        # rules they come with live in pacing.py rather than here.
        adjustments = speech_adjustments(
            event,
            honour_pace=self.config.honour_pace_wpm and self.path_honours_rate,
            user_rate_wpm=self.config.user_speech_rate_wpm,
            engine_min=self.config.engine_rate_min_wpm,
            engine_max=self.config.engine_rate_max_wpm,
        )
        self._rate_wpm = adjustments.rate_wpm
        if (
            self._rate_wpm is None
            and self.config.user_speech_rate_wpm is not None
            and self.path_honours_rate
        ):
            # pacing.py answers None when the user has set a rate, meaning
            # "change nothing". That is right for a screen reader holding a
            # rate setting, and wrong for `say`, which takes a rate per
            # invocation and falls back to the system default without one.
            # Passing the user's own rate is what keeps §3.4.5 true here.
            self._rate_wpm = self.config.user_speech_rate_wpm
        if adjustments.give_room and priority is SpeechPriority.LOG_ONLY:
            # §3.4.6: a `reduced` event should be given room rather than
            # buried, and LOG_ONLY is where an announcement goes to not be
            # heard.
            priority = SpeechPriority.POLITE

        try:
            handler = self._dispatch.get(event_type)
            if handler is None:
                # An event type this bridge does not know. Said rather than
                # dropped: a subscriber ignores fields it does not recognise,
                # not events, and the summary is written for a person.
                if text:
                    self._announce(text, priority)
                return
            handler(self, event, text, priority)
        except Exception:
            logger.exception("Error handling event: %s", event_type)

    # === Per-event handlers ===

    def _on_session_started(self, event, text, priority) -> None:
        if self.config.announce_normal_events and text:
            self._announce(text, priority)

    def _on_session_completed(self, event, text, priority) -> None:
        if self.config.announce_normal_events and text:
            self._announce(text, priority)

    def _on_session_errored(self, event, text, priority) -> None:
        message = text or "Agent error."
        if event.get("recoverable", False):
            message += " (Recoverable.)"
        self._announce(message, SpeechPriority.ASSERTIVE)

    def _on_session_cancelled(self, event, text, priority) -> None:
        self._announce(text or "Session cancelled.", priority)

    def _on_state_changed(self, event, text, priority) -> None:
        if self.config.announce_progress and text:
            self._announce(text, priority)

    def _on_progress_updated(self, event, text, priority) -> None:
        if self.config.announce_progress and text:
            self._announce(text, priority)

    def _on_tool_invoked(self, event, text, priority) -> None:
        if self.config.announce_normal_events and text:
            self._announce(text, priority)

    def _on_tool_completed(self, event, text, priority) -> None:
        status = event.get("status", "unknown")
        if (status != "success" or self.config.announce_progress) and text:
            self._announce(text, priority)

    def _on_output_streaming(self, event, text, priority) -> None:
        chunk = event.get("chunk", "")
        if chunk:
            self._announce(chunk, SpeechPriority.POLITE)

    def _on_awaiting_confirmation(self, event, text, priority) -> None:
        action = event.get("action", "")
        consequence = event.get("consequence", "")
        timeout = event.get("timeout_seconds", 300)
        reply_token = event.get("reply_token", "")

        if not reply_token:
            logger.warning(
                "awaiting.confirmation without reply_token; cannot respond"
            )
            return

        self._announce(
            f"Confirmation required: {action}. {consequence} "
            "A dialog will open; choose Accept or Reject.",
            SpeechPriority.ASSERTIVE,
        )

        if self._confirm_dialog is not None:
            decision = self._confirm_dialog(action, consequence, timeout)
        else:
            # Nothing to ask with. Rejecting is the safe answer for an action
            # the producer called irreversible, and the producer is told
            # rather than left waiting out the timeout.
            decision = "reject"
            logger.warning(
                "No confirmation dialog available; rejecting. Configure "
                "confirm_dialog to ask the user instead."
            )

        self._reply(reply_token, "confirmation.reply", {"decision": decision})
        self._announce(
            "Accepted." if decision == "accept" else "Rejected.",
            SpeechPriority.ASSERTIVE,
        )

    def _on_awaiting_clarification(self, event, text, priority) -> None:
        """
        Ask the producer's question and send the answer back.

        The shape mirrors the confirmation path, because the two are the same
        problem: the agent has stopped and is waiting for a person. The
        differences are that the answer is text rather than a decision, and
        that declining to answer is a legitimate outcome, because the producer
        advertised a default_response.
        """
        question = event.get("question", text or "Clarification needed.")
        reply_token = event.get("reply_token", "")
        timeout = event.get("timeout_seconds", 300)

        if not reply_token:
            # Announced anyway. A user hearing a question with no way to
            # answer is still better informed than one hearing silence, and
            # the producer is the one at fault.
            logger.warning(
                "awaiting.clarification without reply_token; announcing the "
                "question but no answer can be sent"
            )
            self._announce(
                f"{question} The producer sent no reply token, so an answer "
                "cannot be sent back.",
                SpeechPriority.ASSERTIVE,
            )
            return

        choices = _parse_choices(event)
        kinds = _parse_response_kinds(event)

        self._announce(
            _clarification_announcement(question, choices, kinds),
            SpeechPriority.ASSERTIVE,
        )

        if self._clarify_dialog is None:
            default = event.get("default_response")
            logger.warning(
                "No clarification dialog available; sending no answer. The "
                "producer's default_response (%r) applies after %ss.",
                default, timeout,
            )
            self._announce(
                "No way to answer is configured. The agent will use its own "
                + (f"default, {default}, " if default else "default ")
                + f"after {timeout} seconds.",
                SpeechPriority.POLITE,
            )
            return

        answer = self._clarify_dialog(question, choices, kinds, timeout)

        if answer is None:
            logger.info("User gave no clarification answer; sending none")
            self._announce(
                "No answer sent. The agent will use its own default.",
                SpeechPriority.POLITE,
            )
            return

        self._reply(reply_token, "clarification.reply", {"response": answer})

        # Confirmed back. A reply that silently went nowhere is
        # indistinguishable from one that was never sent, and for somebody who
        # cannot see the screen that is the whole difference.
        self._announce(
            f"Answer sent: {_label_for(choices, answer)}.",
            SpeechPriority.POLITE,
        )

    def _on_handoff_requested(self, event, text, priority) -> None:
        message = text or "Agent requesting handoff."
        target = event.get("handoff_target", "")
        reason = event.get("reason", "")
        if target:
            message += f" Target: {target}."
        if reason:
            message += f" Reason: {reason}."
        self._announce(message, SpeechPriority.ASSERTIVE)

    # === Helpers ===

    def _priority_for(self, event_type: str, urgency: str) -> SpeechPriority:
        """
        Interruption is for events that have stopped the agent.

        On this platform an assertive announcement discards whatever
        VoiceOver was saying, because stopping is the only way to get ahead of
        the queue. That cost is worth paying for a critical event and for the
        two events where the agent is waiting on a person, and not for
        anything else.
        """
        if urgency == "critical":
            return SpeechPriority.ASSERTIVE
        if event_type in PROGRESS_LIKE:
            return SpeechPriority.LOG_ONLY
        return SpeechPriority.POLITE

    def _select_text(self, event: dict[str, Any]) -> str:
        event_lang = event.get("language", "en")
        if event_lang in self.config.preferred_languages:
            return event.get("summary_normal", "") or ""
        try:
            from aaep_ext_african_languages import select_summary
            return select_summary(
                event, preferred_languages=self.config.preferred_languages,
            )
        except ImportError:
            return event.get("summary_normal", "") or ""

    # === Dispatch table ===

    _dispatch: dict[str, Callable] = {
        "aaep:agent.session.started": lambda self, e, t, p: self._on_session_started(e, t, p),
        "aaep:agent.session.completed": lambda self, e, t, p: self._on_session_completed(e, t, p),
        "aaep:agent.session.errored": lambda self, e, t, p: self._on_session_errored(e, t, p),
        "aaep:agent.session.cancelled": lambda self, e, t, p: self._on_session_cancelled(e, t, p),
        "aaep:agent.state.changed": lambda self, e, t, p: self._on_state_changed(e, t, p),
        "aaep:agent.progress.updated": lambda self, e, t, p: self._on_progress_updated(e, t, p),
        "aaep:agent.tool.invoked": lambda self, e, t, p: self._on_tool_invoked(e, t, p),
        "aaep:agent.tool.completed": lambda self, e, t, p: self._on_tool_completed(e, t, p),
        "aaep:agent.output.streaming": lambda self, e, t, p: self._on_output_streaming(e, t, p),
        "aaep:agent.awaiting.confirmation": lambda self, e, t, p: self._on_awaiting_confirmation(e, t, p),
        "aaep:agent.awaiting.clarification": lambda self, e, t, p: self._on_awaiting_clarification(e, t, p),
        "aaep:agent.handoff.requested": lambda self, e, t, p: self._on_handoff_requested(e, t, p),
    }
