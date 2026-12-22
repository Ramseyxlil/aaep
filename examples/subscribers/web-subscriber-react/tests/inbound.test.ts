// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
/**
 * Tests for the structural checks run on every inbound event.
 *
 * What these cover is the decision the subscriber has to make before it
 * renders an event into a live region or as a dialog: is this an AAEP event of
 * a type I know, does it carry what the envelope requires, and if it is asking
 * the user something, can the answer get back.
 *
 * The confirmation cases are the ones that matter most. A confirmation reaches
 * an assertive live region and asks somebody to approve an action, and their
 * answer decides whether an irreversible thing happens. An event that cannot
 * carry that answer must not be rendered as though it can.
 *
 * Kept in step with tests/test_inbound.py in the CLI debug subscriber, the
 * Narrator bridge and the NVDA add-on.
 */

import { describe, it, expect } from "vitest";
import {
    MAX_EVENT_CHARS,
    MAX_JSON_DEPTH,
    MAX_JSON_WIDTH,
    checkEvent,
    jsonDepthAndWidth,
    parsePayload,
} from "../src/inbound.js";


function makeEvent(overrides: Record<string, unknown> = {}): Record<string, unknown> {
    return {
        "@context": "https://aaep-protocol.org/context/v1",
        aaep_version: "1.0.0",
        type: "aaep:agent.session.started",
        event_id: "evt_8a3f5b22c91e4d7a",
        session_id: "sess_2c91a7b4d23f1e88",
        sequence_number: 0,
        timestamp: "2026-06-30T14:22:11.342Z",
        producer: {
            agent_id: "test-agent",
            agent_version: "1.0.0",
            agent_name: "Test Agent",
        },
        urgency: "normal",
        summary_normal: "Something happened.",
        ...overrides,
    };
}

function makeConfirmation(overrides: Record<string, unknown> = {}): Record<string, unknown> {
    return makeEvent({
        type: "aaep:agent.awaiting.confirmation",
        urgency: "critical",
        action: "Transfer 50000 NGN to Ade Bello",
        consequence: "The money leaves the account immediately.",
        reply_token: "rpl_abc123",
        timeout_seconds: 300,
        default_decision: "reject",
        risk_level: "high",
        irreversible: true,
        ...overrides,
    });
}

function makeClarification(overrides: Record<string, unknown> = {}): Record<string, unknown> {
    return makeEvent({
        type: "aaep:agent.awaiting.clarification",
        urgency: "critical",
        question: "Which account should I use?",
        reply_token: "rpl_abc123",
        timeout_seconds: 120,
        ...overrides,
    });
}

/** Drop a key, which is not the same as setting it to undefined. */
function without(event: Record<string, unknown>, key: string): Record<string, unknown> {
    const copy = { ...event };
    delete copy[key];
    return copy;
}


describe("the envelope", () => {

    it("accepts a conforming event", () => {
        expect(checkEvent(makeEvent())).toBeNull();
    });

    it.each([null, 42, "a string", [1, 2, 3], true, undefined])(
        "refuses %o, which is not an object", (value) => {
            expect(checkEvent(value)).not.toBeNull();
        });

    it.each(["@context", "type", "event_id", "session_id", "timestamp", "producer"])(
        "requires %s", (field) => {
            expect(checkEvent(without(makeEvent(), field))).not.toBeNull();
        });

    it("does not require sequence_number, which the schema does not either", () => {
        expect(checkEvent(without(makeEvent(), "sequence_number"))).toBeNull();
    });

    it("refuses a non-integer sequence_number", () => {
        expect(checkEvent(makeEvent({ sequence_number: "3" }))).not.toBeNull();
        expect(checkEvent(makeEvent({ sequence_number: 1.5 }))).not.toBeNull();
    });

    it("refuses a type outside the aaep namespace", () => {
        expect(checkEvent(makeEvent({ type: "agent.session.started" }))).not.toBeNull();
        expect(checkEvent(makeEvent({ type: "evil:agent.session.started" }))).not.toBeNull();
    });

    it("refuses an empty event_id", () => {
        expect(checkEvent(makeEvent({ event_id: "" }))).not.toBeNull();
    });

    it("refuses a producer that is not an object", () => {
        expect(checkEvent(makeEvent({ producer: "Test Agent" }))).not.toBeNull();
    });

    it("allows an unknown type inside the namespace", () => {
        // A subscriber that refuses types it has not heard of cannot be
        // forward compatible, and the protocol's versioning story depends on
        // that.
        expect(checkEvent(makeEvent({ type: "aaep:agent.something.new" }))).toBeNull();
    });
});


describe("shape", () => {

    it("refuses a deeply nested event", () => {
        let nested: Record<string, unknown> = { end: true };
        for (let i = 0; i < MAX_JSON_DEPTH + 5; i += 1) {
            nested = { next: nested };
        }
        expect(checkEvent(makeEvent({ extensions: nested }))).not.toBeNull();
    });

    it("allows nesting inside the limit", () => {
        let nested: Record<string, unknown> = { end: true };
        for (let i = 0; i < 3; i += 1) {
            nested = { next: nested };
        }
        expect(checkEvent(makeEvent({ extensions: nested }))).toBeNull();
    });

    it("refuses a very wide container", () => {
        const wide: Record<string, unknown> = {};
        for (let i = 0; i <= MAX_JSON_WIDTH; i += 1) {
            wide[`k${i}`] = i;
        }
        expect(checkEvent(makeEvent({ extensions: wide }))).not.toBeNull();
    });

    it("refuses a very wide list", () => {
        const items = Array.from({ length: MAX_JSON_WIDTH + 1 }, (_, i) => i);
        expect(checkEvent(makeEvent({ extensions: { items } }))).not.toBeNull();
    });

    it("counts an empty container as having nothing nested", () => {
        expect(jsonDepthAndWidth({})).toEqual({ depth: 1, width: 0 });
        expect(jsonDepthAndWidth([])).toEqual({ depth: 1, width: 0 });
    });

    it("counts a scalar as depth one", () => {
        expect(jsonDepthAndWidth("x")).toEqual({ depth: 1, width: 0 });
    });
});


describe("parsing a payload", () => {

    it("parses an object", () => {
        const result = parsePayload('{"a":1}');
        expect(result.ok).toBe(true);
        if (result.ok) expect(result.value).toEqual({ a: 1 });
    });

    it("reports invalid JSON rather than throwing", () => {
        const result = parsePayload("{not json");
        expect(result.ok).toBe(false);
        if (!result.ok) expect(result.reason).toMatch(/not valid JSON/);
    });

    it("refuses an array, which is not an event", () => {
        expect(parsePayload("[1,2,3]").ok).toBe(false);
    });

    it("refuses a bare scalar", () => {
        expect(parsePayload('"hello"').ok).toBe(false);
        expect(parsePayload("null").ok).toBe(false);
    });

    it("refuses an oversized payload without parsing it", () => {
        // The point is that it does not parse. A payload this size parses in
        // well under a second, so the assertion is on the reason, not timing.
        const result = parsePayload("x".repeat(MAX_EVENT_CHARS + 1));
        expect(result.ok).toBe(false);
        if (!result.ok) expect(result.reason).toMatch(/the limit is/);
    });
});


describe("confirmations", () => {

    it("accepts a conforming confirmation", () => {
        expect(checkEvent(makeConfirmation())).toBeNull();
    });

    it.each(["action", "consequence", "reply_token", "timeout_seconds", "default_decision"])(
        "requires %s", (field) => {
            const reason = checkEvent(without(makeConfirmation(), field));
            expect(reason).not.toBeNull();
            expect(reason).toContain(field);
        });

    it("refuses a confirmation whose answer cannot get back", () => {
        // The one that matters most. Without a usable token there is no way to
        // send the decision anywhere, so rendering the dialog asks the user to
        // answer a question whose answer goes nowhere.
        expect(checkEvent(makeConfirmation({ reply_token: "" }))).not.toBeNull();
    });

    it.each([
        "abc123",
        "tok_abc123",
        "rpl_",
        "rpl_abc/../../etc/passwd",
        "rpl_abc 123",
        `rpl_${"a".repeat(65)}`,
        42,
        null,
    ])("refuses the token %o, which the schema forbids", (token) => {
        expect(checkEvent(makeConfirmation({ reply_token: token }))).not.toBeNull();
    });

    it("refuses an empty action", () => {
        expect(checkEvent(makeConfirmation({ action: "   " }))).not.toBeNull();
    });

    it("refuses an empty consequence", () => {
        // The consequence is the thing the user is deciding about.
        expect(checkEvent(makeConfirmation({ consequence: "" }))).not.toBeNull();
    });

    it.each([0, -1, 86401, "300", 300.5, true, null])(
        "refuses the timeout %o", (timeout) => {
            expect(checkEvent(makeConfirmation({ timeout_seconds: timeout }))).not.toBeNull();
        });

    it.each(["maybe", "", "ACCEPT", null, 1])(
        "refuses the default decision %o", (decision) => {
            expect(checkEvent(makeConfirmation({ default_decision: decision }))).not.toBeNull();
        });

    it("refuses a risk level it does not recognise", () => {
        // A subscriber that treats an unrecognised risk level as low-risk is a
        // subscriber that can be told an action is safe.
        expect(checkEvent(makeConfirmation({ risk_level: "trivial" }))).not.toBeNull();
    });

    it("recognises unclassified as a risk level", () => {
        expect(checkEvent(makeConfirmation({ risk_level: "unclassified" }))).toBeNull();
    });

    it("refuses a non-boolean irreversible", () => {
        expect(checkEvent(makeConfirmation({ irreversible: "yes" }))).not.toBeNull();
    });

    it("treats risk_level and irreversible as optional", () => {
        const event = without(without(makeConfirmation(), "risk_level"), "irreversible");
        expect(checkEvent(event)).toBeNull();
    });
});


describe("clarifications", () => {

    it("accepts a conforming clarification", () => {
        expect(checkEvent(makeClarification())).toBeNull();
    });

    it.each(["question", "reply_token", "timeout_seconds"])(
        "requires %s", (field) => {
            expect(checkEvent(without(makeClarification(), field))).not.toBeNull();
        });

    it("refuses an empty question", () => {
        expect(checkEvent(makeClarification({ question: "  " }))).not.toBeNull();
    });

    it("accepts well-formed choices", () => {
        expect(checkEvent(makeClarification({
            accepted_response_kinds: ["multiple_choice"],
            choices: [
                { value: "savings", label: "Savings" },
                { value: "current", label: "Current" },
            ],
        }))).toBeNull();
    });

    it("refuses a choice with no label", () => {
        // A choice with no label is a button with nothing to read out.
        expect(checkEvent(makeClarification({
            choices: [{ value: "savings" }],
        }))).not.toBeNull();
    });

    it("refuses a choice with no value", () => {
        expect(checkEvent(makeClarification({
            choices: [{ label: "Savings" }],
        }))).not.toBeNull();
    });

    it("refuses a choice that is not an object", () => {
        expect(checkEvent(makeClarification({ choices: ["Savings"] }))).not.toBeNull();
    });

    it("refuses a response kind outside the enum", () => {
        expect(checkEvent(makeClarification({
            accepted_response_kinds: ["telepathy"],
        }))).not.toBeNull();
    });

    it("refuses an empty response kinds list", () => {
        expect(checkEvent(makeClarification({
            accepted_response_kinds: [],
        }))).not.toBeNull();
    });

    it("refuses a multiple choice with no choices", () => {
        // A producer that says it will take a choice and offers none leaves the
        // subscriber with a question it cannot present.
        expect(checkEvent(makeClarification({
            accepted_response_kinds: ["multiple_choice"],
        }))).not.toBeNull();
    });

    it("needs no choices for freetext", () => {
        expect(checkEvent(makeClarification({
            accepted_response_kinds: ["freetext"],
        }))).toBeNull();
    });
});
