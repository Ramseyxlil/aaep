# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
handler.py: AAEP event routing for the Orca bridge.

Decides what to say and at which Speech Dispatcher priority, and leaves saying
it to the announcer. Every decision here is testable without Orca, without
Speech Dispatcher and without a sound card, which is the point.

The interesting part of this bridge is the priority mapping, because Speech
Dispatcher has five priorities with queue behaviour attached and AAEP has
three urgency levels with none. The mapping is deliberate rather than
proportional:

  A `critical` event, an error, and the two events where the agent has
  stopped to wait on a person become `important`, which is never discarded.
  Those are the events where silence is the harmful outcome.

  Progress and state changes become `progress`, which is the priority built
  for a series where intermediate messages may be skipped and the last is
  always spoken. An agent that emits forty progress events while somebody
  listens should leave them knowing where it got to, not reading all forty.

  Everything else becomes `message`, which sits above the document text Orca
  itself is reading and below anything urgent.

Nothing is mapped to `notification`, because notification is dropped whenever
anything else is speaking, and an AAEP event that can be dropped silently
should not have been announced in the first place.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from aaep_orca_bridge.announcer import Priority
from aaep_orca_bridge.pacing import (
    PACE_WPM_MAX,
    PACE_WPM_MIN,
    speech_adjustments,
)

logger = logging.getLogger("aaep_orca_bridge.handler")

#: Event types that are never dropped, whatever their urgency says. Each is
#: either a failure or the agent waiting on a person.
ALWAYS_IMPORTANT = frozenset({
    "aaep:agent.session.errored",
    "aaep:agent.awaiting.confirmation",
    "aaep:agent.awaiting.clarification",
})

#: Event types that describe where the agent has got to rather than what has
#: happened, which is what Speech Dispatcher's progress priority is for.
PROGRESS_LIKE = frozenset({
    "aaep:agent.progress.updated",
    "aaep:agent.state.changed",
})


@dataclass
class Configuration:
    """User preferences for the Orca bridge."""

    preferred_languages: list[str] = field(default_factory=lambda: ["en"])
    announce_normal_events: bool = True
    announce_progress: bool = False
    log_file_path: str | None = None
    endpoints: list[str] = field(default_factory=lambda: ["http://localhost:8080"])

    #: Whether to act on a producer's `pace_wpm` hint at all.
    honour_pace_wpm: bool = True

    #: The rate the user has set, if they have set one. When this is not None
    #: no producer hint changes it: §3.4.5 says the user's own setting
    #: outranks the recommendation.
    user_speech_rate_wpm: int | None = None

    #: The range this bridge will ask Speech Dispatcher for. The schema's
    #: bounds, since the real limit belongs to the output module and differs
    #: between espeak-ng, Festival and the rest.
    engine_rate_min_wpm: int = PACE_WPM_MIN
    engine_rate_max_wpm: int = PACE_WPM_MAX


class AnnouncerCallback(Protocol):
    """Interface for speaking one string at one priority."""

    def __call__(
        self,
        text: str,
        priority: Priority,
        rate_wpm: int | None = None,
        cancel_first: bool = False,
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

    Returns the answer, or None if the user gave none. None is not a failure:
    the producer advertised a timeout and a default_response, and a user who
    declines to answer is exercising that.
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

    The choices are read out because somebody who cannot see the prompt has
    no other way to know what the options are. Long lists are cut off with a
    count, since a list nobody can remember the start of is not accessible
    either.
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


class OrcaEventHandler:
    """
    Turns AAEP events into Speech Dispatcher announcements and replies.

    The announcer, the reply sender and the two prompts are injected, so the
    tests drive the whole handler with no speech server and no network.
    """

    def __init__(
        self,
        *,
        announce: AnnouncerCallback,
        reply: ReplyCallback,
        confirm_dialog: ConfirmCallback | None = None,
        clarify_dialog: ClarifyCallback | None = None,
        config: Configuration | None = None,
        can_cancel: bool = True,
    ) -> None:
        self.config = config or Configuration()
        self._announce_callback = announce
        self._reply = reply
        self._confirm_dialog = confirm_dialog
        self._clarify_dialog = clarify_dialog
        #: Whether the speech path can stop its own earlier speech. False on
        #: the spd-say path, where an urgent announcement waits its turn.
        self.can_cancel = can_cancel
        #: Rate for the event currently being handled, set by handle().
        self._rate_wpm: int | None = None

    def _announce(
        self, text: str, priority: Priority, *, cancel_first: bool = False,
    ) -> None:
        """Announce one string at the rate the current event asked for."""
        self._announce_callback(
            text, priority, self._rate_wpm, cancel_first and self.can_cancel,
        )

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
            honour_pace=self.config.honour_pace_wpm,
            user_rate_wpm=self.config.user_speech_rate_wpm,
            engine_min=self.config.engine_rate_min_wpm,
            engine_max=self.config.engine_rate_max_wpm,
        )
        self._rate_wpm = adjustments.rate_wpm
        if adjustments.give_room and priority is Priority.PROGRESS:
            # §3.4.6: a `reduced` event should be given room rather than
            # buried, and progress is the priority whose whole purpose is
            # letting intermediate messages be skipped.
            priority = Priority.MESSAGE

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
        self._announce(message, Priority.IMPORTANT)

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
            # The agent's own words, at the priority Orca reads document text
            # with, so the two do not fight.
            self._announce(chunk, Priority.TEXT)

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
            "Answer to accept or reject.",
            Priority.IMPORTANT,
            cancel_first=True,
        )

        if self._confirm_dialog is not None:
            decision = self._confirm_dialog(action, consequence, timeout)
        else:
            # Nothing to ask with. Rejecting is the safe answer for an action
            # the producer called irreversible, and the producer is told
            # rather than left waiting out the timeout.
            decision = "reject"
            logger.warning(
                "No way to ask for confirmation; rejecting. Configure "
                "confirm_dialog to ask the user instead."
            )

        self._reply(reply_token, "confirmation.reply", {"decision": decision})
        self._announce(
            "Accepted." if decision == "accept" else "Rejected.",
            Priority.IMPORTANT,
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
                Priority.IMPORTANT,
                cancel_first=True,
            )
            return

        choices = _parse_choices(event)
        kinds = _parse_response_kinds(event)

        self._announce(
            _clarification_announcement(question, choices, kinds),
            Priority.IMPORTANT,
            cancel_first=True,
        )

        if self._clarify_dialog is None:
            default = event.get("default_response")
            logger.warning(
                "No way to ask for clarification; sending no answer. The "
                "producer's default_response (%r) applies after %ss.",
                default, timeout,
            )
            self._announce(
                "No way to answer is configured. The agent will use its own "
                + (f"default, {default}, " if default else "default ")
                + f"after {timeout} seconds.",
                Priority.MESSAGE,
            )
            return

        answer = self._clarify_dialog(question, choices, kinds, timeout)

        if answer is None:
            logger.info("User gave no clarification answer; sending none")
            self._announce(
                "No answer sent. The agent will use its own default.",
                Priority.MESSAGE,
            )
            return

        self._reply(reply_token, "clarification.reply", {"response": answer})

        # Confirmed back. A reply that silently went nowhere is
        # indistinguishable from one that was never sent, and for somebody who
        # cannot see the screen that is the whole difference.
        self._announce(
            f"Answer sent: {_label_for(choices, answer)}.",
            Priority.MESSAGE,
        )

    def _on_handoff_requested(self, event, text, priority) -> None:
        message = text or "Agent requesting handoff."
        target = event.get("handoff_target", "")
        reason = event.get("reason", "")
        if target:
            message += f" Target: {target}."
        if reason:
            message += f" Reason: {reason}."
        self._announce(message, Priority.IMPORTANT)

    # === Helpers ===

    def _priority_for(self, event_type: str, urgency: str) -> Priority:
        """
        Which Speech Dispatcher priority an event gets.

        Urgency decides first, then the event type, because a producer that
        marks something critical knows something this mapping does not. The
        type is what catches the cases a producer left at the default urgency
        and should not have.
        """
        if urgency == "critical" or event_type in ALWAYS_IMPORTANT:
            return Priority.IMPORTANT
        if event_type in PROGRESS_LIKE:
            return Priority.PROGRESS
        return Priority.MESSAGE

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
