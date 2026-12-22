// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
/**
 * Tests for AAEPEmitter and StreamCoalescer.
 *
 * Verifies the TypeScript implementation produces valid AAEP events with
 * the same safety guarantees as the Python reference. Run with:
 *     npm test
 */

import { describe, it, expect, beforeEach } from "vitest";
import {
    AAEPEmitter,
    classifyRisk,
    isClassified,
    makeId,
    MAX_ARGS_DEPTH,
    safeArgsSummary,
} from "../src/emitter.js";
import { StreamCoalescer } from "../src/coalescer.js";
import type { AAEPEvent } from "../src/types.js";


// === Test helpers ===

function buildEmitter(): { emitter: AAEPEmitter; events: AAEPEvent[] } {
    const events: AAEPEvent[] = [];
    const emitter = new AAEPEmitter({
        sendEvent: (event) => { events.push(event); },
        agentId: "test-agent",
        agentName: "Test Agent",
        model: "test-model",
    });
    return { emitter, events };
}

function eventsOfType<T extends AAEPEvent>(events: AAEPEvent[], type: string): T[] {
    return events.filter((e) => e.type === type) as T[];
}


// === ID generation ===

describe("makeId", () => {
    it("produces correctly formatted IDs", () => {
        const id = makeId("evt");
        expect(id).toMatch(/^evt_[a-f0-9]{16}$/);
    });

    it("rejects invalid prefixes", () => {
        expect(() => makeId("EVT")).toThrow(/lowercase letters/);
        expect(() => makeId("evt-x")).toThrow(/lowercase letters/);
    });

    it("generates unique IDs", () => {
        const ids = new Set();
        for (let i = 0; i < 1000; i++) {
            ids.add(makeId("sess"));
        }
        expect(ids.size).toBe(1000);
    });
});


// === Risk classification ===

describe("classifyRisk", () => {
    it("detects high-risk tools", () => {
        expect(classifyRisk("send_email").riskLevel).toBe("high");
        expect(classifyRisk("send_email").irreversible).toBe(true);
        expect(classifyRisk("transfer_funds").riskLevel).toBe("high");
        expect(classifyRisk("delete_record").irreversible).toBe(true);
    });

    it("fails closed for unclassified tools", () => {
        // A tool the heuristic does not recognise must come back as high risk
        // and irreversible so the caller's confirmation gate fires. Returning
        // low and reversible here is the bug this asserts against.
        expect(classifyRisk("fetch_data").riskLevel).toBe("high");
        expect(classifyRisk("fetch_data").irreversible).toBe(true);
        expect(classifyRisk("search_records").riskLevel).toBe("high");
        expect(classifyRisk("search_records").irreversible).toBe(true);
    });

    it("restores the permissive default only when asked", () => {
        const opts = { allowUnclassified: true };
        expect(classifyRisk("fetch_data", opts).riskLevel).toBe("low");
        expect(classifyRisk("fetch_data", opts).irreversible).toBe(false);
    });

    it("reports whether the heuristic covers a tool", () => {
        expect(isClassified("send_email")).toBe(true);
        expect(isClassified("fetch_data")).toBe(false);
    });
});


// === Secret redaction ===

describe("safeArgsSummary", () => {
    it("redacts password fields", () => {
        const result = safeArgsSummary({ username: "alice", password: "secret123" });
        expect(result).toContain("username=alice");
        expect(result).toContain("password=[redacted]");
        expect(result).not.toContain("secret123");
    });

    it("redacts other secret-like fields", () => {
        const result = safeArgsSummary({
            api_key: "sk-xyz",
            auth_token: "bearer-zzz",
            credential: "private",
        });
        expect(result).not.toContain("sk-xyz");
        expect(result).not.toContain("bearer-zzz");
        expect(result).not.toContain("private");
    });
});


// === Secret redaction in nested arguments ===
//
// A secret under a telling field name has to be withheld wherever it sits,
// not only at the top level. This summary is written into args_summary on
// every tool event and into the action text of agent.awaiting.confirmation,
// both of which go to every connected subscriber and are routinely written to
// disk, so Chapter 10 of the specification states that no secret may reach
// them. Nested shapes such as { config: {...} } and { headers: {...} } are
// ordinary for HTTP and cloud tools.
//
// These mirror the Python suite in test_agent.py, because the two emitters
// are meant to behave identically and a divergence here would mean one
// language's producers leak while the other's do not.

describe("safeArgsSummary nesting", () => {
    it("redacts a secret in a nested object", () => {
        const result = safeArgsSummary({ config: { api_key: "TOPSECRET" } });
        expect(result).not.toContain("TOPSECRET");
        expect(result.toLowerCase()).toContain("redacted");
    });

    it("redacts a secret in an array of objects", () => {
        const result = safeArgsSummary({
            headers: [{ Authorization: "Bearer TOPSECRET" }],
        });
        expect(result).not.toContain("TOPSECRET");
    });

    it("redacts a secret in a Map", () => {
        const result = safeArgsSummary({ m: new Map([["token", "TOPSECRET"]]) });
        expect(result).not.toContain("TOPSECRET");
    });

    it("redacts a secret in a Set", () => {
        const result = safeArgsSummary({ s: new Set(["Bearer TOPSECRETTOKEN"]) });
        expect(result).not.toContain("TOPSECRETTOKEN");
    });

    it("redacts a deeply nested secret", () => {
        const result = safeArgsSummary({
            a: { b: { c: { password: "TOPSECRET" } } },
        });
        expect(result).not.toContain("TOPSECRET");
    });

    it("redacts a secret nested in an array inside an object", () => {
        const result = safeArgsSummary({
            request: { headers: [{ auth: "TOPSECRET" }] },
        });
        expect(result).not.toContain("TOPSECRET");
    });

    it("redacts several nested secrets at once", () => {
        const result = safeArgsSummary({
            config: { api_key: "SECRETONE" },
            headers: [{ Authorization: "Bearer SECRETTWO" }],
            db: { credentials: { password: "SECRETTHREE" } },
        });
        for (const secret of ["SECRETONE", "SECRETTWO", "SECRETTHREE"]) {
            expect(result).not.toContain(secret);
        }
    });

    it("does not hide ordinary nested values", () => {
        // Over-redacting everything would pass every test above while making
        // the summary useless to the person listening to it.
        const result = safeArgsSummary({
            transfer: { to: "Ade Bello", amount: 50000 },
        });
        expect(result).toContain("Ade Bello");
        expect(result).toContain("50000");
    });

    it("keeps a nested structure readable", () => {
        expect(safeArgsSummary({ transfer: { to: "Ade Bello" } }))
            .toBe("transfer={to=Ade Bello}");
    });
});


// === The depth bound ===
//
// Past MAX_ARGS_DEPTH the secret-name check is no longer running, so showing
// the value anyway would reintroduce the leak at depth. [truncated] says a
// value was there without saying what it was.

describe("safeArgsSummary depth limit", () => {
    it("bounds the walk at four levels", () => {
        expect(MAX_ARGS_DEPTH).toBe(4);
    });

    it("does not show a value past the bound", () => {
        const result = safeArgsSummary({
            a: { b: { c: { d: { e: "TOPSECRET" } } } },
        });
        expect(result).not.toContain("TOPSECRET");
        expect(result).toContain("truncated");
    });

    it("does not show a secret past the bound", () => {
        const result = safeArgsSummary({
            a: { b: { c: { d: { password: "TOPSECRET" } } } },
        });
        expect(result).not.toContain("TOPSECRET");
    });

    it("still shows a value at the bound", () => {
        // The bound has to be a real boundary, not an off-by-one that hides
        // everything useful.
        const result = safeArgsSummary({ a: { b: { c: { d: "visible" } } } });
        expect(result).toContain("visible");
    });

    it("redacts rather than truncates a secret at the bound", () => {
        const result = safeArgsSummary({
            a: { b: { c: { password: "TOPSECRET" } } },
        });
        expect(result).not.toContain("TOPSECRET");
        expect(result.toLowerCase()).toContain("redacted");
    });

    it("bounds a deep array too", () => {
        const result = safeArgsSummary({ a: [[[["TOPSECRET"]]]] });
        expect(result).not.toContain("TOPSECRET");
    });

    it("terminates on a self-referencing structure", () => {
        // A framework can hand over a structure with a cycle in it. The depth
        // bound is what stops this recursing until the stack runs out.
        const loop: Record<string, unknown> = { name: "outer" };
        loop.self = loop;
        expect(safeArgsSummary(loop)).toContain("truncated");
    });
});


// === Secrets inside string values ===
//
// A token in a query string or an Authorization header value carries its
// secret in the value, where no field-name check can see it.

// Credential-shaped fixtures, assembled from fragments rather than written
// out. Every body is a run of the alphabet, a run of digits, or AWS's own
// published documentation example, so none is a real credential. They are
// nonetheless built at run time so that no complete credential-shaped literal
// appears anywhere in this file.
//
// The reason is not secrecy, it is noise. GitHub secret scanning and gitleaks
// both match on shape, so a literal here raises an alert that a person then
// has to trace back to a test fixture, spending attention that the next
// alert, which might be real, will need. Splitting the string costs nothing
// and removes the alert at its source rather than allowlisting it afterwards.
//
// Kept in step with the same fixtures in the Python suite.

function shape(...parts: string[]): string {
    return parts.join("");
}

/** Each vendor key shape the redaction must recognise, with a label. */
const VENDOR_KEY_SHAPES: Array<[string, string]> = [
    [shape("AKIA", "IOSFODNN7", "EXAMPLE"), "AWS access key id"],
    [shape("ASIA", "IOSFODNN7", "EXAMPLE"), "AWS temporary key id"],
    [shape("ghp", "_1234567890", "abcdefghijklmnopqrstuvwx"), "GitHub personal token"],
    [shape("github", "_pat_11ABCDEFG0", "abcdefghijklmnop"), "GitHub fine-grained token"],
    [shape("xoxb", "-123456789012-", "abcdefghijkl"), "Slack bot token"],
    [shape("sk", "_live_", "abcdefghijklmnopqrst"), "Stripe secret key"],
    [shape("rk", "_live_", "abcdefghijklmnopqrst"), "Stripe restricted key"],
    [shape("AIza", "SyA1234567890", "abcdefghijklmnopqrstuv"), "Google API key"],
    [shape("sk-", "ant-api03-", "abcdefghijklmnopqrstuvwxyz"), "sk- style key"],
    [shape("glpat", "-", "abcdefghijklmnopqrst"), "GitLab token"],
];

/** A JSON Web Token: three base64url segments. */
const FAKE_JWT = [
    shape("eyJhbGciOiJIUzI1", "NiIsInR5cCI6IkpXVCJ9"),
    shape("eyJzdWIiOiIxMjM0", "NTY3ODkwIn0"),
    shape("dQw4w9WgXcQ", "dQw4w9WgXcQ"),
].join(".");

/** A PEM block. The marker line is what a scanner matches, so it is built too. */
const PEM_MARKER = shape("-----BEGIN ", "RSA PRIVATE KEY", "-----");
const PEM_END = shape("-----END ", "RSA PRIVATE KEY", "-----");
const PEM_BODY = shape("TOPSECRET", "KEYMATERIAL");
const FAKE_PEM = `${PEM_MARKER}\n${PEM_BODY}\n${PEM_END}`;

/** A Basic credential: base64 of "alice:TOPSECRET". */
const FAKE_BASIC = shape("YWxpY2U6", "VE9QU0VDUkVU");


describe("safeArgsSummary value patterns", () => {
    it("redacts a bearer token in a value", () => {
        const result = safeArgsSummary({
            header: "Authorization: Bearer TOPSECRETXYZ",
        });
        expect(result).not.toContain("TOPSECRETXYZ");
        expect(result).toContain("Bearer"); // the shape is still legible
    });

    it("redacts a basic credential in a value", () => {
        const result = safeArgsSummary({ header: `Basic ${FAKE_BASIC}` });
        expect(result).not.toContain(FAKE_BASIC);
    });

    it("redacts a token query parameter", () => {
        const result = safeArgsSummary({
            url: "https://api.example.com/v1?token=TOPSECRET&page=2",
        });
        expect(result).not.toContain("TOPSECRET");
        expect(result).toContain("page=2"); // the rest of the URL survives
    });

    it.each([
        "token", "key", "api_key", "apikey", "password",
        "secret", "access_token", "auth", "credential",
    ])("redacts the %s query parameter", (param) => {
        const result = safeArgsSummary({ url: `https://h/v1?${param}=TOPSECRET` });
        expect(result).not.toContain("TOPSECRET");
    });

    it("redacts credentials in a URL", () => {
        const result = safeArgsSummary({
            url: "https://alice:TOPSECRET@api.example.com/",
        });
        expect(result).not.toContain("TOPSECRET");
        expect(result).toContain("alice"); // the username is not the secret
    });

    it("redacts a nested query string secret", () => {
        const result = safeArgsSummary({
            request: { url: "https://h/v1?access_token=TOPSECRET" },
        });
        expect(result).not.toContain("TOPSECRET");
    });

    it.each(VENDOR_KEY_SHAPES.map(([value, label]) => [label, value]))(
        "redacts a recognisable %s", (_label, value) => {
        // Under a field name that says nothing, so only the shape of the
        // value gives it away.
        const result = safeArgsSummary({ note: `use ${value} here` });
        expect(result).not.toContain(value);
    },
    );

    it("redacts a JSON Web Token", () => {
        const result = safeArgsSummary({ note: FAKE_JWT });
        expect(result).not.toContain(FAKE_JWT);
        // The payload segment alone, in case only the header matched.
        expect(result).not.toContain(FAKE_JWT.split(".")[1]);
    });

    it("redacts a PEM private key", () => {
        expect(safeArgsSummary({ note: FAKE_PEM })).not.toContain(PEM_BODY);
    });

    it("leaves ordinary prose alone", () => {
        // The value patterns must not fire on text that merely looks technical.
        const text = "Send the monthly report to the finance team before Friday.";
        expect(safeArgsSummary({ instruction: text })).toContain(text);
    });

    it("leaves an ordinary URL alone", () => {
        const url = "https://api.example.com/v1/accounts?page=2&limit=50";
        expect(safeArgsSummary({ url })).toContain(url);
    });
});


// === Odd input shapes ===
//
// The helper runs inside an emitter, so it must not throw on whatever a
// framework handed the adapter.

describe("safeArgsSummary input shapes", () => {
    it("does not throw on a non-object argument set", () => {
        expect(safeArgsSummary([{ api_key: "TOPSECRET" }]))
            .not.toContain("TOPSECRET");
    });

    it("does not throw on null", () => {
        expect(safeArgsSummary(null)).toBe("null");
    });

    it("does not throw on undefined", () => {
        expect(safeArgsSummary(undefined)).toBe("undefined");
    });

    it("does not throw on a bare string", () => {
        expect(safeArgsSummary("Bearer TOPSECRETXYZ")).not.toContain("TOPSECRETXYZ");
    });

    it("gives an empty summary for empty arguments", () => {
        expect(safeArgsSummary({})).toBe("");
    });

    it("respects the character budget", () => {
        expect(safeArgsSummary({ note: "x".repeat(5000) }, 50).length)
            .toBeLessThanOrEqual(50);
    });

    it("truncates after redacting, not before", () => {
        // Cutting the string first could leave the front half of a secret in
        // place, which is still a leak.
        const result = safeArgsSummary({
            note: "Authorization: Bearer TOPSECRETTOKENVALUE" + "x".repeat(200),
        });
        expect(result).not.toContain("TOPSECRETTOKENVALUE");
        expect(result).not.toContain("TOPSECRETTOKEN");
    });
});


// === Session lifecycle ===

describe("AAEPEmitter session lifecycle", () => {
    let emitter: AAEPEmitter;
    let events: AAEPEvent[];

    beforeEach(() => {
        ({ emitter, events } = buildEmitter());
    });

    it("startSession emits session.started", () => {
        const sessionId = emitter.startSession({
            summaryNormal: "Test session",
            requestText: "Hello",
        });
        expect(sessionId).toMatch(/^sess_/);
        const started = eventsOfType(events, "aaep:agent.session.started");
        expect(started.length).toBe(1);
        expect(started[0]?.summary_normal).toBe("Test session");
        expect(started[0]?.urgency).toBe("normal");
    });

    it("completeSession emits session.completed", () => {
        const sessionId = emitter.startSession({ summaryNormal: "Test" });
        emitter.completeSession({
            sessionId,
            summaryNormal: "Done",
            durationMs: 100,
            toolInvocationsCount: 2,
        });
        const completed = eventsOfType(events, "aaep:agent.session.completed");
        expect(completed.length).toBe(1);
        expect(completed[0]?.urgency).toBe("normal");
    });

    it("errorSession emits with critical urgency", () => {
        const sessionId = emitter.startSession({ summaryNormal: "Test" });
        emitter.errorSession({
            sessionId,
            errorCategory: "network",
            summaryNormal: "Network failed",
            recoverable: true,
        });
        const errored = eventsOfType(events, "aaep:agent.session.errored");
        expect(errored.length).toBe(1);
        expect(errored[0]?.urgency).toBe("critical");  // MUST per spec
        expect(errored[0]?.error_category).toBe("network");
    });

    it("sequence numbers increment per session", () => {
        const sid = emitter.startSession({ summaryNormal: "Test" });
        emitter.stateChanged({ sessionId: sid, fromState: "idle", toState: "thinking", summaryNormal: "Thinking" });
        emitter.stateChanged({ sessionId: sid, fromState: "thinking", toState: "writing_output", summaryNormal: "Writing" });

        const seqs = events.filter((e) => e.session_id === sid).map((e) => e.sequence_number);
        expect(seqs).toEqual([0, 1, 2]);
    });
});


// === Safety rule enforcement ===

describe("AAEPEmitter safety rules", () => {
    it("throws on irreversible+high with default_decision=accept", () => {
        const { emitter } = buildEmitter();
        const sid = emitter.startSession({ summaryNormal: "Test" });
        expect(() => emitter.awaitConfirmation({
            sessionId: sid,
            action: "Delete everything",
            consequence: "Cannot undo",
            riskLevel: "high",
            irreversible: true,
            defaultDecision: "accept",  // SAFETY VIOLATION
        })).toThrow(/default_decision/);
    });

    it("allows irreversible+high with default_decision=reject", () => {
        const { emitter, events } = buildEmitter();
        const sid = emitter.startSession({ summaryNormal: "Test" });
        const token = emitter.awaitConfirmation({
            sessionId: sid,
            action: "Send email",
            consequence: "Cannot undo",
            riskLevel: "high",
            irreversible: true,
            defaultDecision: "reject",  // CORRECT
        });
        expect(token).toMatch(/^rpl_/);
        const conf = eventsOfType(events, "aaep:agent.awaiting.confirmation");
        expect(conf[0]?.urgency).toBe("critical");
        expect(conf[0]?.default_decision).toBe("reject");
    });

    it("submitReply resolves the waiting promise", async () => {
        const { emitter } = buildEmitter();
        const sid = emitter.startSession({ summaryNormal: "Test" });
        const token = emitter.awaitConfirmation({
            sessionId: sid,
            action: "Continue",
            consequence: "Will proceed",
            riskLevel: "low",
            irreversible: false,
        });
        const decisionPromise = emitter.waitForDecision(token);
        emitter.submitReply(token, "accept");
        await expect(decisionPromise).resolves.toBe("accept");
    });
});


// === StreamCoalescer ===

describe("StreamCoalescer", () => {
    it("emits at sentence boundaries", () => {
        const { emitter, events } = buildEmitter();
        const sid = emitter.startSession({ summaryNormal: "Test" });
        const coalescer = new StreamCoalescer({
            emitter,
            sessionId: sid,
            outputId: "out_test",
            coalesceAt: "sentence",
        });

        coalescer.addToken("Hello ");
        coalescer.addToken("world. ");  // sentence boundary -> emit
        coalescer.addToken("Goodbye.");
        coalescer.finish();

        const streaming = eventsOfType(events, "aaep:agent.output.streaming");
        expect(streaming.length).toBeGreaterThanOrEqual(1);
        expect(streaming[streaming.length - 1]?.complete).toBe(true);

        // Reconstructed text matches input
        const reconstructed = streaming.map((e: any) => e.chunk).join("");
        expect(reconstructed).toBe("Hello world. Goodbye.");
    });

    it("final event has coalesce_hint='completion'", () => {
        const { emitter, events } = buildEmitter();
        const sid = emitter.startSession({ summaryNormal: "Test" });
        const coalescer = new StreamCoalescer({
            emitter,
            sessionId: sid,
            outputId: "out_test",
            coalesceAt: "word",
        });
        coalescer.addToken("Hello world.");
        coalescer.finish();

        const streaming = eventsOfType(events, "aaep:agent.output.streaming");
        const last = streaming[streaming.length - 1] as any;
        expect(last?.complete).toBe(true);
        expect(last?.coalesce_hint).toBe("completion");
    });

    it("finish is idempotent", () => {
        const { emitter } = buildEmitter();
        const sid = emitter.startSession({ summaryNormal: "Test" });
        const coalescer = new StreamCoalescer({
            emitter,
            sessionId: sid,
            outputId: "out_test",
        });
        coalescer.addToken("Test.");
        coalescer.finish();
        expect(() => coalescer.finish()).not.toThrow();
    });
});


// === Envelope smoke test (mirrors conformance suite) ===

describe("Conformance: every event has envelope fields", () => {
    it("all required envelope fields present on every event", () => {
        const { emitter, events } = buildEmitter();
        const sid = emitter.startSession({ summaryNormal: "Test" });
        emitter.stateChanged({ sessionId: sid, fromState: "idle", toState: "thinking", summaryNormal: "x" });
        emitter.toolInvoked({
            sessionId: sid,
            tool: "test_tool",
            toolCallId: makeId("call"),
            argsSummary: "x=1",
        });
        emitter.completeSession({ sessionId: sid, summaryNormal: "Done" });

        const required = ["@context", "type", "event_id", "session_id", "timestamp", "producer", "urgency"];
        for (const event of events) {
            for (const field of required) {
                expect(event).toHaveProperty(field);
            }
        }
    });
});
