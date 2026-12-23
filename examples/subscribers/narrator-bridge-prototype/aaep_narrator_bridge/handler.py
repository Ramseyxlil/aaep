# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
handler.py: AAEP event routing for the Narrator bridge.

Translates AAEP events into Narrator announcement requests. Unlike NVDA's
direct speech API, Narrator integration goes through the announcer's UIA
window, so the handler's output is "announcement strings" with priority
hints rather than direct speech.speak() calls.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Protocol

from aaep_narrator_bridge.pacing import (
    PACE_WPM_MAX,
    PACE_WPM_MIN,
    speech_adjustments,
)

logger = logging.getLogger("aaep_narrator_bridge.handler")

#: Event types that say where the agent has got to rather than what has
#: happened. They are kept quiet unless the user asked for them, and §3.4.6
#: can lift one back out of that.
#:
#: These used to be decided inside each per-event handler, which meant the
#: §3.4.6 adjustment below was computed and then thrown away: the handler
#: passed its own hardcoded priority instead. A `reduced` progress event was
#: no more audible than any other, which is the opposite of what the field is
#: for.
PROGRESS_LIKE = frozenset({
    "aaep:agent.progress.updated",
    "aaep:agent.state.changed",
})


class AnnouncementPriority(Enum):
    """Priority hint for the UIA announcer."""

    POLITE = "polite"        # Queue; Narrator reads when current speech finishes
    ASSERTIVE = "assertive"  # Interrupt; Narrator reads now
    LOG_ONLY = "log_only"    # Don't announce; only log (e.g., low-value progress)


@dataclass
class Configuration:
    """User preferences for the Narrator bridge."""

    preferred_languages: list[str] = field(default_factory=lambda: ["en"])
    announce_normal_events: bool = True
    announce_progress: bool = False
    play_critical_chime: bool = True
    log_file_path: str | None = None
    auto_reject_after_seconds: int = 0  # 0 = wait indefinitely
    auto_connect_on_start: bool = True
    endpoints: list[str] = field(default_factory=lambda: ["http://localhost:8080"])

    #: Whether to act on a producer's `pace_wpm` hint at all.
    honour_pace_wpm: bool = True

    #: The rate the user has set, if they have set one. When this is not None,
    #: no producer hint changes it: §3.4.5 says the user's own setting
    #: outranks the recommendation.
    user_speech_rate_wpm: int | None = None

    #: The range Narrator's speech engine can reach. A hint outside it is
    #: clamped rather than refused.
    engine_rate_min_wpm: int = PACE_WPM_MIN
    engine_rate_max_wpm: int = PACE_WPM_MAX


class AnnouncerCallback(Protocol):
    """
    Interface the announcer provides to the handler.

    `rate_wpm` was added in 1.1.0 alongside the `pace_wpm` envelope field. It
    is None when nothing should change, which is the common case: no hint from
    the producer, or a user who has set their own rate, which §3.4.5 says
    outranks any hint.
    """

    def __call__(
        self,
        text: str,
        priority: AnnouncementPriority,
        rate_wpm: int | None = None,
    ) -> None:
        """Speak `text` at `priority`, at `rate_wpm` if the host can."""


class ReplyCallback(Protocol):
    """Interface for sending replies back to the AAEP producer."""

    def __call__(
        self,
        reply_token: str,
        message_type: str,
        payload: dict[str, Any],
    ) -> None:
        """Send one reply message back to the producer."""


class ConfirmCallback(Protocol):
    """Interface for showing a confirmation dialog and getting user response."""

    def __call__(
        self,
        action: str,
        consequence: str,
        timeout_seconds: int,
    ) -> str:
        """Ask the user to confirm. Returns "accept" or "reject"."""


class ClarifyCallback(Protocol):
    """
    Interface for asking the user a clarification question and getting an answer.

    Returns the answer, or None if the user gave none. Returning None is not a
    failure: the producer advertised a timeout and a default_response, and a
    user who declines to answer is exercising that, not breaking anything.

    `choices` is the structured list from the event, as `(value, label)` pairs.
    The label is what a person reads or hears; the value is what goes back to
    the producer. An empty list means the question is free-form.

    `kinds` is the event's accepted_response_kinds, so a host can offer the
    right input: a text field for freetext, two buttons for yes_no, a list for
    multiple_choice, a number box for numeric.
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
    The event's choices as (value, label) pairs.

    The label is what a person reads or hears; the value is what goes back to
    the producer. A choice missing either is dropped rather than guessed at: a
    button with no label is a button nobody can identify, and a choice with no
    value has nothing to send.
    """
    raw = event.get("choices")
    if not isinstance(raw, list):
        return []
    pairs: list[tuple[str, str]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        value = item.get("value")
        label = item.get("label")
        if isinstance(value, str) and value and isinstance(label, str) and label:
            pairs.append((value, label))
    return pairs


def _parse_response_kinds(event: dict[str, Any]) -> list[str]:
    """
    The kinds of answer the producer says it can process.

    An unknown kind is dropped: a host cannot offer an input method it does
    not have, and guessing would mean offering the wrong one.
    """
    raw = event.get("accepted_response_kinds")
    if not isinstance(raw, list):
        return []
    known = ("freetext", "yes_no", "multiple_choice", "numeric")
    return [k for k in raw if isinstance(k, str) and k in known]


def _clarification_announcement(
    question: str,
    choices: list[tuple[str, str]],
    kinds: list[str],
) -> str:
    """
    What Narrator says when a clarification arrives.

    The question first, then what kind of answer is wanted, then the choices
    numbered so somebody listening can refer to one. A screen reader user
    hearing "Which account?" and nothing else has to go looking for the
    dialog to find out what the options are.
    """
    parts = [question]

    if choices:
        numbered = ", ".join(
            f"{index}: {label}" for index, (_, label) in enumerate(choices, 1)
        )
        parts.append(f"Choices: {numbered}.")
    elif "yes_no" in kinds:
        parts.append("Answer yes or no.")
    elif "numeric" in kinds:
        parts.append("Answer with a number.")
    else:
        parts.append("Type an answer.")

    return " ".join(parts)


def _label_for(choices: list[tuple[str, str]], answer: str) -> str:
    """
    The label matching an answer, or the answer itself.

    Confirming back with the label rather than the value is what makes the
    confirmation useful: a producer's value may be "acct_7821" where the label
    was "Current account", and reading the value back tells the user nothing
    about what they just chose.
    """
    for value, label in choices:
        if value == answer:
            return label
    return answer


class NarratorEventHandler:
    """
    Translates AAEP events into announcement requests and confirmation
    dialogs.

    Compared to the NVDA handler, this is simpler because the announcer
    layer handles the actual screen reader integration via UIA. The handler
    decides what to say and which priority to use; the announcer figures
    out how to expose it to Narrator.
    """

    def __init__(
        self,
        *,
        announce: AnnouncerCallback,
        reply: ReplyCallback,
        confirm_dialog: ConfirmCallback | None = None,
        clarify_dialog: ClarifyCallback | None = None,
        config: Configuration | None = None,
    ):
        self.config = config or Configuration()
        self._announce_callback = announce
        self._reply = reply
        self._confirm_dialog = confirm_dialog
        self._clarify_dialog = clarify_dialog
        #: Rate for the event currently being handled, set by handle().
        self._rate_wpm: int | None = None

    def _announce(self, text: str, priority: AnnouncementPriority) -> None:
        """
        Announce one string at the rate the current event asked for.

        Named `_announce` because every call site already calls it that; it
        was a bare reference to the callback before the rate had to be
        threaded through, and a method keeps those call sites unchanged.
        """
        self._announce_callback(text, priority, self._rate_wpm)

    def handle(self, event: dict[str, Any]) -> None:
        """Process one AAEP event."""
        event_type = event.get("type", "")
        urgency = event.get("urgency", "normal")
        priority = self._priority_for(event_type, urgency)
        text = self._select_text(event)

        # Added in 1.1.0 with the pace_wpm and cognitive_load fields. The
        # rules those fields come with are in pacing.py rather than here.
        adjustments = speech_adjustments(
            event,
            honour_pace=self.config.honour_pace_wpm,
            user_rate_wpm=self.config.user_speech_rate_wpm,
            engine_min=self.config.engine_rate_min_wpm,
            engine_max=self.config.engine_rate_max_wpm,
        )
        self._rate_wpm = adjustments.rate_wpm
        if adjustments.give_room and priority is AnnouncementPriority.LOG_ONLY:
            # §3.4.6: a `reduced` event should be given room rather than
            # buried. LOG_ONLY is where an announcement goes to not be heard,
            # and the producer has said this one is demanding.
            priority = AnnouncementPriority.POLITE

        try:
            handler = self._dispatch.get(event_type)
            if handler is None:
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
        msg = text or "Agent error."
        recoverable = event.get("recoverable", False)
        if recoverable:
            msg += " (Recoverable.)"
        self._announce(msg, AnnouncementPriority.ASSERTIVE)

    def _on_session_cancelled(self, event, text, priority) -> None:
        self._announce(text or "Session cancelled.", priority)

    def _on_state_changed(self, event, text, priority) -> None:
        # Background information, so the priority it arrives with is log only
        # unless §3.4.6 raised it.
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
        if status != "success" or self.config.announce_progress:
            if text:
                self._announce(text, priority)

    def _on_output_streaming(self, event, text, priority) -> None:
        chunk = event.get("chunk", "")
        if chunk:
            self._announce(chunk, AnnouncementPriority.POLITE)

    def _on_awaiting_confirmation(self, event, text, priority) -> None:
        action = event.get("action", "")
        consequence = event.get("consequence", "")
        timeout = event.get("timeout_seconds", 300)
        reply_token = event.get("reply_token", "")

        if not reply_token:
            logger.warning("awaiting.confirmation without reply_token; cannot respond")
            return

        # Announce immediately so Narrator surfaces it
        full_text = (
            f"Confirmation required: {action}. {consequence} "
            f"A dialog will appear; choose Accept or Reject."
        )
        self._announce(full_text, AnnouncementPriority.ASSERTIVE)

        # Show the confirmation dialog (synchronous; blocks until user replies
        # or timeout)
        if self._confirm_dialog is not None:
            decision = self._confirm_dialog(action, consequence, timeout)
        else:
            # No dialog available: use auto-reject fallback
            decision = "reject"
            logger.warning(
                "No confirmation dialog available; defaulting to reject "
                "(set up confirm_dialog to enable interactive flow)",
            )

        self._reply(reply_token, "confirmation.reply", {"decision": decision})
        self._announce(
            "Accepted." if decision == "accept" else "Rejected.",
            AnnouncementPriority.ASSERTIVE,
        )

    def _on_awaiting_clarification(self, event, text, priority) -> None:
        """
        Ask the user the producer's question and send the answer back.

        The shape mirrors _on_awaiting_confirmation, because the two are the
        same problem: the agent has stopped and is waiting for a person. The
        differences are that the answer is text rather than a decision, and
        that declining to answer is a legitimate outcome rather than a
        rejection, because the producer advertised a default_response.
        """
        question = event.get("question", text or "Clarification needed.")
        reply_token = event.get("reply_token", "")
        timeout = event.get("timeout_seconds", 300)

        if not reply_token:
            # Nothing to answer with. Announced anyway, because a user hearing
            # a question with no way to answer is still better informed than a
            # user hearing silence, and the producer is the one at fault.
            logger.warning(
                "awaiting.clarification without reply_token; announcing the "
                "question but no answer can be sent"
            )
            self._announce(
                f"{question} The producer sent no reply token, so an answer "
                "cannot be sent back.",
                AnnouncementPriority.ASSERTIVE,
            )
            return

        choices = _parse_choices(event)
        kinds = _parse_response_kinds(event)

        # Announced before the dialog opens, so Narrator surfaces the question
        # whether or not the dialog gets focus.
        self._announce(
            _clarification_announcement(question, choices, kinds),
            AnnouncementPriority.ASSERTIVE,
        )

        if self._clarify_dialog is None:
            # No way to ask. The producer's default_response applies on
            # timeout, so the honest thing is to say nothing back and let that
            # happen, rather than inventing an answer.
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
                AnnouncementPriority.POLITE,
            )
            return

        answer = self._clarify_dialog(question, choices, kinds, timeout)

        if answer is None:
            logger.info("User gave no clarification answer; sending none")
            self._announce(
                "No answer sent. The agent will use its own default.",
                AnnouncementPriority.POLITE,
            )
            return

        self._reply(reply_token, "clarification.reply", {"response": answer})

        # Confirmed back to the user. A reply that silently went nowhere is
        # indistinguishable from one that was never sent, and for somebody who
        # cannot see the screen that is the whole difference.
        label = _label_for(choices, answer)
        self._announce(
            f"Answer sent: {label}.",
            AnnouncementPriority.POLITE,
        )

    def _on_handoff_requested(self, event, text, priority) -> None:
        target = event.get("handoff_target", "")
        reason = event.get("reason", "")
        msg = text or "Agent requesting handoff."
        if target:
            msg += f" Target: {target}."
        if reason:
            msg += f" Reason: {reason}."
        self._announce(msg, AnnouncementPriority.ASSERTIVE)

    # === Helpers ===

    def _priority_for(
        self,
        event_type: str,
        urgency: str,
    ) -> AnnouncementPriority:
        if urgency == "critical":
            return AnnouncementPriority.ASSERTIVE
        if event_type in PROGRESS_LIKE:
            return AnnouncementPriority.LOG_ONLY
        return AnnouncementPriority.POLITE

    def _select_text(self, event: dict[str, Any]) -> str:
        event_lang = event.get("language", "en")
        if event_lang in self.config.preferred_languages:
            return event.get("summary_normal", "") or ""
        # Try the multilingual extension
        try:
            from aaep_ext_african_languages import select_summary
            return select_summary(
                event,
                preferred_languages=self.config.preferred_languages,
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
