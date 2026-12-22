// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
/**
 * The demo page's recorded sessions are conforming AAEP events.
 *
 * The demo is the first thing many people will see of this protocol, and a
 * demo showing non-conforming events teaches the wrong thing: somebody copies
 * what the page shows and builds a producer that no subscriber can read.
 *
 * These are checked against the subscriber's own structural guard, which is
 * what a real subscriber runs. They are not checked against the JSON Schemas
 * here, because that would need a validator and the schemas bundled into this
 * package; `conformance/tests/` does that for the specification's own
 * examples, and these sessions are built from the same shapes.
 */

import { describe, it, expect } from "vitest";

import { SESSIONS } from "../demo/sessions.js";
import { checkEvent } from "../src/inbound.js";

const ALL_EVENTS = SESSIONS.flatMap((session) =>
  session.events.map((recorded) => ({
    session: session.id,
    event: recorded.event,
    afterMs: recorded.afterMs,
  })),
);


describe("the demo's recorded sessions", () => {

  it("has at least one session", () => {
    expect(SESSIONS.length).toBeGreaterThan(0);
  });

  it("gives every session an id, a label and a description", () => {
    for (const session of SESSIONS) {
      expect(session.id).toBeTruthy();
      expect(session.label).toBeTruthy();
      expect(session.description).toBeTruthy();
    }
  });

  it("uses a distinct id per session", () => {
    const ids = SESSIONS.map((s) => s.id);
    expect(new Set(ids).size).toBe(ids.length);
  });

  it.each(ALL_EVENTS.map((e, i) => [i, e] as const))(
    "event %i passes the subscriber's own structural check",
    (_index, { session, event }) => {
      const reason = checkEvent(event);
      expect(reason, `${session}: ${reason}`).toBeNull();
    },
  );

  it("numbers each session's events from zero, in order", () => {
    for (const session of SESSIONS) {
      const sequences = session.events.map(
        (recorded) => recorded.event.sequence_number,
      );
      expect(sequences).toEqual(sequences.map((_, index) => index));
    }
  });

  it("uses one session_id per session", () => {
    for (const session of SESSIONS) {
      const ids = new Set(
        session.events.map((recorded) => recorded.event.session_id),
      );
      expect(ids.size, `${session.id} spans ${ids.size} session ids`).toBe(1);
    }
  });

  it("leaves a gap between events, so the page shows a session not a dump", () => {
    // A demo that fires every event at once shows nothing about what a screen
    // reader experience is like, which is the one thing a page can show that
    // a code sample cannot.
    for (const session of SESSIONS) {
      const gaps = session.events.slice(1).map((r) => r.afterMs);
      for (const gap of gaps) {
        expect(gap, `${session.id} has a zero gap`).toBeGreaterThan(0);
      }
    }
  });

  it("marks every confirmation critical, irreversible and defaulting to reject", () => {
    const confirmations = ALL_EVENTS
      .map(({ event }) => event)
      .filter((e) => e.type === "aaep:agent.awaiting.confirmation");
    expect(confirmations.length).toBeGreaterThan(0);
    for (const event of confirmations) {
      expect(event.urgency).toBe("critical");
      expect(event.default_decision).toBe("reject");
      expect(event.irreversible).toBe(true);
    }
  });

  it("shows the 1.1.0 hint fields, since the demo is where they are seen", () => {
    const withPace = ALL_EVENTS.filter(({ event }) => "pace_wpm" in event);
    const withLoad = ALL_EVENTS.filter(({ event }) => "cognitive_load" in event);
    expect(withPace.length).toBeGreaterThan(0);
    expect(withLoad.length).toBeGreaterThan(0);
  });

  it("recommends 130 wpm for the Yoruba session", () => {
    // The multilingual extension's recommendation, which is the whole reason
    // pace_wpm exists. A demo claiming a different number would teach it
    // wrongly.
    const yoruba = SESSIONS.find((s) => s.id === "multilingual");
    expect(yoruba).toBeDefined();
    for (const recorded of yoruba!.events) {
      expect(recorded.event.pace_wpm).toBe(130);
    }
  });

  it("declares Yoruba in the localization hints of the Yoruba session", () => {
    const yoruba = SESSIONS.find((s) => s.id === "multilingual");
    const hints = yoruba!.events[0].event.localization_hints as
      | Record<string, unknown>
      | undefined;
    expect(hints?.primary_language).toBe("yo-NG");
  });

  it("never carries a real-looking credential", () => {
    // The demo is public. An args_summary that looks like a key teaches
    // somebody that putting one there is normal, and trips every scanner that
    // reads the page.
    const rendered = JSON.stringify(SESSIONS);
    for (const marker of ["sk-", "ghp_", "xox", "AKIA", "BEGIN RSA"]) {
      expect(rendered).not.toContain(marker);
    }
  });

  it("gives every clarification a reply token and a way to answer", () => {
    const clarifications = ALL_EVENTS
      .map(({ event }) => event)
      .filter((e) => e.type === "aaep:agent.awaiting.clarification");
    expect(clarifications.length).toBeGreaterThan(0);
    for (const event of clarifications) {
      expect(String(event.reply_token)).toMatch(/^rpl_[A-Za-z0-9]{1,64}$/);
      const choices = event.choices as unknown[] | undefined;
      const kinds = event.accepted_response_kinds as string[] | undefined;
      const answerable =
        (Array.isArray(choices) && choices.length > 0)
        || (Array.isArray(kinds)
            && (kinds.includes("freetext")
                || kinds.includes("yes_no")
                || kinds.includes("numeric")));
      expect(answerable, "a clarification with no way to answer it").toBe(true);
    }
  });
});
