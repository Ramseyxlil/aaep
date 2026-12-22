// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
/**
 * AAEPEmitter: TypeScript port of the python-minimal emitter.
 *
 * Same architecture as Python: one method per AAEP event type, transport
 * via a configurable sendEvent callback, Promise-based confirmation flow.
 * The safety machinery (irreversible+high MUST default reject, secret
 * redaction, critical urgency on errored events) matches the Python emitter
 * one-for-one.
 *
 * This module has zero runtime dependencies beyond Node.js stdlib. The
 * `crypto` module is used for ID generation; everything else is built-in
 * language features.
 */

import { randomBytes, timingSafeEqual } from "node:crypto";
import type {
    AAEPEvent,

    Decision,
    ErrorCategory,
    Producer,
    RiskLevel,
    ToolStatus,
} from "./types.js";
import {
    AAEP_CONTEXT_URL,
    AAEP_VERSION,
} from "./types.js";


// === ID generation ===

const ID_PREFIX_PATTERN = /^[a-z]+$/;

/**
 * Random bytes behind a reply token.
 *
 * An event id only has to be unique. A reply token is the thing standing
 * between a high-risk irreversible tool call and its execution, so it has to
 * be unguessable as well, and it is issued with twice the entropy of an id.
 *
 * Kept in step with REPLY_TOKEN_BYTES in emitter.py.
 */
const REPLY_TOKEN_BYTES = 16;

export function makeId(prefix: string): string {
    if (!ID_PREFIX_PATTERN.test(prefix)) {
        throw new Error(
            `ID prefix must be lowercase letters only, got ${JSON.stringify(prefix)}`,
        );
    }
    const bytes = prefix === "rpl" ? REPLY_TOKEN_BYTES: 8;
    return `${prefix}_${randomBytes(bytes).toString("hex")}`;
}

/**
 * Compare two tokens without letting the time taken say how much matched.
 *
 * timingSafeEqual throws when the lengths differ, which is itself a length
 * oracle, so both sides are hashed to a fixed width first. The lengths of
 * these tokens are not secret, but the comparison should not depend on the
 * content either.
 */
function tokensMatch(a: string, b: string): boolean {
    if (typeof a !== "string" || typeof b !== "string") return false;
    const left = Buffer.from(a, "utf8");
    const right = Buffer.from(b, "utf8");
    if (left.length !== right.length) {
        // Still compare, so the refusal costs the same as a mismatch.
        timingSafeEqual(left, left);
        return false;
    }
    return timingSafeEqual(left, right);
}

/**
 * One outstanding confirmation or clarification, and what answers it.
 *
 * A reply token is only meaningful alongside what it was issued for. Holding
 * the session, the event and the deadline next to the token is what lets
 * submitReply refuse a reply that names the wrong session, arrives after the
 * window the producer advertised, or is the second reply to a question that
 * has already been answered.
 *
 * Kept in step with PendingReply in emitter.py.
 */
interface PendingReply {
    /** The session the confirmation was raised in. */
    sessionId: string;
    /** The event that carried the token, so a reply can be traced to it. */
    eventId: string;
    /** Deadline in milliseconds since the epoch, from Date.now(). */
    expiresAt: number;
    /** Set once a decision arrives. First writer wins. */
    decision: string | null;
    /** Resolves the promise waitForDecision is awaiting. */
    resolve: (decision: string) => void;
    /** Rejects it, when the window closes with no answer. */
    reject: (reason: Error) => void;
    /** The promise itself, so waitForDecision can be called more than once. */
    promise: Promise<string>;
}


// === RFC 3339 timestamp ===

export function nowIso(): string {
    const now = new Date();
    const ms = String(now.getUTCMilliseconds()).padStart(3, "0");
    return now.toISOString().replace(/\.\d{3}Z$/, `.${ms}Z`);
}


// === Error classification ===

export function classifyErrorCategory(error: unknown): ErrorCategory {
    if (!(error instanceof Error)) {
        return "unknown";
    }
    const name = error.name;
    if (name === "TimeoutError" || name === "AbortError") return "timeout";
    if (name === "TypeError" || name === "RangeError") return "invalid_input";
    if (error.message.toLowerCase().includes("network")) return "network";
    if (error.message.toLowerCase().includes("permission")) return "authorization";
    return "unknown";
}


// === Risk classification ===

const HIGH_RISK_PATTERNS = [
    "send_email", "transfer_funds", "delete_record", "delete_file",
    "publish_post", "make_payment", "execute_trade", "send_sms",
];

/**
 * What an unclassified tool is treated as. These are deliberately the most
 * restrictive values the protocol has: a tool call nobody has classified gets
 * the same treatment as one known to be dangerous, so the confirmation
 * safeguard applies by default rather than only when someone remembered to
 * annotate the tool.
 */
export const UNCLASSIFIED_RISK_LEVEL: RiskLevel = "high";
export const UNCLASSIFIED_IRREVERSIBLE = true;

/** True if the name heuristic recognises this tool. */
export function isClassified(toolName: string): boolean {
    const lower = toolName.toLowerCase();
    return HIGH_RISK_PATTERNS.some((pattern) => lower.includes(pattern));
}

/**
 * Classify a tool's risk level and reversibility from its name.
 *
 * Unclassified tools fail closed. When the name matches nothing this returns
 * high and irreversible rather than low and reversible. A tool nobody has
 * classified is not known to be safe, it is only unexamined, and treating it
 * as low risk means the confirmation safeguard never sees the one call that
 * most needed it.
 *
 * Pass `{ allowUnclassified: true }` to restore the old permissive default.
 * Every such call warns, because the option disables a safety control.
 */
export function classifyRisk(
    toolName: string,
    opts: { allowUnclassified?: boolean } = {},
): {
    riskLevel: RiskLevel;
    irreversible: boolean;
} {
    const lower = toolName.toLowerCase();
    for (const pattern of HIGH_RISK_PATTERNS) {
        if (lower.includes(pattern)) {
            return { riskLevel: "high", irreversible: true };
        }
    }

    if (opts.allowUnclassified) {
        console.warn(
            `[aaep] Tool "${toolName}" has no risk classification and `
            + `allowUnclassified is set, so it is being treated as low risk and `
            + `reversible. The AAEP confirmation safeguard will not apply to this `
            + `call. Classify the tool to remove this warning.`,
        );
        return { riskLevel: "low", irreversible: false };
    }

    console.warn(
        `[aaep] Tool "${toolName}" has no risk classification, so it is being `
        + `treated as high risk and irreversible and will require confirmation. `
        + `Classify the tool to give it an accurate risk level.`,
    );
    return {
        riskLevel: UNCLASSIFIED_RISK_LEVEL,
        irreversible: UNCLASSIFIED_IRREVERSIBLE,
    };
}


// === Safe args summary (redacts secrets) ===

// Field names whose values are never shown. Matched as substrings against the
// lower-cased name, so "api_key", "X-Auth-Token" and "db_password" all match.
//
// The list is deliberately broad. "key" also matches "keyword" and "monkey",
// which over-redacts, and that is the direction to err in: a redacted keyword
// is a small annoyance, a leaked key is somebody's bank account. The summary
// exists so a screen reader can say what a tool is about to do, not to carry
// the arguments themselves.
//
// Kept in step with SECRET_FIELD_SUBSTRINGS in the Python emitter.
export const SECRET_FIELD_PATTERNS = [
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
];

/** How deep to walk into nested arguments before giving up and saying so. */
export const MAX_ARGS_DEPTH = 4;

/**
 * Rendered in place of anything past MAX_ARGS_DEPTH. Never the value itself:
 * the whole point of the bound is that it is the level at which the
 * secret-name check stops running, so it has to be where showing stops too.
 */
const TRUNCATED = "[truncated]";

const REDACTED = "[redacted]";

// Secrets that travel inside a string rather than under a telling field name.
// A URL with ?token=... or an Authorization header value carries its secret in
// the value, where no field-name check can see it.
const VALUE_PATTERNS: Array<[RegExp, string]> = [
    // Authorization header values: "Bearer eyJ...", "Basic dXNlcjpwYXNz".
    [/\b(Bearer|Basic|Token|Digest)\s+[\w\-._~+/=]{8,}/gi, `$1 ${REDACTED}`],
    // Query string and form parameters. The name is matched loosely for the
    // same reason as the field list above.
    [
        /\b([\w.\-]*(?:password|passwd|pwd|secret|token|key|auth|credential)[\w.\-]*)=([^&\s"']+)/gi,
        `$1=${REDACTED}`,
    ],
    // Credentials in a URL: https://user:password@host
    [/:\/\/([^:/?#\s]+):([^@/?#\s]+)@/g, `://$1:${REDACTED}@`],
    // PEM private key blocks.
    [
        /-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(-----END [A-Z ]*PRIVATE KEY-----|$)/g,
        REDACTED,
    ],
    // Vendor key shapes, which are recognisable on sight and worth catching
    // even under an innocent field name.
    [/\bAKIA[0-9A-Z]{16}\b/g, REDACTED],             // AWS
    [/\bASIA[0-9A-Z]{16}\b/g, REDACTED],             // AWS, temporary
    [/\bgh[pousr]_[A-Za-z0-9]{16,}/g, REDACTED],      // GitHub
    [/\bgithub_pat_[A-Za-z0-9_]{20,}/g, REDACTED],    // GitHub, fine-grained
    [/\bxox[abprs]-[A-Za-z0-9-]{10,}/g, REDACTED],    // Slack
    [/\b[rs]k_(?:live|test)_[A-Za-z0-9]{10,}/g, REDACTED], // Stripe
    [/\bAIza[0-9A-Za-z\-_]{35}\b/g, REDACTED],       // Google
    [/\bsk-(?:ant-)?[A-Za-z0-9\-_]{20,}/g, REDACTED], // sk- style
    [/\bglpat-[A-Za-z0-9\-_]{15,}/g, REDACTED],       // GitLab
    // JSON Web Tokens. Three base64url segments, which is distinctive enough
    // not to catch ordinary text.
    [/\beyJ[A-Za-z0-9\-_]{8,}\.[A-Za-z0-9\-_]{8,}\.[A-Za-z0-9\-_]*/g, REDACTED],
];

function isSecretName(name: string): boolean {
    const lower = name.toLowerCase();
    return SECRET_FIELD_PATTERNS.some((p) => lower.includes(p));
}

/**
 * Remove recognisable secrets from a string value.
 *
 * Catches what a field-name check cannot: a token in a query string, an
 * Authorization header value, a vendor key under an innocent field name.
 */
export function redactSecretPatterns(text: string): string {
    let out = text;
    for (const [pattern, replacement] of VALUE_PATTERNS) {
        out = out.replace(pattern, replacement);
    }
    return out;
}

/**
 * Render one argument value with secrets removed, recursing into containers.
 *
 * depth is how many levels down this value sits. Past MAX_ARGS_DEPTH nothing
 * is rendered at all, because that is the level at which the secret-name check
 * stops running and an unchecked value must not be shown.
 */
function summarizeValue(value: unknown, depth: number): string {
    if (depth > MAX_ARGS_DEPTH) {
        return TRUNCATED;
    }

    if (typeof value === "string") {
        return redactSecretPatterns(value);
    }

    if (Array.isArray(value)) {
        return "[" + value.map((item) => summarizeValue(item, depth + 1)).join(", ") + "]";
    }

    if (value instanceof Set) {
        return "[" + [...value].map((item) => summarizeValue(item, depth + 1)).join(", ") + "]";
    }

    if (value instanceof Map) {
        const parts = [...value.entries()].map(([k, v]) =>
            isSecretName(String(k))
                ? `${String(k)}=${REDACTED}`
                : `${String(k)}=${summarizeValue(v, depth + 1)}`,
        );
        return "{" + parts.join(", ") + "}";
    }

    if (value !== null && typeof value === "object") {
        const parts = Object.entries(value as Record<string, unknown>).map(([k, v]) =>
            isSecretName(k) ? `${k}=${REDACTED}` : `${k}=${summarizeValue(v, depth + 1)}`,
        );
        return "{" + parts.join(", ") + "}";
    }

    return redactSecretPatterns(String(value));
}

/**
 * Produce a safe summary of tool arguments, redacting secret-looking values.
 *
 * A value is withheld when its field name says it is a secret, at any depth,
 * or when the value itself looks like a credential. Objects, arrays, Maps and
 * Sets are walked to MAX_ARGS_DEPTH; anything deeper renders as [truncated].
 *
 * The summary is written into args_summary on tool events and into the action
 * text of agent.awaiting.confirmation, both of which go to every subscriber
 * and are routinely captured to disk, so Chapter 10 of the specification
 * requires that no secret reaches it.
 */
export function safeArgsSummary(
    args: Record<string, unknown> | unknown,
    maxChars = 1000,
): string {
    if (args === null || typeof args !== "object" || Array.isArray(args)) {
        // Adapters pass through whatever their framework gave them, which is
        // not always an object. Summarising it beats throwing inside an event
        // emitter.
        return summarizeValue(args, 1).slice(0, maxChars);
    }

    const parts: string[] = [];
    for (const [k, v] of Object.entries(args as Record<string, unknown>)) {
        if (isSecretName(k)) {
            parts.push(`${k}=${REDACTED}`);
            continue;
        }
        let vStr = summarizeValue(v, 1);
        if (vStr.length > 80) {
            // Truncating after redaction, never before: cutting first could
            // leave the front half of a secret behind.
            vStr = vStr.slice(0, 77) + "...";
        }
        parts.push(`${k}=${vStr}`);
    }
    return parts.join(", ").slice(0, maxChars);
}


// === Emitter options ===

export interface AAEPEmitterOptions {
    sendEvent: (event: AAEPEvent) => void | Promise<void>;
    agentId?: string;
    agentVersion?: string;
    agentName?: string;
    model?: string;
}


// === The emitter ===

export class AAEPEmitter {
    private readonly sendEvent: (event: AAEPEvent) => void | Promise<void>;
    private readonly producerInfo: Producer;
    private readonly sequenceNumbers: Map<string, number> = new Map();
    private readonly pending: Map<string, PendingReply> = new Map();

    constructor(options: AAEPEmitterOptions) {
        this.sendEvent = options.sendEvent;
        this.producerInfo = {
            agent_id: options.agentId ?? "aaep-typescript-producer",
            agent_version: options.agentVersion ?? "1.0.0",
            agent_name: options.agentName ?? "AAEP TypeScript Producer",
            ...(options.model ? { model: options.model }: {}),
        };
    }

    /** Read-only view of the producer info (for tests). */
    get producer(): Readonly<Producer> {
        return this.producerInfo;
    }

    // === Session lifecycle ===

    startSession(opts: {
        summaryNormal: string;
        requestText?: string;
        requestedBy?: string;
        expectedDurationMs?: number;
        toolsAvailable?: string[];
    }): string {
        const sessionId = makeId("sess");
        this.emit({
            "@context": AAEP_CONTEXT_URL,
            aaep_version: AAEP_VERSION,
            type: "aaep:agent.session.started",
            event_id: makeId("evt"),
            session_id: sessionId,
            sequence_number: this.nextSeq(sessionId),
            timestamp: nowIso(),
            producer: { ...this.producerInfo },
            urgency: "normal",
            summary_normal: opts.summaryNormal,
            ...(opts.requestText && { request_text: opts.requestText }),
            ...(opts.requestedBy && { requested_by: opts.requestedBy }),
            ...(opts.expectedDurationMs && { expected_duration_ms: opts.expectedDurationMs }),
            ...(opts.toolsAvailable && { tools_available: opts.toolsAvailable }),
        });
        return sessionId;
    }

    completeSession(opts: {
        sessionId: string;
        summaryNormal: string;
        durationMs?: number;
        toolInvocationsCount?: number;
    }): void {
        this.emit({
            "@context": AAEP_CONTEXT_URL,
            type: "aaep:agent.session.completed",
            event_id: makeId("evt"),
            session_id: opts.sessionId,
            sequence_number: this.nextSeq(opts.sessionId),
            timestamp: nowIso(),
            producer: { ...this.producerInfo },
            urgency: "normal",
            summary_normal: opts.summaryNormal,
            ...(opts.durationMs !== undefined && { duration_ms: opts.durationMs }),
            ...(opts.toolInvocationsCount !== undefined && {
                tool_invocations_count: opts.toolInvocationsCount,
            }),
        });
    }

    errorSession(opts: {
        sessionId: string;
        errorCategory: ErrorCategory;
        summaryNormal: string;
        errorMessage?: string;
        recoverable?: boolean;
        remediationHint?: string;
    }): void {
        this.emit({
            "@context": AAEP_CONTEXT_URL,
            type: "aaep:agent.session.errored",
            event_id: makeId("evt"),
            session_id: opts.sessionId,
            sequence_number: this.nextSeq(opts.sessionId),
            timestamp: nowIso(),
            producer: { ...this.producerInfo },
            urgency: "critical",  // MUST per Chapter 4 §4.1.3
            error_category: opts.errorCategory,
            summary_normal: opts.summaryNormal,
            ...(opts.errorMessage && { error_message: opts.errorMessage }),
            ...(opts.recoverable !== undefined && { recoverable: opts.recoverable }),
            ...(opts.remediationHint && { remediation_hint: opts.remediationHint }),
        });
    }

    cancelledSession(opts: {
        sessionId: string;
        cancelledBy?: "user" | "system" | "timeout" | "policy";
        summaryNormal?: string;
    }): void {
        this.emit({
            "@context": AAEP_CONTEXT_URL,
            type: "aaep:agent.session.cancelled",
            event_id: makeId("evt"),
            session_id: opts.sessionId,
            sequence_number: this.nextSeq(opts.sessionId),
            timestamp: nowIso(),
            producer: { ...this.producerInfo },
            urgency: "normal",
            cancelled_by: opts.cancelledBy ?? "system",
            summary_normal: opts.summaryNormal ?? "Session cancelled.",
        });
    }

    // === State change ===

    stateChanged(opts: {
        sessionId: string;
        fromState: string;
        toState: string;
        summaryNormal: string;
    }): void {
        this.emit({
            "@context": AAEP_CONTEXT_URL,
            type: "aaep:agent.state.changed",
            event_id: makeId("evt"),
            session_id: opts.sessionId,
            sequence_number: this.nextSeq(opts.sessionId),
            timestamp: nowIso(),
            producer: { ...this.producerInfo },
            urgency: "normal",
            from_state: opts.fromState,
            to_state: opts.toState,
            summary_normal: opts.summaryNormal,
        });
    }

    // === Tool invocation ===

    toolInvoked(opts: {
        sessionId: string;
        tool: string;
        toolCallId: string;
        argsSummary: string;
        riskLevel?: RiskLevel;
        irreversible?: boolean;
        summaryNormal?: string;
    }): void {
        this.emit({
            "@context": AAEP_CONTEXT_URL,
            type: "aaep:agent.tool.invoked",
            event_id: makeId("evt"),
            session_id: opts.sessionId,
            sequence_number: this.nextSeq(opts.sessionId),
            timestamp: nowIso(),
            producer: { ...this.producerInfo },
            urgency: "normal",
            tool: opts.tool,
            tool_call_id: opts.toolCallId,
            args_summary: opts.argsSummary,
            // Omitting riskLevel means the caller did not classify the tool,
            // which is not the same as classifying it as safe. Fail closed.
            risk_level: opts.riskLevel ?? UNCLASSIFIED_RISK_LEVEL,
            irreversible: opts.irreversible ?? UNCLASSIFIED_IRREVERSIBLE,
            summary_normal: opts.summaryNormal ?? `Calling ${opts.tool}.`,
        });
    }

    toolCompleted(opts: {
        sessionId: string;
        tool: string;
        toolCallId: string;
        status: ToolStatus;
        summaryNormal?: string;
        errorMessage?: string;
    }): void {
        if (!["success", "error", "timeout"].includes(opts.status)) {
            throw new Error(
                `status must be success/error/timeout, got ${JSON.stringify(opts.status)}`,
            );
        }
        this.emit({
            "@context": AAEP_CONTEXT_URL,
            type: "aaep:agent.tool.completed",
            event_id: makeId("evt"),
            session_id: opts.sessionId,
            sequence_number: this.nextSeq(opts.sessionId),
            timestamp: nowIso(),
            producer: { ...this.producerInfo },
            urgency: "normal",
            tool: opts.tool,
            tool_call_id: opts.toolCallId,
            status: opts.status,
            summary_normal: opts.summaryNormal ?? "",
            ...(opts.errorMessage && { error_message: opts.errorMessage }),
        });
    }

    // === Streaming output ===

    outputStreaming(opts: {
        sessionId: string;
        outputId: string;
        chunk: string;
        position: number;
        complete: boolean;
        coalesceHint?: "none" | "word" | "sentence" | "paragraph" | "completion";
        language?: string;
    }): void {
        this.emit({
            "@context": AAEP_CONTEXT_URL,
            type: "aaep:agent.output.streaming",
            event_id: makeId("evt"),
            session_id: opts.sessionId,
            sequence_number: this.nextSeq(opts.sessionId),
            timestamp: nowIso(),
            producer: { ...this.producerInfo },
            urgency: "normal",
            summary_normal: "",
            chunk: opts.chunk,
            position: opts.position,
            complete: opts.complete,
            coalesce_hint: opts.coalesceHint ?? "none",
            output_id: opts.outputId,
            ...(opts.language && { language: opts.language }),
        });
    }

    // === Confirmation flow ===

    awaitConfirmation(opts: {
        sessionId: string;
        action: string;
        consequence: string;
        timeoutSeconds?: number;
        defaultDecision?: Decision;
        riskLevel?: RiskLevel;
        irreversible?: boolean;
        summaryNormal?: string;
    }): string {
        // An unclassified confirmation is the most dangerous kind to get
        // wrong, so an omitted riskLevel fails closed here too.
        const riskLevel = opts.riskLevel ?? UNCLASSIFIED_RISK_LEVEL;
        const irreversible = opts.irreversible ?? UNCLASSIFIED_IRREVERSIBLE;
        const defaultDecision = opts.defaultDecision ?? "reject";

        // Runtime safety enforcement (mirrors Python emitter)
        if (
            irreversible
            && (riskLevel === "high" || riskLevel === "medium")
            && defaultDecision !== "reject"
        ) {
            throw new Error(
                `Irreversible ${riskLevel}-risk confirmations MUST have `
                + `default_decision='reject' (got '${defaultDecision}'). `
                + `This is enforced both by the schema and at runtime.`,
            );
        }

        const replyToken = makeId("rpl");
        const timeoutSeconds = opts.timeoutSeconds ?? 300;
        const eventId = makeId("evt");
        this.registerPending(replyToken, {
            sessionId: opts.sessionId,
            eventId,
            timeoutSeconds,
        });

        this.emit({
            "@context": AAEP_CONTEXT_URL,
            type: "aaep:agent.awaiting.confirmation",
            event_id: eventId,
            session_id: opts.sessionId,
            sequence_number: this.nextSeq(opts.sessionId),
            timestamp: nowIso(),
            producer: { ...this.producerInfo },
            urgency: "critical",  // MUST per Chapter 4 §4.4.1
            action: opts.action,
            consequence: opts.consequence,
            reply_token: replyToken,
            timeout_seconds: timeoutSeconds,
            default_decision: defaultDecision,
            risk_level: riskLevel,
            irreversible: irreversible,
            summary_normal: opts.summaryNormal ?? `Confirm: ${opts.action}`,
        });

        return replyToken;
    }

    /** Tokens with an open window and no answer yet. For tests and transports. */
    pendingReplyTokens(): string[] {
        this.expirePending();
        return [...this.pending.keys()];
    }

    /** The session a token was issued in, or undefined if it is not current. */
    pendingReplySession(replyToken: string): string | undefined {
        this.expirePending();
        return this.lookupPending(replyToken)?.[1].sessionId;
    }

    private registerPending(
        replyToken: string,
        opts: { sessionId: string; eventId: string; timeoutSeconds: number },
    ): void {
        this.expirePending();
        let resolve!: (decision: string) => void;
        let reject!: (reason: Error) => void;
        const promise = new Promise<string>((res, rej) => {
            resolve = res;
            reject = rej;
        });
        // Nothing awaits this promise until waitForDecision is called, and an
        // unhandled rejection would take the process down in the meantime.
        promise.catch(() => undefined);
        this.pending.set(replyToken, {
            sessionId: opts.sessionId,
            eventId: opts.eventId,
            expiresAt: Date.now() + opts.timeoutSeconds * 1000,
            decision: null,
            resolve,
            reject,
            promise,
        });
    }

    /** Drop every token whose advertised window has closed. */
    private expirePending(): void {
        const now = Date.now();
        for (const [token, record] of [...this.pending]) {
            if (record.expiresAt <= now && record.decision === null) {
                this.pending.delete(token);
                record.reject(new Error(
                    "The confirmation window closed with no reply; the "
                    + "default decision applies.",
                ));
            }
        }
    }

    /**
     * Find the record for a token, comparing in constant time.
     *
     * A Map lookup would be faster. It also compares the caller's string
     * against stored keys in a way whose timing depends on how much of the
     * token matched, and this token is the thing standing between a high-risk
     * irreversible call and its execution.
     */
    private lookupPending(replyToken: string): [string, PendingReply] | undefined {
        if (typeof replyToken !== "string" || replyToken.length === 0) {
            return undefined;
        }
        for (const [known, record] of this.pending) {
            if (tokensMatch(known, replyToken)) {
                return [known, record];
            }
        }
        return undefined;
    }

    /**
     * Record a decision against an outstanding reply token.
     *
     * Returns true when the decision was accepted and false when it was not,
     * so a transport can answer the subscriber honestly rather than always
     * reporting success.
     *
     * A reply is refused when the token is unknown, when its window has
     * closed, when it has already been answered, or when sessionId is given
     * and names a different session from the one the confirmation was raised
     * in. The first accepted reply wins.
     *
     * Kept in step with submit_reply in emitter.py.
     */
    submitReply(replyToken: string, decision: string, sessionId?: string): boolean {
        this.expirePending();
        const found = this.lookupPending(replyToken);
        if (found === undefined) {
            console.warn("Reply refused: unknown or expired reply token.");
            return false;
        }
        const [, record] = found;

        if (sessionId !== undefined && !tokensMatch(record.sessionId, sessionId)) {
            console.warn(
                "Reply refused: the reply names a different session from the "
                + "confirmation it claims to answer.",
            );
            return false;
        }

        if (record.decision !== null) {
            console.warn("Reply refused: this confirmation has already been answered.");
            return false;
        }

        record.decision = decision;
        record.resolve(decision);
        return true;
    }

    async waitForDecision(replyToken: string): Promise<string> {
        this.expirePending();
        const found = this.lookupPending(replyToken);
        if (found === undefined) {
            throw new Error("Unknown or expired reply_token.");
        }
        const [token, record] = found;
        try {
            return await record.promise;
        } finally {
            // Single use. The token is spent whether the answer arrived or the
            // window closed, so a replay of the same token finds nothing.
            this.pending.delete(token);
        }
    }

    // === Internals ===

    private nextSeq(sessionId: string): number {
        const seq = this.sequenceNumbers.get(sessionId) ?? 0;
        this.sequenceNumbers.set(sessionId, seq + 1);
        return seq;
    }

    private emit(event: AAEPEvent): void {
        const result = this.sendEvent(event);
        if (result instanceof Promise) {
            // Fire-and-forget async sender; errors are swallowed
            result.catch((err) => {
                // In production, route this to your logger
                console.error("[AAEPEmitter] sendEvent failed:", err);
            });
        }
    }
}
