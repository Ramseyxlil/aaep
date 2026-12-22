# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Structural checks every inbound event passes before a subscriber acts on it.

A subscriber reads whatever the producer sends. A producer is somebody else's
program, driven by somebody else's model, calling somebody else's tools, so an
event can be malformed by accident or on purpose. Two things follow from that.

The first is that parsing has to be bounded. A subscriber that calls json.loads
on an arbitrary number of bytes, or on a document nested ten thousand deep, can
be stopped by a producer sending one message. The limits here match the
producer's own, so a well-behaved producer never trips them.

The second is that a confirmation has to be checked before it is presented. A
confirmation is read aloud to somebody who is being asked to approve an action,
and their answer is what decides whether an irreversible thing happens. An event
missing its reply token, or carrying a timeout the subscriber cannot interpret,
or claiming to be a confirmation without saying what the action is, must not be
presented as a question with an answer. Chapter 10 states this as a MUST:
subscribers validate inbound messages against their schema before use.

Full schema validation needs jsonschema and the schema files. The CLI subscriber
can have both, and uses them when --validate is passed. These checks are what
runs regardless, with no dependency beyond the standard library, because a
subscriber that only validates when asked is a subscriber that does not validate.

Kept in step with the copies in the Narrator bridge and the NVDA add-on. Each
subscriber is an independently installable package, and none of them should
have to depend on another to parse an event safely.
"""

from __future__ import annotations

from typing import Any

#: Largest SSE data payload a subscriber will parse, matching MAX_EVENT_BYTES
#: in the reference producer. A producer that emits more than this has a bug,
#: and parsing it would not help the person waiting to hear the event.
MAX_EVENT_BYTES = 256 * 1024

#: Deepest nesting a subscriber will walk. Well past anything the schemas
#: allow, and far short of what crashes a recursive walk.
MAX_JSON_DEPTH = 20

#: Widest object or array a subscriber will walk.
MAX_JSON_WIDTH = 1000

#: The twelve core event types, as they appear on the wire.
CORE_EVENT_TYPES = frozenset({
    "aaep:agent.session.started",
    "aaep:agent.state.changed",
    "aaep:agent.progress.updated",
    "aaep:agent.output.streaming",
    "aaep:agent.tool.invoked",
    "aaep:agent.tool.completed",
    "aaep:agent.awaiting.confirmation",
    "aaep:agent.awaiting.clarification",
    "aaep:agent.handoff.requested",
    "aaep:agent.session.completed",
    "aaep:agent.session.errored",
    "aaep:agent.session.cancelled",
})

#: Fields the envelope schema marks required. sequence_number is not among
#: them, so it is not required here either.
REQUIRED_ENVELOPE_FIELDS = ("@context", "type", "event_id", "session_id",
                            "timestamp", "producer")

#: What a confirmation must carry before it can be presented as a question.
#: These are the confirmation schema's required fields, minus `type`, which is
#: already known by the time this runs.
REQUIRED_CONFIRMATION_FIELDS = ("action", "consequence", "reply_token",
                               "timeout_seconds", "default_decision")

#: What a clarification must carry, from the clarification schema's required
#: list minus `type`. The question is the whole point of the event, and the
#: reply token is what carries the answer back.
REQUIRED_CLARIFICATION_FIELDS = ("question", "reply_token", "timeout_seconds")

#: Response kinds the clarification schema allows.
ACCEPTED_RESPONSE_KINDS = frozenset(
    {"freetext", "yes_no", "multiple_choice", "numeric"}
)


#: pace_wpm and cognitive_load, added in 1.1.0 by ACP-0004, are deliberately
#: not checked here, and that is a decision rather than an omission.
#:
#: §3.4.5 says a subscriber MUST NOT refuse or discard an event because the
#: rate is outside a range it can use. A producer sending 9000 has a bug and
#: the conformance suite reports it as L1-ENV-009, but discarding the event
#: over it would cost the user the text, and for a confirmation that means
#: losing the question. The same reasoning covers cognitive_load: a value from
#: a newer version is ignored, not a reason to go quiet.
#:
#: So an unusable hint is ignored by whatever consumes it, in pacing.py for
#: the speech subscribers, and the event still reaches the user.


class EventTooLarge(ValueError):
    """The raw payload is past MAX_EVENT_BYTES, so it was not parsed."""


def check_payload_size(raw: str | bytes) -> None:
    """
    Raise EventTooLarge before parsing an oversized payload.

    Called with the bytes as they arrived, not with a parsed object: the point
    is to decide without parsing.
    """
    size = len(raw.encode("utf-8")) if isinstance(raw, str) else len(raw)
    if size > MAX_EVENT_BYTES:
        raise EventTooLarge(
            f"event is {size} bytes, the limit is {MAX_EVENT_BYTES}"
        )


def json_depth_and_width(value: Any, _depth: int = 1) -> tuple[int, int]:
    """
    Measure how deep and how wide a parsed document is.

    Returns (depth, widest). A scalar is depth 1 and width 0. Walked
    iteratively would be safer still, but a document that reaches Python's
    recursion limit here has already been parsed, and json.loads has its own
    limit well below it.
    """
    if isinstance(value, dict):
        if not value:
            return _depth, 0
        widest = len(value)
        deepest = _depth
        for item in value.values():
            depth, width = json_depth_and_width(item, _depth + 1)
            deepest = max(deepest, depth)
            widest = max(widest, width)
        return deepest, widest
    if isinstance(value, (list, tuple)):
        if not value:
            return _depth, 0
        widest = len(value)
        deepest = _depth
        for item in value:
            depth, width = json_depth_and_width(item, _depth + 1)
            deepest = max(deepest, depth)
            widest = max(widest, width)
        return deepest, widest
    return _depth, 0


def check_event(event: Any) -> str | None:
    """
    Decide whether an event is safe to act on.

    Returns None when it is, and a short reason when it is not. The reason is
    for a log or a debug display, so it names what is wrong without quoting
    the value, which can carry anything.

    This is a structural check, not schema validation. It answers the question
    a subscriber has to answer before dispatch: is this an AAEP event of a type
    I know, does it carry the fields the envelope requires, and if it is asking
    the user a question, does it carry everything needed to ask it and send the
    answer back.
    """
    if not isinstance(event, dict):
        return f"not a JSON object (got {type(event).__name__})"

    depth, width = json_depth_and_width(event)
    if depth > MAX_JSON_DEPTH:
        return f"nested {depth} deep, the limit is {MAX_JSON_DEPTH}"
    if width > MAX_JSON_WIDTH:
        return f"has a container of {width} members, the limit is {MAX_JSON_WIDTH}"

    event_type = event.get("type")
    if not isinstance(event_type, str):
        return "no type, or a type that is not a string"
    if not event_type.startswith("aaep:"):
        return "type is not in the aaep: namespace"

    missing = [f for f in REQUIRED_ENVELOPE_FIELDS if f not in event]
    if missing:
        return f"missing required envelope {_plural('field', missing)}: {', '.join(missing)}"

    for field in ("event_id", "session_id", "timestamp"):
        if not isinstance(event[field], str) or not event[field]:
            return f"{field} is not a non-empty string"
    if not isinstance(event["producer"], dict):
        return "producer is not an object"

    if "sequence_number" in event and not isinstance(event["sequence_number"], int):
        return "sequence_number is not an integer"
    if isinstance(event.get("sequence_number"), bool):
        # bool is an int in Python, and a sequence number of True is not one.
        return "sequence_number is not an integer"

    if event_type == "aaep:agent.awaiting.confirmation":
        return _check_confirmation(event)
    if event_type == "aaep:agent.awaiting.clarification":
        return _check_clarification(event)
    return None


def _check_confirmation(event: dict[str, Any]) -> str | None:
    """
    The extra checks a confirmation has to pass.

    A confirmation is read to somebody who is being asked to approve an
    action, and their answer decides whether an irreversible thing happens. An
    event that cannot carry that answer back, or that does not say what is
    being approved, is not a question: presenting it as one asks the user to
    decide about something nobody can describe.
    """
    missing = [f for f in REQUIRED_CONFIRMATION_FIELDS if f not in event]
    if missing:
        return f"confirmation missing {_plural('field', missing)}: {', '.join(missing)}"

    for field in ("action", "consequence"):
        if not isinstance(event[field], str) or not event[field].strip():
            return f"confirmation {field} is not a non-empty string"

    token = event["reply_token"]
    if not isinstance(token, str) or not token:
        return "confirmation reply_token is not a non-empty string"
    if not token.startswith("rpl_") or len(token) > 68:
        # The schema's pattern is ^rpl_[A-Za-z0-9]{1,64}$. Checking the shape
        # keeps a token that is really a path or a script out of whatever the
        # subscriber does with it next.
        return "confirmation reply_token is not shaped like a reply token"
    if not token[len("rpl_"):].isalnum():
        return "confirmation reply_token contains characters it may not"

    timeout = event["timeout_seconds"]
    if isinstance(timeout, bool) or not isinstance(timeout, int):
        return "confirmation timeout_seconds is not an integer"
    if not 1 <= timeout <= 86400:
        return f"confirmation timeout_seconds is {timeout}, outside 1 to 86400"

    if event["default_decision"] not in ("accept", "reject"):
        return "confirmation default_decision is neither accept nor reject"

    if "risk_level" in event and event["risk_level"] not in (
        "low", "medium", "high", "unclassified"
    ):
        return "confirmation risk_level is not a value this subscriber knows"
    if "irreversible" in event and not isinstance(event["irreversible"], bool):
        return "confirmation irreversible is not a boolean"

    return None


def _check_clarification(event: dict[str, Any]) -> str | None:
    """The extra checks a clarification has to pass."""
    missing = [f for f in REQUIRED_CLARIFICATION_FIELDS if f not in event]
    if missing:
        return f"clarification missing {_plural('field', missing)}: {', '.join(missing)}"

    if not isinstance(event["question"], str) or not event["question"].strip():
        return "clarification question is not a non-empty string"

    token = event["reply_token"]
    if not isinstance(token, str) or not token.startswith("rpl_") or len(token) > 68:
        return "clarification reply_token is not shaped like a reply token"
    if not token[len("rpl_"):].isalnum():
        return "clarification reply_token contains characters it may not"

    timeout = event["timeout_seconds"]
    if isinstance(timeout, bool) or not isinstance(timeout, int):
        return "clarification timeout_seconds is not an integer"
    if not 1 <= timeout <= 86400:
        return f"clarification timeout_seconds is {timeout}, outside 1 to 86400"

    kinds = event.get("accepted_response_kinds")
    if kinds is not None:
        if not isinstance(kinds, list) or not kinds:
            return "clarification accepted_response_kinds is not a non-empty list"
        unknown = [k for k in kinds
                   if not isinstance(k, str) or k not in ACCEPTED_RESPONSE_KINDS]
        if unknown:
            # Named rather than quoted: the value came from the producer.
            return (
                f"clarification lists {len(unknown)} response "
                f"{_plural('kind', unknown)} this subscriber does not know"
            )

    choices = event.get("choices")
    if choices is not None:
        if not isinstance(choices, list):
            return "clarification choices is not a list"
        if len(choices) > MAX_JSON_WIDTH:
            return f"clarification offers {len(choices)} choices"
        for choice in choices:
            if not isinstance(choice, dict):
                return "a clarification choice is not an object"
            for field in ("value", "label"):
                if not isinstance(choice.get(field), str) or not choice[field]:
                    return f"a clarification choice has no {field}"

    # A producer that says it will take a multiple choice and then offers none
    # leaves the subscriber with a question it cannot present.
    if (
        isinstance(kinds, list)
        and "multiple_choice" in kinds
        and not choices
    ):
        return "clarification accepts a multiple choice but offers no choices"

    return None


def _plural(word: str, items: list[Any]) -> str:
    return word if len(items) == 1 else f"{word}s"
