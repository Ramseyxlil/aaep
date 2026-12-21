// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
//
// Tests for the type guards.
//
// isCriticalEvent decides whether a summary goes to aria-live="polite" or
// aria-live="assertive". Getting it wrong in one direction means an error
// waits behind a queue of progress updates; in the other it means every
// routine update interrupts whatever the user was reading.

import { describe, expect, it } from "vitest";
import {
  isClarificationEvent,
  isConfirmationEvent,
  isCriticalEvent,
} from "../src/types.js";
import type { AAEPEvent } from "../src/types.js";

function makeEvent(overrides: Partial<AAEPEvent> = {}): AAEPEvent {
  return {
    "@context": "https://aaep-protocol.org/context/v1",
    aaep_version: "1.0.0",
    type: "aaep:agent.session.started",
    event_id: "evt_8a3f5b22c91e4d7a",
    session_id: "sess_2c91a7b4d23f1e88",
    sequence_number: 0,
    timestamp: "2026-06-30T14:22:11.342Z",
    urgency: "normal",
    summary_normal: "Something happened.",
    ...overrides,
  } as AAEPEvent;
}

describe("isConfirmationEvent", () => {
  it("accepts a complete confirmation", () => {
    const event = makeEvent({
      type: "aaep:agent.awaiting.confirmation",
      reply_token: "rt_abc123",
      action: "Transfer 50000 NGN",
    } as Partial<AAEPEvent>);
    expect(isConfirmationEvent(event)).toBe(true);
  });

  it("rejects a confirmation with no reply token", () => {
    // Without a token there is nothing to reply to, so showing a dialog
    // would collect a decision that goes nowhere.
    const event = makeEvent({
      type: "aaep:agent.awaiting.confirmation",
      action: "Transfer 50000 NGN",
    } as Partial<AAEPEvent>);
    expect(isConfirmationEvent(event)).toBe(false);
  });

  it("rejects a confirmation with no action", () => {
    // A dialog that asks "accept?" without saying what cannot be answered.
    const event = makeEvent({
      type: "aaep:agent.awaiting.confirmation",
      reply_token: "rt_abc123",
    } as Partial<AAEPEvent>);
    expect(isConfirmationEvent(event)).toBe(false);
  });

  it("rejects a non-string reply token", () => {
    const event = makeEvent({
      type: "aaep:agent.awaiting.confirmation",
      reply_token: 123,
      action: "Transfer",
    } as unknown as Partial<AAEPEvent>);
    expect(isConfirmationEvent(event)).toBe(false);
  });

  it("rejects an ordinary event that happens to carry a reply token", () => {
    const event = makeEvent({
      reply_token: "rt_abc123",
      action: "Transfer",
    } as Partial<AAEPEvent>);
    expect(isConfirmationEvent(event)).toBe(false);
  });

  it("rejects a clarification", () => {
    const event = makeEvent({
      type: "aaep:agent.awaiting.clarification",
      reply_token: "rt_abc123",
      question: "Which account?",
    } as Partial<AAEPEvent>);
    expect(isConfirmationEvent(event)).toBe(false);
  });
});

describe("isClarificationEvent", () => {
  it("accepts a complete clarification", () => {
    const event = makeEvent({
      type: "aaep:agent.awaiting.clarification",
      reply_token: "rt_abc123",
      question: "Which account?",
    } as Partial<AAEPEvent>);
    expect(isClarificationEvent(event)).toBe(true);
  });

  it("rejects a clarification with no question", () => {
    const event = makeEvent({
      type: "aaep:agent.awaiting.clarification",
      reply_token: "rt_abc123",
    } as Partial<AAEPEvent>);
    expect(isClarificationEvent(event)).toBe(false);
  });

  it("rejects a clarification with no reply token", () => {
    const event = makeEvent({
      type: "aaep:agent.awaiting.clarification",
      question: "Which account?",
    } as Partial<AAEPEvent>);
    expect(isClarificationEvent(event)).toBe(false);
  });

  it("rejects a confirmation", () => {
    const event = makeEvent({
      type: "aaep:agent.awaiting.confirmation",
      reply_token: "rt_abc123",
      action: "Transfer",
    } as Partial<AAEPEvent>);
    expect(isClarificationEvent(event)).toBe(false);
  });
});

describe("isCriticalEvent", () => {
  it("treats critical urgency as critical whatever the type", () => {
    expect(isCriticalEvent(makeEvent({ urgency: "critical" }))).toBe(true);
  });

  it("treats a normal session start as not critical", () => {
    expect(isCriticalEvent(makeEvent())).toBe(false);
  });

  it.each([
    "aaep:agent.session.errored",
    "aaep:agent.awaiting.confirmation",
    "aaep:agent.awaiting.clarification",
    "aaep:agent.handoff.requested",
  ])("treats %s as critical even at normal urgency", (type) => {
    // A producer that mislabels the urgency must not cost the user the
    // interruption. These four always need one.
    const event = makeEvent({ type, urgency: "normal" } as Partial<AAEPEvent>);
    expect(isCriticalEvent(event)).toBe(true);
  });

  it.each([
    "aaep:agent.session.started",
    "aaep:agent.session.completed",
    "aaep:agent.session.cancelled",
    "aaep:agent.state.changed",
    "aaep:agent.progress.updated",
    "aaep:agent.tool.invoked",
    "aaep:agent.tool.completed",
    "aaep:agent.output.streaming",
  ])("treats %s as routine at normal urgency", (type) => {
    // Interrupting on every progress update would make the component
    // unusable with a screen reader.
    const event = makeEvent({ type, urgency: "normal" } as Partial<AAEPEvent>);
    expect(isCriticalEvent(event)).toBe(false);
  });

  it("treats an event with no urgency as routine", () => {
    const event = makeEvent();
    delete (event as Record<string, unknown>).urgency;
    expect(isCriticalEvent(event)).toBe(false);
  });
});
