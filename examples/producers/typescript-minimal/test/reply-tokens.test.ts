// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
/**
 * Tests for the reply token lifecycle.
 *
 * A reply token is the thing standing between a high-risk irreversible tool
 * call and its execution. These tests cover what the token has to guarantee:
 * that it cannot be guessed, that it answers one question once, that it stops
 * working when the window the producer advertised has closed, and that it
 * cannot be used to answer a question raised in a different session.
 *
 * Kept in step with tests/test_http_safety.py in the Python minimal producer.
 */

import { describe, it, expect, vi, afterEach } from "vitest";
import { AAEPEmitter, makeId } from "../src/emitter.js";
import type { AAEPEvent } from "../src/types.js";


function buildEmitter(): { emitter: AAEPEmitter; events: AAEPEvent[] } {
    const events: AAEPEvent[] = [];
    const emitter = new AAEPEmitter({
        sendEvent: (event) => { events.push(event); },
        agentId: "test-agent",
        agentName: "Test Agent",
    });
    return { emitter, events };
}

function raiseConfirmation(
    emitter: AAEPEmitter,
    sessionId: string,
    timeoutSeconds = 300,
): string {
    return emitter.awaitConfirmation({
        sessionId,
        action: "Delete the production database",
        consequence: "Every row is gone and there is no undo.",
        riskLevel: "high",
        irreversible: true,
        timeoutSeconds,
    });
}

afterEach(() => {
    vi.useRealTimers();
});


describe("token entropy", () => {

    it("issues a reply token wider than an ordinary id", () => {
        // An event id only has to be unique. A reply token has to be
        // unguessable: 8 bytes is 16 hex characters, 16 bytes is 32.
        const token = makeId("rpl");
        const eventId = makeId("evt");
        expect(token.slice("rpl_".length)).toHaveLength(32);
        expect(eventId.slice("evt_".length)).toHaveLength(16);
    });

    it("never issues the same token twice", () => {
        const seen = new Set<string>();
        for (let i = 0; i < 2000; i += 1) {
            seen.add(makeId("rpl"));
        }
        expect(seen.size).toBe(2000);
    });

    it("uses the full hex alphabet, so the token is not a counter", () => {
        const body = Array.from({ length: 200 }, () => makeId("rpl"))
            .map((t) => t.slice("rpl_".length))
            .join("");
        expect(new Set(body).size).toBe(16);
    });
});


describe("answering a confirmation", () => {

    it("accepts the first reply and resolves the waiter", async () => {
        const { emitter } = buildEmitter();
        const sessionId = emitter.startSession({ summaryNormal: "Test" });
        const token = raiseConfirmation(emitter, sessionId);

        const waiting = emitter.waitForDecision(token);
        expect(emitter.submitReply(token, "reject")).toBe(true);
        await expect(waiting).resolves.toBe("reject");
    });

    it("refuses a second reply to a question already answered", () => {
        const { emitter } = buildEmitter();
        const sessionId = emitter.startSession({ summaryNormal: "Test" });
        const token = raiseConfirmation(emitter, sessionId);

        expect(emitter.submitReply(token, "reject")).toBe(true);
        // Somebody who captured the first reply cannot turn a refusal into an
        // approval by sending it again.
        expect(emitter.submitReply(token, "accept")).toBe(false);
    });

    it("refuses a token it never issued", () => {
        const { emitter } = buildEmitter();
        emitter.startSession({ summaryNormal: "Test" });
        expect(emitter.submitReply("rpl_" + "0".repeat(32), "accept")).toBe(false);
    });

    it("refuses an empty token", () => {
        const { emitter } = buildEmitter();
        emitter.startSession({ summaryNormal: "Test" });
        expect(emitter.submitReply("", "accept")).toBe(false);
    });

    it("refuses a token that is a prefix of a real one", () => {
        const { emitter } = buildEmitter();
        const sessionId = emitter.startSession({ summaryNormal: "Test" });
        const token = raiseConfirmation(emitter, sessionId);
        expect(emitter.submitReply(token.slice(0, -1), "accept")).toBe(false);
    });

    it("spends the token once the waiter has its answer", async () => {
        const { emitter } = buildEmitter();
        const sessionId = emitter.startSession({ summaryNormal: "Test" });
        const token = raiseConfirmation(emitter, sessionId);

        const waiting = emitter.waitForDecision(token);
        emitter.submitReply(token, "accept");
        await waiting;

        expect(emitter.pendingReplyTokens()).not.toContain(token);
        expect(emitter.submitReply(token, "accept")).toBe(false);
    });
});


describe("session binding", () => {

    it("refuses a reply that names a different session", () => {
        const { emitter } = buildEmitter();
        const first = emitter.startSession({ summaryNormal: "First" });
        const second = emitter.startSession({ summaryNormal: "Second" });
        const token = raiseConfirmation(emitter, first);

        // The token was issued in `first`. A reply claiming `second` is not an
        // answer to the question that was asked.
        expect(emitter.submitReply(token, "accept", second)).toBe(false);
        expect(emitter.submitReply(token, "accept", first)).toBe(true);
    });

    it("reports which session a token belongs to", () => {
        const { emitter } = buildEmitter();
        const sessionId = emitter.startSession({ summaryNormal: "Test" });
        const token = raiseConfirmation(emitter, sessionId);
        expect(emitter.pendingReplySession(token)).toBe(sessionId);
        expect(emitter.pendingReplySession("rpl_nope")).toBeUndefined();
    });

    it("still accepts a reply that names no session", () => {
        // A subscriber that does not echo the session is not refused. The
        // check applies to what it does send, not to what it omits.
        const { emitter } = buildEmitter();
        const sessionId = emitter.startSession({ summaryNormal: "Test" });
        const token = raiseConfirmation(emitter, sessionId);
        expect(emitter.submitReply(token, "accept")).toBe(true);
    });
});


describe("the advertised window", () => {

    it("carries the timeout it was given into the event", () => {
        const { emitter, events } = buildEmitter();
        const sessionId = emitter.startSession({ summaryNormal: "Test" });
        raiseConfirmation(emitter, sessionId, 45);
        const confirmation = events.find(
            (e) => e.type === "aaep:agent.awaiting.confirmation",
        ) as { timeout_seconds: number } | undefined;
        expect(confirmation?.timeout_seconds).toBe(45);
    });

    it("refuses a reply that arrives after the window closed", () => {
        vi.useFakeTimers();
        const { emitter } = buildEmitter();
        const sessionId = emitter.startSession({ summaryNormal: "Test" });
        const token = raiseConfirmation(emitter, sessionId, 30);

        vi.advanceTimersByTime(31_000);

        // The producer told the subscriber the window was 30 seconds. A reply
        // after that is not an answer, whether or not anybody is still waiting.
        expect(emitter.submitReply(token, "accept")).toBe(false);
    });

    it("still accepts a reply inside the window", () => {
        vi.useFakeTimers();
        const { emitter } = buildEmitter();
        const sessionId = emitter.startSession({ summaryNormal: "Test" });
        const token = raiseConfirmation(emitter, sessionId, 30);

        vi.advanceTimersByTime(29_000);
        expect(emitter.submitReply(token, "accept")).toBe(true);
    });

    it("drops an expired token from the pending set", () => {
        vi.useFakeTimers();
        const { emitter } = buildEmitter();
        const sessionId = emitter.startSession({ summaryNormal: "Test" });
        const token = raiseConfirmation(emitter, sessionId, 10);

        expect(emitter.pendingReplyTokens()).toContain(token);
        vi.advanceTimersByTime(11_000);
        expect(emitter.pendingReplyTokens()).not.toContain(token);
    });

    it("rejects a waiter whose window closes with no reply", async () => {
        vi.useFakeTimers();
        const { emitter } = buildEmitter();
        const sessionId = emitter.startSession({ summaryNormal: "Test" });
        const token = raiseConfirmation(emitter, sessionId, 10);

        const waiting = emitter.waitForDecision(token);
        vi.advanceTimersByTime(11_000);
        emitter.pendingReplyTokens();  // triggers the sweep

        await expect(waiting).rejects.toThrow(/window closed/);
    });

    it("refuses to wait on a token it never issued", async () => {
        const { emitter } = buildEmitter();
        emitter.startSession({ summaryNormal: "Test" });
        await expect(
            emitter.waitForDecision("rpl_" + "f".repeat(32)),
        ).rejects.toThrow(/Unknown or expired/);
    });
});
