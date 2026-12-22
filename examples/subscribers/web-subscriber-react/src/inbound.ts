// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
/**
 * Structural checks every inbound event passes before the subscriber acts on it.
 *
 * A subscriber reads whatever the producer sends. A producer is somebody else's
 * program, driven by somebody else's model, calling somebody else's tools, so an
 * event can be malformed by accident or on purpose. Two things follow from that.
 *
 * The first is that parsing has to be bounded. A page that calls JSON.parse on
 * an arbitrary number of bytes can be stopped by a producer sending one message,
 * and a page that stops is a screen reader user who hears nothing. The limits
 * here match the producer's own, so a well-behaved producer never trips them.
 *
 * The second is that a confirmation has to be checked before it is presented. A
 * confirmation reaches an assertive live region and asks somebody to approve an
 * action, and their answer is what decides whether an irreversible thing
 * happens. An event missing its reply token, or claiming to be a confirmation
 * without saying what the action is, must not be rendered as a question with
 * buttons. Chapter 10 states this as a MUST: subscribers validate inbound
 * messages against their schema before use.
 *
 * Full schema validation would mean bundling a validator and the schemas into
 * every page that mounts this component. These checks need nothing, which is why
 * they can run on every event rather than when somebody remembers to ask.
 *
 * Kept in step with inbound.py in the CLI debug subscriber, the Narrator bridge
 * and the NVDA add-on.
 */

/**
 * Largest SSE data payload the subscriber will parse, matching MAX_EVENT_BYTES
 * in the reference producer. Measured in UTF-16 code units rather than bytes,
 * which overcounts nothing and undercounts nothing that matters at this scale.
 */
export const MAX_EVENT_CHARS = 256 * 1024;

/** Deepest nesting the subscriber will walk. */
export const MAX_JSON_DEPTH = 20;

/** Widest object or array the subscriber will walk. */
export const MAX_JSON_WIDTH = 1000;

/** The twelve core event types, as they appear on the wire. */
export const CORE_EVENT_TYPES: ReadonlySet<string> = new Set([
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
]);

/**
 * Fields the envelope schema marks required. sequence_number is not among
 * them, so it is not required here either.
 */
const REQUIRED_ENVELOPE_FIELDS = [
    "@context", "type", "event_id", "session_id", "timestamp", "producer",
] as const;

/** The confirmation schema's required fields, minus `type`. */
const REQUIRED_CONFIRMATION_FIELDS = [
    "action", "consequence", "reply_token", "timeout_seconds", "default_decision",
] as const;

/** The clarification schema's required fields, minus `type`. */
const REQUIRED_CLARIFICATION_FIELDS = [
    "question", "reply_token", "timeout_seconds",
] as const;

/** Response kinds the clarification schema allows. */
const ACCEPTED_RESPONSE_KINDS: ReadonlySet<string> = new Set([
    "freetext", "yes_no", "multiple_choice", "numeric",
]);

/** ^rpl_[A-Za-z0-9]{1,64}$, the schema's pattern for a reply token. */
const REPLY_TOKEN_PATTERN = /^rpl_[A-Za-z0-9]{1,64}$/;


/** How deep and how wide a parsed document is. A scalar is depth 1, width 0. */
export function jsonDepthAndWidth(
    value: unknown,
    depth = 1,
): { depth: number; width: number } {
    if (Array.isArray(value)) {
        if (value.length === 0) return { depth, width: 0 };
        let deepest = depth;
        let widest = value.length;
        for (const item of value) {
            const inner = jsonDepthAndWidth(item, depth + 1);
            deepest = Math.max(deepest, inner.depth);
            widest = Math.max(widest, inner.width);
        }
        return { depth: deepest, width: widest };
    }
    if (typeof value === "object" && value !== null) {
        const values = Object.values(value as Record<string, unknown>);
        if (values.length === 0) return { depth, width: 0 };
        let deepest = depth;
        let widest = values.length;
        for (const item of values) {
            const inner = jsonDepthAndWidth(item, depth + 1);
            deepest = Math.max(deepest, inner.depth);
            widest = Math.max(widest, inner.width);
        }
        return { depth: deepest, width: widest };
    }
    return { depth, width: 0 };
}

function isNonEmptyString(value: unknown): value is string {
    return typeof value === "string" && value.length > 0;
}

function isInteger(value: unknown): value is number {
    return typeof value === "number" && Number.isInteger(value);
}

function plural(word: string, items: readonly unknown[]): string {
    return items.length === 1 ? word : `${word}s`;
}

/**
 * pace_wpm and cognitive_load, added in 1.1.0 by ACP-0004, are deliberately
 * not checked here, and that is a decision rather than an omission.
 *
 * §3.4.5 says a subscriber MUST NOT refuse or discard an event because the
 * rate is outside a range it can use. A producer sending 9000 has a bug and
 * the conformance suite reports it as L1-ENV-009, but discarding the event
 * over it would cost the user the text, and for a confirmation that means
 * losing the question. The same reasoning covers cognitive_load: a value from
 * a newer version is ignored, not a reason to go quiet.
 *
 * So an unusable hint is ignored by whatever consumes it and the event still
 * reaches the user.
 */

/** What parsePayload returns: the object, or why there is not one. */
export type ParseResult =
    | { ok: true; value: Record<string, unknown> }
    | { ok: false; reason: string };

/**
 * Parse one SSE data payload.
 *
 * A payload past the size limit is refused without being parsed. Anything that
 * does not parse, or that parses to something other than an object, comes back
 * as a reason rather than as a thrown error, so a caller can report it to the
 * host application without having to tell a parse failure apart from a bug in
 * its own handler.
 */
export function parsePayload(raw: string): ParseResult {
    if (raw.length > MAX_EVENT_CHARS) {
        return {
            ok: false,
            reason: `payload is ${raw.length} characters, the limit is ${MAX_EVENT_CHARS}`,
        };
    }
    let parsed: unknown;
    try {
        parsed = JSON.parse(raw);
    } catch {
        return { ok: false, reason: "payload is not valid JSON" };
    }
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
        return { ok: false, reason: "payload is not a JSON object" };
    }
    return { ok: true, value: parsed as Record<string, unknown> };
}

/**
 * Decide whether an event is safe to act on.
 *
 * Returns null when it is, and a short reason when it is not. The reason is
 * for a log or a debug display, so it names what is wrong without quoting the
 * value, which can carry anything.
 *
 * This is a structural check, not schema validation. It answers the question
 * the subscriber has to answer before rendering: is this an AAEP event of a
 * type I know, does it carry the fields the envelope requires, and if it is
 * asking the user a question, does it carry everything needed to ask it and
 * send the answer back.
 */
export function checkEvent(event: unknown): string | null {
    if (typeof event !== "object" || event === null || Array.isArray(event)) {
        return "not a JSON object";
    }
    const record = event as Record<string, unknown>;

    const shape = jsonDepthAndWidth(record);
    if (shape.depth > MAX_JSON_DEPTH) {
        return `nested ${shape.depth} deep, the limit is ${MAX_JSON_DEPTH}`;
    }
    if (shape.width > MAX_JSON_WIDTH) {
        return `has a container of ${shape.width} members, the limit is ${MAX_JSON_WIDTH}`;
    }

    const eventType = record.type;
    if (typeof eventType !== "string") {
        return "no type, or a type that is not a string";
    }
    if (!eventType.startsWith("aaep:")) {
        return "type is not in the aaep: namespace";
    }

    const missing = REQUIRED_ENVELOPE_FIELDS.filter((f) => !(f in record));
    if (missing.length > 0) {
        return `missing required envelope ${plural("field", missing)}: ${missing.join(", ")}`;
    }

    for (const field of ["event_id", "session_id", "timestamp"] as const) {
        if (!isNonEmptyString(record[field])) {
            return `${field} is not a non-empty string`;
        }
    }
    if (typeof record.producer !== "object" || record.producer === null) {
        return "producer is not an object";
    }

    if ("sequence_number" in record && !isInteger(record.sequence_number)) {
        return "sequence_number is not an integer";
    }

    if (eventType === "aaep:agent.awaiting.confirmation") {
        return checkConfirmation(record);
    }
    if (eventType === "aaep:agent.awaiting.clarification") {
        return checkClarification(record);
    }
    return null;
}

/**
 * The extra checks a confirmation has to pass.
 *
 * A confirmation reaches an assertive live region and asks somebody to approve
 * an action, and their answer decides whether an irreversible thing happens.
 * An event that cannot carry that answer back, or that does not say what is
 * being approved, is not a question: rendering it as one asks the user to
 * decide about something nobody can describe.
 */
function checkConfirmation(record: Record<string, unknown>): string | null {
    const missing = REQUIRED_CONFIRMATION_FIELDS.filter((f) => !(f in record));
    if (missing.length > 0) {
        return `confirmation missing ${plural("field", missing)}: ${missing.join(", ")}`;
    }

    for (const field of ["action", "consequence"] as const) {
        const value = record[field];
        if (typeof value !== "string" || value.trim().length === 0) {
            return `confirmation ${field} is not a non-empty string`;
        }
    }

    if (typeof record.reply_token !== "string"
        || !REPLY_TOKEN_PATTERN.test(record.reply_token)) {
        return "confirmation reply_token is not shaped like a reply token";
    }

    const timeout = record.timeout_seconds;
    if (!isInteger(timeout)) {
        return "confirmation timeout_seconds is not an integer";
    }
    if (timeout < 1 || timeout > 86400) {
        return `confirmation timeout_seconds is ${timeout}, outside 1 to 86400`;
    }

    if (record.default_decision !== "accept" && record.default_decision !== "reject") {
        return "confirmation default_decision is neither accept nor reject";
    }

    if ("risk_level" in record
        && !["low", "medium", "high", "unclassified"].includes(
            record.risk_level as string)) {
        return "confirmation risk_level is not a value this subscriber knows";
    }
    if ("irreversible" in record && typeof record.irreversible !== "boolean") {
        return "confirmation irreversible is not a boolean";
    }

    return null;
}

/** The extra checks a clarification has to pass. */
function checkClarification(record: Record<string, unknown>): string | null {
    const missing = REQUIRED_CLARIFICATION_FIELDS.filter((f) => !(f in record));
    if (missing.length > 0) {
        return `clarification missing ${plural("field", missing)}: ${missing.join(", ")}`;
    }

    const question = record.question;
    if (typeof question !== "string" || question.trim().length === 0) {
        return "clarification question is not a non-empty string";
    }

    if (typeof record.reply_token !== "string"
        || !REPLY_TOKEN_PATTERN.test(record.reply_token)) {
        return "clarification reply_token is not shaped like a reply token";
    }

    const timeout = record.timeout_seconds;
    if (!isInteger(timeout)) {
        return "clarification timeout_seconds is not an integer";
    }
    if (timeout < 1 || timeout > 86400) {
        return `clarification timeout_seconds is ${timeout}, outside 1 to 86400`;
    }

    const kinds = record.accepted_response_kinds;
    if (kinds !== undefined) {
        if (!Array.isArray(kinds) || kinds.length === 0) {
            return "clarification accepted_response_kinds is not a non-empty list";
        }
        const unknown = kinds.filter(
            (k) => typeof k !== "string" || !ACCEPTED_RESPONSE_KINDS.has(k));
        if (unknown.length > 0) {
            // Counted rather than quoted: the value came from the producer.
            return `clarification lists ${unknown.length} response `
                + `${plural("kind", unknown)} this subscriber does not know`;
        }
    }

    const choices = record.choices;
    if (choices !== undefined) {
        if (!Array.isArray(choices)) {
            return "clarification choices is not a list";
        }
        if (choices.length > MAX_JSON_WIDTH) {
            return `clarification offers ${choices.length} choices`;
        }
        for (const choice of choices) {
            if (typeof choice !== "object" || choice === null || Array.isArray(choice)) {
                return "a clarification choice is not an object";
            }
            const entry = choice as Record<string, unknown>;
            for (const field of ["value", "label"] as const) {
                if (!isNonEmptyString(entry[field])) {
                    return `a clarification choice has no ${field}`;
                }
            }
        }
    }

    // A producer that says it will take a multiple choice and then offers none
    // leaves the subscriber with a question it cannot present.
    if (Array.isArray(kinds) && kinds.includes("multiple_choice")
        && (!Array.isArray(choices) || choices.length === 0)) {
        return "clarification accepts a multiple choice but offers no choices";
    }

    return null;
}
