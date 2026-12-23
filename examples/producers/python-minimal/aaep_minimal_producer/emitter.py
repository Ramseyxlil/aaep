# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
AAEP emitter helpers.

This module contains the core helpers used by AAEP producers:

- AAEPEmitter: one method per AAEP event type; emits via a callable
- StreamCoalescer: buffers streaming chunks and emits at boundaries
- make_id: generates AAEP-format identifiers
- classify_error_category: maps Python exceptions to AAEP error categories

These are deliberately small and explicit. The whole module is under 400 lines
and has no framework dependencies. Read it top to bottom and you'll understand
exactly how AAEP events are produced.
"""

from __future__ import annotations

import asyncio
import logging
import re
import secrets
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from aaep_minimal_producer.http_safety import spawn_tracked


logger = logging.getLogger(__name__)

CONTEXT_URL = "https://aaep-protocol.org/context/v1"
AAEP_VERSION = "1.0.0"

# ABNF-compliant ID prefixes (Chapter 3 §3.2)
ID_PREFIX_PATTERN = re.compile(r"^[a-z]+$")

# Risk classification
HIGH_RISK_TOOL_PATTERNS = (
    "send_email", "transfer_funds", "delete_record", "delete_file",
    "drop_table", "send_payment", "publish_post", "make_call",
)
MEDIUM_RISK_TOOL_PATTERNS = (
    "update_profile", "create_record", "send_message", "publish_draft",
)

# What an unclassified tool is treated as. These are deliberately the most
# restrictive values the protocol has: a tool call nobody has classified gets
# the same treatment as one known to be dangerous, so the confirmation
# safeguard applies by default rather than only when someone remembered to
# annotate the tool.
UNCLASSIFIED_RISK_LEVEL = "high"
UNCLASSIFIED_IRREVERSIBLE = True


def make_id(prefix: str) -> str:
    """
    Generate an AAEP-format identifier with the given prefix.

    Examples:
        make_id("evt")  -> "evt_8a3f5b22c91e4d7a"
        make_id("sess") -> "sess_2c91a7b4d23f1e88"
        make_id("rpl")  -> "rpl_4f8a2e7d9c1b6a3f"
    """
    if not ID_PREFIX_PATTERN.match(prefix):
        raise ValueError(f"ID prefix must be lowercase letters only, got {prefix!r}")
    # Event and session identifiers need collision resistance, which 8 random
    # bytes provide. Reply tokens gate an irreversible action, so they are
    # issued with twice that; see REPLY_TOKEN_BYTES.
    nbytes = REPLY_TOKEN_BYTES if prefix == "rpl" else 8
    return f"{prefix}_{secrets.token_hex(nbytes)}"


#: Random bytes in a reply token. A reply token is what stands between a
#: high-risk irreversible tool call and its execution, so it is sized as a
#: credential rather than as an identifier.
REPLY_TOKEN_BYTES = 16


def now_iso() -> str:
    """Return current time in AAEP-compliant RFC 3339 format with millisecond precision."""
    t = datetime.now(timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def classify_error_category(exc: BaseException) -> str:
    """
    Map a Python exception to an AAEP error_category value.

    Returns one of: timeout, network, authentication, authorization,
    rate_limit, invalid_input, internal, transient, unknown.
    """
    if isinstance(exc, asyncio.TimeoutError) or isinstance(exc, TimeoutError):
        return "timeout"
    if isinstance(exc, ConnectionError):
        return "network"
    if isinstance(exc, PermissionError):
        return "authorization"
    if isinstance(exc, (ValueError, TypeError, KeyError)):
        return "invalid_input"
    if isinstance(exc, MemoryError):
        return "internal"
    return "unknown"


def is_classified(tool_name: str) -> bool:
    """
    Return True if the name heuristic recognises this tool, False otherwise.

    A False result means the tool is unclassified: nothing in this process
    knows what calling it does. See classify_risk for how that is handled.
    """
    lower = tool_name.lower()
    return any(p in lower for p in HIGH_RISK_TOOL_PATTERNS) or any(
        p in lower for p in MEDIUM_RISK_TOOL_PATTERNS
    )


def classify_risk(
    tool_name: str,
    *,
    allow_unclassified: bool = False,
) -> tuple[str, bool]:
    """
    Classify a tool's risk level and reversibility based on its name.

    Returns (risk_level, irreversible).

    This is a heuristic. Real production code should use an explicit tool
    registry with metadata rather than name matching.

    Unclassified tools fail closed. When the name matches nothing, this
    returns ("high", True) rather than ("low", False). A tool nobody has
    classified is not known to be safe, it is only unexamined, and treating
    it as low risk and reversible means the confirmation safeguard never
    sees the one call that most needed it. Callers gate on
    `irreversible or risk_level == "high"`, so the fail-closed value routes
    the call through the confirmation protocol instead of running it silently.

    Set allow_unclassified=True to restore the old permissive default of
    ("low", False). Every such call logs a warning, because the setting
    disables a safety control and that should be visible in the logs of
    whoever turned it on.
    """
    lower = tool_name.lower()
    for pattern in HIGH_RISK_TOOL_PATTERNS:
        if pattern in lower:
            return "high", True
    for pattern in MEDIUM_RISK_TOOL_PATTERNS:
        if pattern in lower:
            return "medium", False

    if allow_unclassified:
        logger.warning(
            "Tool %r has no risk classification and allow_unclassified is set, so it "
            "is being treated as low risk and reversible. The AAEP confirmation "
            "safeguard will not apply to this call. Classify the tool to remove this "
            "warning.",
            tool_name,
        )
        return "low", False

    logger.warning(
        "Tool %r has no risk classification, so it is being treated as high risk and "
        "irreversible and will require confirmation. Classify the tool to give it an "
        "accurate risk level.",
        tool_name,
    )
    return UNCLASSIFIED_RISK_LEVEL, UNCLASSIFIED_IRREVERSIBLE


# Field names whose values are never shown. Matched as substrings against the
# lower-cased name, so "api_key", "X-Auth-Token" and "db_password" all match.
#
# The list is deliberately broad. "key" also matches "keyword" and "monkey",
# which over-redacts, and that is the direction to err in: a redacted keyword
# is a small annoyance, a leaked key is somebody's bank account. The summary
# exists so a screen reader can say what a tool is about to do, not to carry
# the arguments themselves.
SECRET_FIELD_SUBSTRINGS = (
    "password",
    "passwd",
    "pwd",
    "secret",
    "token",
    "key",
    "auth",
    "credential",
    "cookie",
    "signature",
)

#: How deep to walk into nested arguments before giving up and saying so.
MAX_ARGS_DEPTH = 4

#: Rendered in place of anything past MAX_ARGS_DEPTH. Never the value itself:
#: the whole point of the bound is that it is the place where checking stops,
#: so it has to be the place where showing stops too.
TRUNCATED = "[truncated]"

REDACTED = "[redacted]"

# Secrets that travel inside a string rather than under a telling field name.
# A URL with ?token=... or an Authorization header value carries its secret in
# the value, where no field-name check can see it.
_VALUE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Authorization header values: "Bearer eyJ...", "Basic dXNlcjpwYXNz".
    (re.compile(r"\b(Bearer|Basic|Token|Digest)\s+[\w\-._~+/=]{8,}",
                re.IGNORECASE), r"\1 " + REDACTED),
    # Query string and form parameters. The name is matched loosely for the
    # same reason as the field list above.
    (re.compile(
        r"\b([\w.\-]*(?:password|passwd|pwd|secret|token|key|auth|credential)"
        r"[\w.\-]*)=([^&\s\"\']+)",
        re.IGNORECASE), r"\1=" + REDACTED),
    # Credentials in a URL: https://user:password@host
    (re.compile(r"://([^:/?#\s]+):([^@/?#\s]+)@"), r"://\1:" + REDACTED + "@"),
    # PEM private key blocks.
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?"
                r"(-----END [A-Z ]*PRIVATE KEY-----|$)"), REDACTED),
    # Vendor key shapes, which are recognisable on sight and worth catching
    # even under an innocent field name.
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), REDACTED),              # AWS
    (re.compile(r"\bASIA[0-9A-Z]{16}\b"), REDACTED),              # AWS, temporary
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}"), REDACTED),       # GitHub
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), REDACTED),     # GitHub, fine-grained
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"), REDACTED),     # Slack
    (re.compile(r"\b[rs]k_(?:live|test)_[A-Za-z0-9]{10,}"), REDACTED),  # Stripe
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b"), REDACTED),        # Google
    (re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9\-_]{20,}"), REDACTED),  # sk- style
    (re.compile(r"\bglpat-[A-Za-z0-9\-_]{15,}"), REDACTED),        # GitLab
    # JSON Web Tokens. Three base64url segments, which is distinctive enough
    # not to catch ordinary text.
    (re.compile(r"\beyJ[A-Za-z0-9\-_]{8,}\.[A-Za-z0-9\-_]{8,}"
                r"\.[A-Za-z0-9\-_]*"), REDACTED),
)


def _is_secret_name(name: Any) -> bool:
    """Does this field name declare its value to be a secret?"""
    lowered = str(name).lower()
    return any(s in lowered for s in SECRET_FIELD_SUBSTRINGS)


def redact_secret_patterns(text: str) -> str:
    """
    Remove recognisable secrets from a string value.

    Catches what a field-name check cannot: a token in a query string, an
    Authorization header value, a vendor key under an innocent field name.
    """
    for pattern, replacement in _VALUE_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def _summarize_value(value: Any, depth: int) -> str:
    """
    Render one argument value with secrets removed, recursing into containers.

    depth is how many levels down this value sits. Past MAX_ARGS_DEPTH nothing
    is rendered at all, because that is the level at which the secret-name
    check stops running and an unchecked value must not be shown.
    """
    if depth > MAX_ARGS_DEPTH:
        return TRUNCATED

    if isinstance(value, Mapping):
        parts = [
            f"{k}={REDACTED}" if _is_secret_name(k)
            else f"{k}={_summarize_value(v, depth + 1)}"
            for k, v in value.items()
        ]
        return "{" + ", ".join(parts) + "}"

    # Strings are iterable but are values, not containers, so they are checked
    # before the sequence branch.
    if isinstance(value, (str, bytes, bytearray)):
        text = value.decode("utf-8", "replace") if isinstance(
            value, (bytes, bytearray)
        ) else value
        return redact_secret_patterns(text)

    if isinstance(value, (list, tuple, set, frozenset)):
        rendered = [_summarize_value(item, depth + 1) for item in value]
        return "[" + ", ".join(rendered) + "]"

    return redact_secret_patterns(str(value))


def safe_args_summary(args: Any, max_chars: int = 1000) -> str:
    """
    Produce a safe summary of tool arguments, redacting secret-looking values.

    A value is withheld when its field name says it is a secret, at any depth,
    or when the value itself looks like a credential. Dictionaries, lists,
    tuples and sets are walked to MAX_ARGS_DEPTH; anything deeper is rendered
    as [truncated].

    The summary is written into args_summary on tool events and into the
    action text of agent.awaiting.confirmation, both of which go to every
    subscriber and are routinely captured to disk, so Chapter 10 of the
    specification requires that no secret reaches it.
    """
    if not isinstance(args, Mapping):
        # Adapters pass through whatever their framework gave them, which is
        # not always a dict. Summarising it is better than raising inside an
        # event emitter.
        return _summarize_value(args, 1)[:max_chars]

    parts = []
    for k, v in args.items():
        if _is_secret_name(k):
            parts.append(f"{k}={REDACTED}")
            continue
        v_str = _summarize_value(v, 1)
        if len(v_str) > 80:
            # Truncating after redaction, never before: cutting first could
            # leave the front half of a secret behind.
            v_str = v_str[:77] + "..."
        parts.append(f"{k}={v_str}")
    return ", ".join(parts)[:max_chars]


# === Stream coalescing ===

@dataclass
class StreamCoalescer:
    """
    Buffers streaming tokens and emits agent.output.streaming events at
    coalesce boundaries (default: sentence boundaries).

    Usage:
        coalescer = StreamCoalescer(emitter, session_id="sess_x", output_id="out_y")
        coalescer.add_token("Hello ")
        coalescer.add_token("world. ")
        coalescer.add_token("How are you?")
        coalescer.finish()
    """

    emitter: "AAEPEmitter"
    session_id: str
    output_id: str
    coalesce_at: str = "sentence"  # one of: word, sentence, paragraph, completion
    language: str | None = None

    _buffer: str = field(default="", init=False)
    _position: int = field(default=0, init=False)
    _finished: bool = field(default=False, init=False)

    def add_token(self, token: str) -> None:
        """Add a token. May emit one or more events if coalesce boundaries are hit."""
        if self._finished:
            raise RuntimeError("Cannot add tokens to a finished coalescer")
        self._buffer += token
        self._flush_at_boundary()

    def finish(self) -> None:
        """Flush any remaining buffer and emit the final completion event."""
        if self._finished:
            return
        self._emit_chunk(self._buffer, complete=True)
        self._buffer = ""
        self._finished = True

    def _flush_at_boundary(self) -> None:
        """Emit events at every coalesce boundary present in the buffer."""
        boundaries = self._find_boundaries()
        for boundary_end in boundaries:
            chunk = self._buffer[:boundary_end]
            self._buffer = self._buffer[boundary_end:]
            self._emit_chunk(chunk, complete=False)

    def _find_boundaries(self) -> list[int]:
        """Find positions (end-indices) of coalesce boundaries in the buffer."""
        if self.coalesce_at == "completion":
            return []  # only flushed on .finish()
        if self.coalesce_at == "word":
            return [m.end() for m in re.finditer(r"\S+\s+", self._buffer)]
        if self.coalesce_at == "sentence":
            # End of sentence: ., !, ? followed by whitespace or end
            return [m.end() for m in re.finditer(r"[.!?](\s|$)", self._buffer)]
        if self.coalesce_at == "paragraph":
            return [m.end() for m in re.finditer(r"\n\n", self._buffer)]
        return []

    def _emit_chunk(self, chunk: str, *, complete: bool) -> None:
        if not chunk and not complete:
            return
        self.emitter.output_streaming(
            session_id=self.session_id,
            output_id=self.output_id,
            chunk=chunk,
            position=self._position,
            complete=complete,
            coalesce_hint=self.coalesce_at if not complete else "completion",
            language=self.language,
        )
        self._position += len(chunk)


# === The Emitter ===

# Type alias for the send-event callable
SendEventFn = Callable[[dict[str, Any]], Awaitable[None] | None]


@dataclass
class PendingReply:
    """
    One outstanding confirmation or clarification, and what answers it.

    A reply token is only meaningful alongside what it was issued for. Holding
    the session, the event and the deadline next to the token is what lets
    `submit_reply` refuse a reply that names the wrong session, arrives after
    the window the producer advertised, or is the second reply to a question
    that has already been answered.
    """

    #: The session the confirmation was raised in. A reply naming a different
    #: session is not an answer to this question.
    session_id: str

    #: The event that carried the token, so a reply can be traced to it.
    event_id: str

    #: Monotonic deadline. Past this the token is spent whether or not anyone
    #: is waiting, because the producer told the subscriber it would be.
    expires_at: float

    #: Set once a decision arrives. First writer wins; a later reply to an
    #: answered question is discarded.
    decision: str | None = None

    #: Resolved when a decision arrives, created on the first await because
    #: await_confirmation may be called with no running loop.
    future: "asyncio.Future | None" = None


#: Fields that carry text written for a person to read or hear. `pace_wpm` is
#: a rate at which to read those, so §3.4.5 forbids it on an event with none
#: of them: a rate at which to read nothing says nothing.
#:
#: Kept in step with HUMAN_READABLE_FIELDS in the conformance suite.
HUMAN_READABLE_FIELDS = (
    "summary_terse", "summary_normal", "summary_detailed",
    "action", "consequence", "question", "context",
    "chunk", "step_label", "error_message", "result_summary",
    "state_detail", "reason", "request_text",
    # args_summary belongs here for both reasons this list exists. It is read
    # aloud, because it is rendered into the confirmation's action text, so a
    # speech rate for it is meaningful. And it is the field a secret or a
    # patient identifier reaches first, so anything scanning for those has to
    # look at it. Leaving it out meant the medical dimension's PHI scan did
    # not look at the field most likely to carry an identifier.
    "args_summary",
)

#: Bounds §3.4.5 sets on pace_wpm. A producer that computes a rate outside
#: them has a bug, and emitting it would make the event invalid, so the
#: emitter clamps rather than shipping something the schema rejects.
PACE_WPM_MIN = 80
PACE_WPM_MAX = 600

#: What cognitive_load this producer puts on each event type, per §3.4.6.
#:
#: `low` is for events that ask almost nothing of the listener: a step
#: finished, a state changed. `standard` is for events carrying content the
#: listener has to take in.
#:
#: `reduced` is not here, and that is deliberate. §3.4.6 says `reduced` means
#: the producer deliberately simplified the event's text. This producer does
#: not simplify anything, so claiming it would be a lie that a subscriber acts
#: on. An integrator who does simplify passes cognitive_load explicitly.
DEFAULT_COGNITIVE_LOAD: dict[str, str] = {
    "aaep:agent.state.changed": "low",
    "aaep:agent.progress.updated": "low",
    "aaep:agent.tool.invoked": "standard",
    "aaep:agent.tool.completed": "standard",
    "aaep:agent.output.streaming": "standard",
    "aaep:agent.session.started": "low",
    "aaep:agent.session.completed": "low",
    "aaep:agent.session.cancelled": "low",
    "aaep:agent.session.errored": "standard",
    "aaep:agent.awaiting.confirmation": "standard",
    "aaep:agent.awaiting.clarification": "standard",
    "aaep:agent.handoff.requested": "standard",
}


class AAEPEmitter:
    """
    Emits AAEP events via a configured transport callback.

    The send_event callable receives a dict (a complete AAEP event) and must
    deliver it to subscribers. It can be sync or async; the emitter handles both.
    """

    def __init__(
        self,
        send_event: SendEventFn,
        *,
        agent_id: str = "aaep-minimal-producer",
        agent_version: str = "1.0.0",
        agent_name: str = "AAEP Minimal Producer",
        model: str | None = None,
        pace_wpm: int | None = None,
        language: str | None = None,
        emit_cognitive_load: bool = True,
    ):
        """
        Build an emitter.

        pace_wpm, added in 1.1.0 by ACP-0004, is the speech rate this producer
        recommends for its text, in words per minute. Leave it None and the
        emitter asks the multilingual extension for a rate for `language`,
        where that extension is installed and knows the language. Leave both
        None and no rate is emitted, which is the conforming default: §3.4.5
        says absence means the producer has no recommendation.

        The rate matters most where it is least obvious. Yoruba and Igbo carry
        meaning in pitch contour, so a speech engine running at a rate tuned
        for English runs `é`, `è` and `e` together, and those are three
        different words.

        emit_cognitive_load is on by default and adds the per-event-type
        values in DEFAULT_COGNITIVE_LOAD. Turn it off for a producer that has
        nothing honest to say about it; an absent field means exactly that,
        and is better than a wrong one.
        """
        self._send = send_event
        self._language = language
        self._emit_cognitive_load = emit_cognitive_load
        self._pace_wpm = self._resolve_pace(pace_wpm, language)
        self._sequence_numbers: dict[str, int] = {}
        # One record per outstanding reply token. See PendingReply: the record
        # carries what the token is bound to and when it expires, so a reply
        # can be checked against the request it claims to answer.
        self._pending: dict[str, PendingReply] = {}
        self.producer_info = {
            "agent_id": agent_id,
            "agent_version": agent_version,
            "agent_name": agent_name,
        }
        if model:
            self.producer_info["model"] = model

    # === Session lifecycle ===

    def start_session(
        self,
        *,
        summary_normal: str,
        request_text: str | None = None,
        requested_by: str | None = None,
        expected_duration_ms: int | None = None,
        tools_available: list[str] | None = None,
    ) -> str:
        """Emit agent.session.started; returns the new session_id."""
        session_id = make_id("sess")
        self._emit({
            "@context": CONTEXT_URL,
            "aaep_version": AAEP_VERSION,
            "type": "aaep:agent.session.started",
            "event_id": make_id("evt"),
            "session_id": session_id,
            "sequence_number": self._next_seq(session_id),
            "timestamp": now_iso(),
            "producer": dict(self.producer_info),
            "urgency": "normal",
            "summary_normal": summary_normal,
            **({"request_text": request_text} if request_text else {}),
            **({"requested_by": requested_by} if requested_by else {}),
            **({"expected_duration_ms": expected_duration_ms} if expected_duration_ms else {}),
            **({"tools_available": tools_available} if tools_available else {}),
        })
        return session_id

    def complete_session(
        self,
        *,
        session_id: str,
        summary_normal: str,
        duration_ms: int | None = None,
        tool_invocations_count: int | None = None,
    ) -> None:
        """Emit agent.session.completed."""
        self._emit({
            "@context": CONTEXT_URL,
            "type": "aaep:agent.session.completed",
            "event_id": make_id("evt"),
            "session_id": session_id,
            "sequence_number": self._next_seq(session_id),
            "timestamp": now_iso(),
            "producer": dict(self.producer_info),
            "urgency": "normal",
            "summary_normal": summary_normal,
            **({"duration_ms": duration_ms} if duration_ms is not None else {}),
            **({"tool_invocations_count": tool_invocations_count}
               if tool_invocations_count is not None else {}),
        })

    def error_session(
        self,
        *,
        session_id: str,
        error_category: str,
        summary_normal: str,
        error_message: str | None = None,
        recoverable: bool = False,
        remediation_hint: str | None = None,
    ) -> None:
        """Emit agent.session.errored with urgency='critical'."""
        self._emit({
            "@context": CONTEXT_URL,
            "type": "aaep:agent.session.errored",
            "event_id": make_id("evt"),
            "session_id": session_id,
            "sequence_number": self._next_seq(session_id),
            "timestamp": now_iso(),
            "producer": dict(self.producer_info),
            "urgency": "critical",  # MUST be critical per Chapter 4 §4.1.3
            "error_category": error_category,
            "summary_normal": summary_normal,
            **({"error_message": error_message} if error_message else {}),
            "recoverable": recoverable,
            **({"remediation_hint": remediation_hint} if remediation_hint else {}),
        })

    def cancelled_session(
        self,
        *,
        session_id: str,
        cancelled_by: str = "system",
        summary_normal: str = "Session cancelled.",
    ) -> None:
        """Emit agent.session.cancelled."""
        self._emit({
            "@context": CONTEXT_URL,
            "type": "aaep:agent.session.cancelled",
            "event_id": make_id("evt"),
            "session_id": session_id,
            "sequence_number": self._next_seq(session_id),
            "timestamp": now_iso(),
            "producer": dict(self.producer_info),
            "urgency": "normal",
            "cancelled_by": cancelled_by,
            "summary_normal": summary_normal,
        })

    # === State and progress ===

    def state_changed(
        self,
        *,
        session_id: str,
        from_state: str,
        to_state: str,
        summary_normal: str,
    ) -> None:
        """Emit agent.state.changed."""
        self._emit({
            "@context": CONTEXT_URL,
            "type": "aaep:agent.state.changed",
            "event_id": make_id("evt"),
            "session_id": session_id,
            "sequence_number": self._next_seq(session_id),
            "timestamp": now_iso(),
            "producer": dict(self.producer_info),
            "urgency": "normal",
            "from_state": from_state,
            "to_state": to_state,
            "summary_normal": summary_normal,
        })

    # === Tool invocations ===

    def tool_invoked(
        self,
        *,
        session_id: str,
        tool: str,
        tool_call_id: str,
        args_summary: str,
        risk_level: str = "low",
        irreversible: bool = False,
        summary_normal: str | None = None,
    ) -> None:
        """Emit agent.tool.invoked."""
        self._emit({
            "@context": CONTEXT_URL,
            "type": "aaep:agent.tool.invoked",
            "event_id": make_id("evt"),
            "session_id": session_id,
            "sequence_number": self._next_seq(session_id),
            "timestamp": now_iso(),
            "producer": dict(self.producer_info),
            "urgency": "normal",
            "tool": tool,
            "tool_call_id": tool_call_id,
            "args_summary": args_summary,
            "risk_level": risk_level,
            "irreversible": irreversible,
            "summary_normal": summary_normal or f"Calling {tool}.",
        })

    def tool_completed(
        self,
        *,
        session_id: str,
        tool: str,
        tool_call_id: str,
        status: str,
        summary_normal: str = "",
        error_message: str | None = None,
    ) -> None:
        """Emit agent.tool.completed. status must be 'success', 'error', or 'timeout'."""
        if status not in ("success", "error", "timeout"):
            raise ValueError(f"status must be success/error/timeout, got {status!r}")
        self._emit({
            "@context": CONTEXT_URL,
            "type": "aaep:agent.tool.completed",
            "event_id": make_id("evt"),
            "session_id": session_id,
            "sequence_number": self._next_seq(session_id),
            "timestamp": now_iso(),
            "producer": dict(self.producer_info),
            "urgency": "normal",
            "tool": tool,
            "tool_call_id": tool_call_id,
            "status": status,
            **({"summary_normal": summary_normal} if summary_normal else {}),
            **({"error_message": error_message} if error_message else {}),
        })

    # === Streaming output ===

    def output_streaming(
        self,
        *,
        session_id: str,
        output_id: str,
        chunk: str,
        position: int,
        complete: bool,
        coalesce_hint: str = "none",
        language: str | None = None,
    ) -> None:
        """Emit agent.output.streaming."""
        event = {
            "@context": CONTEXT_URL,
            "type": "aaep:agent.output.streaming",
            "event_id": make_id("evt"),
            "session_id": session_id,
            "sequence_number": self._next_seq(session_id),
            "timestamp": now_iso(),
            "producer": dict(self.producer_info),
            "urgency": "normal",
            "chunk": chunk,
            "position": position,
            "complete": complete,
            "coalesce_hint": coalesce_hint,
            "output_id": output_id,
        }
        if language:
            event["language"] = language
        self._emit(event)

    # === Confirmation ===

    def await_confirmation(
        self,
        *,
        session_id: str,
        action: str,
        consequence: str,
        timeout_seconds: int = 300,
        default_decision: str = "reject",
        risk_level: str = "low",
        irreversible: bool = False,
        summary_normal: str | None = None,
    ) -> str:
        """
        Emit agent.awaiting.confirmation; returns the reply_token for awaiting decision.

        Enforces the safety rule: irreversible+high or irreversible+medium MUST
        default to reject. The schema also enforces this, but we check at runtime
        as defense in depth.
        """
        if irreversible and risk_level in ("high", "medium") and default_decision != "reject":
            raise ValueError(
                f"Irreversible {risk_level}-risk confirmations MUST have "
                f"default_decision='reject' (got {default_decision!r}). "
                "This is enforced both by the schema and at runtime."
            )

        reply_token = make_id("rpl")
        event_id = make_id("evt")
        self._register_pending(
            reply_token,
            session_id=session_id,
            event_id=event_id,
            timeout_seconds=timeout_seconds,
        )

        self._emit({
            "@context": CONTEXT_URL,
            "type": "aaep:agent.awaiting.confirmation",
            "event_id": event_id,
            "session_id": session_id,
            "sequence_number": self._next_seq(session_id),
            "timestamp": now_iso(),
            "producer": dict(self.producer_info),
            "urgency": "critical",  # MUST be critical per Chapter 4 §4.4.1
            "action": action,
            "consequence": consequence,
            "reply_token": reply_token,
            "timeout_seconds": timeout_seconds,
            "default_decision": default_decision,
            "risk_level": risk_level,
            "irreversible": irreversible,
            "summary_normal": summary_normal or f"Confirm: {action}",
        })
        return reply_token

    def pending_reply_tokens(self) -> list[str]:
        """
        The reply tokens currently outstanding, newest last.

        Exposed because an unattended demo or a test needs to answer its own
        confirmation, and reaching into the emitter's internals to do that
        breaks every time the internals change. Expired tokens are dropped
        first, so what comes back is answerable.
        """
        self._expire_pending()
        return list(self._pending)

    def pending_reply_session(self, reply_token: str) -> str | None:
        """The session a token was issued in, or None if it is not pending."""
        found = self._lookup_pending(reply_token)
        return found[1].session_id if found else None

    def _register_pending(
        self,
        reply_token: str,
        *,
        session_id: str,
        event_id: str,
        timeout_seconds: int,
    ) -> None:
        """Record what a freshly issued reply token answers, and until when."""
        self._expire_pending()
        self._pending[reply_token] = PendingReply(
            session_id=session_id,
            event_id=event_id,
            expires_at=time.monotonic() + max(0, timeout_seconds),
        )

    def _expire_pending(self) -> None:
        """Drop every token whose advertised window has closed."""
        now = time.monotonic()
        for token in [t for t, p in self._pending.items() if p.expires_at <= now]:
            pending = self._pending.pop(token, None)
            if pending is not None and pending.future is not None:
                if not pending.future.done():
                    pending.future.cancel()
            logger.info(
                "Reply token expired unanswered; the default decision applies."
            )

    def _lookup_pending(self, reply_token: str) -> tuple[str, PendingReply] | None:
        """
        Find the record for a token, comparing in constant time.

        A dict lookup would be faster. It also compares the caller's string
        against stored keys in a way whose timing depends on how much of the
        token matched, and this token is the thing standing between a
        high-risk irreversible call and its execution.
        """
        if not isinstance(reply_token, str) or not reply_token:
            return None
        for known, pending in self._pending.items():
            if secrets.compare_digest(known, reply_token):
                return known, pending
        return None

    def submit_reply(
        self,
        reply_token: str,
        decision: str,
        *,
        session_id: str | None = None,
    ) -> bool:
        """
        Record a decision against an outstanding reply token.

        Returns True when the decision was accepted and False when it was not,
        so a transport can answer the subscriber honestly rather than always
        reporting success.

        A reply is refused when the token is unknown, when its window has
        closed, when it has already been answered, or when `session_id` is
        given and names a different session from the one the confirmation was
        raised in. The first accepted reply wins: a second reply to an
        answered question is discarded rather than overwriting the first.
        """
        self._expire_pending()
        found = self._lookup_pending(reply_token)
        if found is None:
            logger.warning("Reply refused: unknown or expired reply token.")
            return False
        token, pending = found

        if session_id is not None and not secrets.compare_digest(
            pending.session_id, session_id
        ):
            logger.warning(
                "Reply refused: the reply names a different session from the "
                "confirmation it claims to answer."
            )
            return False

        if pending.decision is not None:
            logger.warning(
                "Reply refused: this confirmation has already been answered."
            )
            return False

        pending.decision = decision
        if pending.future is not None and not pending.future.done():
            pending.future.set_result(decision)
        return True

    async def wait_for_decision(self, reply_token: str) -> str:
        """
        Block until the reply arrives.

        Raises KeyError for an unknown or expired token, and
        asyncio.CancelledError if the token expires while being awaited. The
        caller treats either as "no answer came" and applies the event's
        default_decision, which for an irreversible high-risk call is reject.
        """
        self._expire_pending()
        found = self._lookup_pending(reply_token)
        if found is None:
            raise KeyError("Unknown or expired reply_token")
        token, pending = found

        if pending.decision is not None:
            self._pending.pop(token, None)
            return pending.decision

        if pending.future is None:
            pending.future = asyncio.get_running_loop().create_future()
        try:
            return await pending.future
        finally:
            # Single use. The token is spent whether the wait succeeded, timed
            # out or was cancelled, so it can never answer a second question.
            self._pending.pop(token, None)

    # === Internals ===

    def _next_seq(self, session_id: str) -> int:
        """Get the next sequence number for a session."""
        seq = self._sequence_numbers.get(session_id, 0)
        self._sequence_numbers[session_id] = seq + 1
        return seq

    @staticmethod
    def _resolve_pace(pace_wpm: int | None, language: str | None) -> int | None:
        """
        Work out the speech rate to recommend, or None for no recommendation.

        An explicit rate wins. Failing that, the multilingual extension is
        asked for a rate for the language, if that extension is installed and
        knows the language. Failing that, nothing: §3.4.5 says an absent
        pace_wpm means the producer has no recommendation, which is the
        truthful thing for a producer that has none.

        The extension is imported here rather than at module scope because
        this producer does not depend on it. A producer serving English has no
        reason to install a Yoruba, Hausa and Igbo locale table.
        """
        if pace_wpm is not None:
            return max(PACE_WPM_MIN, min(PACE_WPM_MAX, int(pace_wpm)))
        if not language:
            return None
        try:
            from aaep_ext_african_languages import recommended_pace
        except ImportError:
            return None
        # The extension keys on the language subtag, so "yo-NG" has to become
        # "yo" before it is asked.
        subtag = language.split("-")[0].lower()
        try:
            recommendation = recommended_pace(subtag)
        except Exception:
            return None
        if not isinstance(recommendation, dict):
            return None
        default = recommendation.get("default")
        if not isinstance(default, int):
            return None
        # Only for a language the extension actually covers. It falls back to
        # the English range for anything it does not know, and emitting that
        # as a recommendation for Japanese would be a claim nobody made.
        from aaep_ext_african_languages.locale_data import PACE_WPM as _TABLE
        if subtag not in _TABLE:
            return None
        return max(PACE_WPM_MIN, min(PACE_WPM_MAX, default))

    def _add_hints(self, event: dict[str, Any]) -> dict[str, Any]:
        """
        Add pace_wpm and cognitive_load, where this producer has something to say.

        Neither overwrites a value a caller set explicitly: an integrator who
        passed cognitive_load for one event knows something the default map
        does not.
        """
        if (
            self._pace_wpm is not None
            and "pace_wpm" not in event
            and any(
                isinstance(event.get(f), str) and event[f].strip()
                for f in HUMAN_READABLE_FIELDS
            )
        ):
            event["pace_wpm"] = self._pace_wpm

        if self._emit_cognitive_load and "cognitive_load" not in event:
            load = DEFAULT_COGNITIVE_LOAD.get(str(event.get("type", "")))
            if load is not None:
                event["cognitive_load"] = load

        return event

    def _emit(self, event: dict[str, Any]) -> None:
        """Internal: send the event through the configured transport."""
        result = self._send(self._add_hints(event))
        if asyncio.iscoroutine(result):
            spawn_tracked(result, name="aaep-emit")
