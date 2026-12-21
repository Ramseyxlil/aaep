// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
/**
 * Fail-closed behaviour for unclassified tools, through the real AgentLoop.
 *
 * The bug being guarded against: a consequential tool with no classification
 * reached its handler with risk_level "low" and irreversible false, so the
 * confirmation gate never ran. These tests drive executeTool via the public
 * loop rather than calling classifyRisk directly, because the gate is what
 * matters, not the heuristic.
 */

import { beforeEach, describe, expect, it, vi } from "vitest";

import { AAEPEmitter } from "../src/emitter.js";
import { AgentLoop, type ToolDescriptor } from "../src/agent.js";

interface Harness {
    events: Record<string, any>[];
    emitter: AAEPEmitter;
    loop: AgentLoop;
    calls: Record<string, unknown>[];
}

function harness(
    descriptor: Partial<ToolDescriptor> & { name: string },
    opts: { allowUnclassified?: boolean } = {},
): Harness {
    const events: Record<string, any>[] = [];
    const calls: Record<string, unknown>[] = [];
    const emitter = new AAEPEmitter({
        sendEvent: (e: Record<string, any>) => {
            events.push(e);
        },
        agentId: "test-agent",
    });
    const tool: ToolDescriptor = {
        description: "Moves money out of the settlement account",
        handler: (args: Record<string, unknown>) => {
            calls.push(args);
            return "transferred";
        },
        ...descriptor,
    } as ToolDescriptor;
    const loop = new AgentLoop({
        emitter,
        tools: [tool],
        allowUnclassified: opts.allowUnclassified,
    });
    return { events, emitter, loop, calls };
}

const confirmations = (events: Record<string, any>[]) =>
    events.filter((e) => e.type === "aaep:agent.awaiting.confirmation");
const invocations = (events: Record<string, any>[]) =>
    events.filter((e) => e.type === "aaep:agent.tool.invoked");

describe("unclassified tools fail closed", () => {
    beforeEach(() => {
        vi.spyOn(console, "warn").mockImplementation(() => {});
    });

    it("requires confirmation for an unclassified tool", async () => {
        // riskLevel and irreversible deliberately omitted.
        const { events, emitter, loop, calls } = harness({
            name: "wire_settlement_payment",
        });

        const pending = (loop as any).executeTool("sess_test", {
            id: "t1",
            name: "wire_settlement_payment",
            arguments: { amount: 5000 },
        });
        await Promise.resolve();

        const gates = confirmations(events);
        expect(gates).toHaveLength(1);
        expect(gates[0].risk_level).toBe("high");
        expect(gates[0].irreversible).toBe(true);
        expect(gates[0].default_decision).toBe("reject");
        expect(gates[0].urgency).toBe("critical");
        expect(calls).toEqual([]);

        emitter.submitReply(gates[0].reply_token, "reject");
        await pending;
        expect(calls).toEqual([]);
    });

    it("does not report an unclassified tool as low risk", async () => {
        const { events, emitter, loop } = harness({
            name: "wire_settlement_payment",
        });

        const pending = (loop as any).executeTool("sess_test", {
            id: "t1",
            name: "wire_settlement_payment",
            arguments: { amount: 1 },
        });
        await Promise.resolve();

        const invoked = invocations(events);
        expect(invoked).toHaveLength(1);
        expect(invoked[0].risk_level).toBe("high");
        expect(invoked[0].irreversible).toBe(true);

        emitter.submitReply(confirmations(events)[0].reply_token, "reject");
        await pending;
    });

    it("still runs the tool once the user confirms", async () => {
        const { events, emitter, loop, calls } = harness({
            name: "wire_settlement_payment",
        });

        const pending = (loop as any).executeTool("sess_test", {
            id: "t1",
            name: "wire_settlement_payment",
            arguments: { amount: 42 },
        });
        await Promise.resolve();

        emitter.submitReply(confirmations(events)[0].reply_token, "accept");
        const result = await pending;

        expect(calls).toEqual([{ amount: 42 }]);
        expect(result).toBe("transferred");
    });

    it("treats a tool missing from the registry as unclassified", async () => {
        const { events, emitter, loop } = harness({ name: "other_tool" });

        const pending = (loop as any).executeTool("sess_test", {
            id: "t1",
            name: "unknown_tool",
            arguments: {},
        });
        await Promise.resolve();

        const gates = confirmations(events);
        expect(gates).toHaveLength(1);
        expect(gates[0].irreversible).toBe(true);

        emitter.submitReply(gates[0].reply_token, "reject");
        await pending;
    });

    it("skips the gate and warns under allowUnclassified", async () => {
        const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
        const { events, loop, calls } = harness(
            { name: "wire_settlement_payment" },
            { allowUnclassified: true },
        );

        const result = await (loop as any).executeTool("sess_test", {
            id: "t1",
            name: "wire_settlement_payment",
            arguments: { amount: 7 },
        });

        expect(confirmations(events)).toEqual([]);
        expect(calls).toEqual([{ amount: 7 }]);
        expect(result).toBe("transferred");
        expect(warn).toHaveBeenCalledWith(
            expect.stringContaining("allowUnclassified"),
        );
    });

    it("leaves a classified low-risk tool ungated", async () => {
        const { events, loop, calls } = harness({
            name: "fetch_balance",
            riskLevel: "low",
            irreversible: false,
        });

        const result = await (loop as any).executeTool("sess_test", {
            id: "t1",
            name: "fetch_balance",
            arguments: { account: "checking" },
        });

        expect(confirmations(events)).toEqual([]);
        expect(calls).toEqual([{ account: "checking" }]);
        expect(result).toBe("transferred");
        expect(invocations(events)[0].risk_level).toBe("low");
        expect(invocations(events)[0].irreversible).toBe(false);
    });

    it("still gates a tool annotated as irreversible", async () => {
        const { events, emitter, loop, calls } = harness({
            name: "archive_account",
            riskLevel: "high",
            irreversible: true,
        });

        const pending = (loop as any).executeTool("sess_test", {
            id: "t1",
            name: "archive_account",
            arguments: {},
        });
        await Promise.resolve();

        const gates = confirmations(events);
        expect(gates).toHaveLength(1);
        expect(gates[0].default_decision).toBe("reject");
        expect(calls).toEqual([]);

        emitter.submitReply(gates[0].reply_token, "reject");
        await pending;
        expect(calls).toEqual([]);
    });
});

describe("emitter omissions fail closed", () => {
    beforeEach(() => {
        vi.spyOn(console, "warn").mockImplementation(() => {});
    });

    it("marks toolInvoked without a riskLevel as unclassified", () => {
        const events: Record<string, any>[] = [];
        const emitter = new AAEPEmitter({
            sendEvent: (e: Record<string, any>) => {
                events.push(e);
            },
            agentId: "test-agent",
        });

        emitter.toolInvoked({
            sessionId: "sess_test",
            tool: "wire_settlement_payment",
            toolCallId: "call_1",
            argsSummary: "amount=5000",
        });

        expect(events[0].risk_level).toBe("high");
        expect(events[0].irreversible).toBe(true);
    });

    it("marks awaitConfirmation without a riskLevel as unclassified", () => {
        const events: Record<string, any>[] = [];
        const emitter = new AAEPEmitter({
            sendEvent: (e: Record<string, any>) => {
                events.push(e);
            },
            agentId: "test-agent",
        });

        emitter.awaitConfirmation({
            sessionId: "sess_test",
            action: "Call wire_settlement_payment",
            consequence: "Money leaves the account",
        });

        expect(events[0].risk_level).toBe("high");
        expect(events[0].irreversible).toBe(true);
        expect(events[0].default_decision).toBe("reject");
    });
});
