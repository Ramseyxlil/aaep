// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
/**
 * Tests for the pace_wpm and cognitive_load hints the emitter adds.
 *
 * Both fields were added to the envelope in 1.1.0 by ACP-0004. The emitter
 * adds them in one place rather than at each event-emitting method, so these
 * tests are about that place: when a hint is added, when it is not, and that
 * the rules §3.4.5 and §3.4.6 set are kept.
 *
 * Kept in step with tests/test_hints.py in the Python minimal producer.
 */

import { describe, it, expect } from "vitest";
import { AAEPEmitter, resolvePaceWpm } from "../src/emitter.js";
import type { AAEPEvent } from "../src/types.js";


function collect(options: Record<string, unknown> = {}): {
    emitter: AAEPEmitter;
    events: Record<string, unknown>[];
} {
    const events: Record<string, unknown>[] = [];
    const emitter = new AAEPEmitter({
        sendEvent: (event: AAEPEvent) => {
            events.push(event as unknown as Record<string, unknown>);
        },
        agentId: "test-agent",
        agentName: "Test Agent",
        ...options,
    });
    return { emitter, events };
}


describe("resolving a pace", () => {

    it("returns nothing with neither a pace nor a language", () => {
        // §3.4.5: absence means the producer has no recommendation, which is
        // the truthful thing for a producer that has none.
        expect(resolvePaceWpm()).toBeUndefined();
    });

    it("uses an explicit pace", () => {
        expect(resolvePaceWpm(200)).toBe(200);
    });

    it("clamps a pace above the range the schema allows", () => {
        // Emitting 9000 would make every event invalid, so it clamps rather
        // than shipping something the schema rejects.
        expect(resolvePaceWpm(9000)).toBe(600);
    });

    it("clamps a pace below the range", () => {
        expect(resolvePaceWpm(1)).toBe(80);
    });

    it("rounds a fractional pace, because the field is an integer", () => {
        expect(resolvePaceWpm(130.6)).toBe(131);
    });

    it.each([
        ["yo", 130],
        ["ha", 150],
        ["ig", 130],
        ["en", 160],
    ])("recommends %s at %i wpm, matching the multilingual extension",
        (language, expected) => {
            expect(resolvePaceWpm(undefined, language)).toBe(expected);
        });

    it("finds the language through a region subtag", () => {
        expect(resolvePaceWpm(undefined, "yo-NG")).toBe(130);
    });

    it("is case insensitive about the tag", () => {
        expect(resolvePaceWpm(undefined, "YO-ng")).toBe(130);
    });

    it("gives no pace for a language the table does not cover", () => {
        // Falling back to the English rate for Japanese would be a claim
        // nobody made.
        expect(resolvePaceWpm(undefined, "ja-JP")).toBeUndefined();
    });

    it("lets an explicit pace beat the language", () => {
        expect(resolvePaceWpm(200, "yo")).toBe(200);
    });

    it("recommends Yoruba slower than English", () => {
        // The whole argument for the field in one assertion. Yoruba carries
        // meaning in pitch contour, so an engine running at an English rate
        // runs the tones together.
        const yoruba = resolvePaceWpm(undefined, "yo");
        const english = resolvePaceWpm(undefined, "en");
        expect(yoruba).toBeLessThan(english as number);
    });
});


describe("pace on emitted events", () => {

    it("reaches the event", () => {
        const { emitter, events } = collect({ paceWpm: 200 });
        emitter.startSession({ summaryNormal: "Starting." });
        expect(events[0].pace_wpm).toBe(200);
    });

    it("comes from the language when no pace is given", () => {
        const { emitter, events } = collect({ language: "yo" });
        emitter.startSession({ summaryNormal: "Bẹ̀rẹ̀." });
        expect(events[0].pace_wpm).toBe(130);
    });

    it("is absent when the producer has no recommendation", () => {
        const { emitter, events } = collect();
        emitter.startSession({ summaryNormal: "Starting." });
        expect(events[0]).not.toHaveProperty("pace_wpm");
    });

    it("is absent on an event with no human-readable strings", () => {
        // §3.4.5 forbids it: a rate at which to read nothing says nothing.
        const { emitter, events } = collect({ paceWpm: 130 });
        // Reaching past the typed API on purpose: no method on this emitter
        // produces a textless event, and the guard still has to hold.
        (emitter as unknown as {
            emit: (e: Record<string, unknown>) => void;
        }).emit({ type: "aaep:agent.state.changed", session_id: "s" });
        expect(events[0]).not.toHaveProperty("pace_wpm");
    });

    it("does not override a pace the caller set", () => {
        const { emitter, events } = collect({ paceWpm: 130 });
        (emitter as unknown as {
            emit: (e: Record<string, unknown>) => void;
        }).emit({
            type: "aaep:agent.session.started",
            session_id: "s",
            summary_normal: "Something.",
            pace_wpm: 95,
        });
        expect(events[0].pace_wpm).toBe(95);
    });
});


describe("cognitive load", () => {

    it("marks a session start as low", () => {
        const { emitter, events } = collect();
        emitter.startSession({ summaryNormal: "Starting." });
        expect(events[0].cognitive_load).toBe("low");
    });

    it("marks a tool invocation as standard", () => {
        const { emitter, events } = collect();
        const session = emitter.startSession({ summaryNormal: "Starting." });
        emitter.toolInvoked({
            sessionId: session,
            toolName: "read_file",
            toolCallId: "call_1",
            args: { path: "notes.txt" },
        });
        expect(events[events.length - 1].cognitive_load).toBe("standard");
    });

    it("never emits reduced by default", () => {
        // §3.4.6: `reduced` means the producer deliberately simplified the
        // text. This producer does not simplify anything, so claiming it
        // would be a lie a subscriber acts on.
        const { emitter, events } = collect();
        const session = emitter.startSession({ summaryNormal: "Starting." });
        emitter.stateChanged({
            sessionId: session,
            fromState: "idle",
            toState: "thinking",
            summaryNormal: "Thinking.",
        });
        for (const event of events) {
            expect(event.cognitive_load).not.toBe("reduced");
        }
    });

    it("can be turned off", () => {
        const { emitter, events } = collect({ emitCognitiveLoad: false });
        emitter.startSession({ summaryNormal: "Starting." });
        expect(events[0]).not.toHaveProperty("cognitive_load");
    });

    it("turning it off leaves the pace alone", () => {
        const { emitter, events } = collect({
            emitCognitiveLoad: false,
            paceWpm: 130,
        });
        emitter.startSession({ summaryNormal: "Starting." });
        expect(events[0]).not.toHaveProperty("cognitive_load");
        expect(events[0].pace_wpm).toBe(130);
    });

    it("does not override a value the caller set", () => {
        const { emitter, events } = collect();
        (emitter as unknown as {
            emit: (e: Record<string, unknown>) => void;
        }).emit({
            type: "aaep:agent.session.started",
            session_id: "s",
            summary_normal: "A deliberately simplified description.",
            cognitive_load: "reduced",
        });
        expect(events[0].cognitive_load).toBe("reduced");
    });
});


describe("the rest of the envelope", () => {

    it("is untouched by the hints", () => {
        const { emitter, events } = collect({ language: "yo" });
        emitter.startSession({ summaryNormal: "Starting." });
        for (const field of ["@context", "type", "event_id", "session_id",
                             "timestamp", "producer"]) {
            expect(events[0]).toHaveProperty(field);
        }
    });

    it("gets its hints before the transport sees the event", () => {
        // The transport is what writes to the wire, so a hint added after it
        // would reach nobody.
        const seen: Record<string, unknown>[] = [];
        const emitter = new AAEPEmitter({
            sendEvent: (event) => {
                seen.push({ ...(event as unknown as Record<string, unknown>) });
            },
            paceWpm: 130,
        });
        emitter.startSession({ summaryNormal: "Starting." });
        expect(seen[0].pace_wpm).toBe(130);
    });
});
