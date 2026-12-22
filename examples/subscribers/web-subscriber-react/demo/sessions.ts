// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
/**
 * Recorded sessions the demo replays.
 *
 * These are AAEP events as a producer emits them, written out rather than
 * captured from a live run, so they can be read alongside the page. Each one
 * validates against the schemas; `tests/demo-sessions.test.ts` checks that,
 * because a demo showing non-conforming events teaches the wrong thing.
 *
 * The delays are the gaps a real session has. A demo that fires every event at
 * once shows nothing about what a screen reader experience is actually like,
 * which is the one thing a page can show that a code sample cannot.
 */

const CONTEXT = "https://aaep-protocol.org/context/v1";

const PRODUCER = {
  agent_id: "aaep-demo-producer",
  agent_version: "1.1.0",
  agent_name: "AAEP Demo Producer",
  model: "demo-model",
};

/** One event plus how long to wait before sending it. */
export interface RecordedEvent {
  /** Milliseconds after the previous event. */
  afterMs: number;
  event: Record<string, unknown>;
}

export interface RecordedSession {
  id: string;
  label: string;
  /** What this session is for, read out on the page. */
  description: string;
  events: RecordedEvent[];
}

function envelope(
  type: string,
  sessionId: string,
  sequence: number,
  rest: Record<string, unknown>,
): Record<string, unknown> {
  return {
    "@context": CONTEXT,
    aaep_version: "1.1.0",
    type,
    event_id: `evt_demo${String(sequence).padStart(12, "0")}`,
    session_id: sessionId,
    sequence_number: sequence,
    // A fixed timestamp. The page is static and the events are recorded, so a
    // timestamp that moves would suggest a live run that is not happening.
    timestamp: "2026-12-22T14:22:11.342Z",
    producer: { ...PRODUCER },
    ...rest,
  };
}

const TRANSFER = "sess_demo00000000transfer";
const CLARIFY = "sess_demo0000000clarify00";
const MULTILINGUAL = "sess_demo00000multilingual";

export const SESSIONS: RecordedSession[] = [
  {
    id: "transfer",
    label: "A confirmation before an irreversible action",
    description:
      "The agent is about to move money. AAEP's whole reason for existing is "
      + "that this moment reaches the user before it happens, not after. The "
      + "confirmation is announced assertively and the dialog takes focus.",
    events: [
      {
        afterMs: 0,
        event: envelope("aaep:agent.session.started", TRANSFER, 0, {
          urgency: "normal",
          cognitive_load: "low",
          summary_normal: "Starting: move money between your accounts.",
          request_text: "Move 50,000 naira from current to savings",
        }),
      },
      {
        afterMs: 900,
        event: envelope("aaep:agent.state.changed", TRANSFER, 1, {
          urgency: "normal",
          cognitive_load: "low",
          from_state: "idle",
          to_state: "thinking",
          summary_normal: "Checking your accounts.",
        }),
      },
      {
        afterMs: 1400,
        event: envelope("aaep:agent.tool.invoked", TRANSFER, 2, {
          urgency: "normal",
          cognitive_load: "standard",
          tool: "list_accounts",
          tool_call_id: "call_demo_0001",
          args_summary: "owner=you",
          risk_level: "low",
          irreversible: false,
          risk_assessed: true,
          summary_normal: "Looking up your accounts.",
        }),
      },
      {
        afterMs: 1100,
        event: envelope("aaep:agent.tool.completed", TRANSFER, 3, {
          urgency: "normal",
          cognitive_load: "standard",
          tool: "list_accounts",
          tool_call_id: "call_demo_0001",
          status: "success",
          result_summary: "Two accounts found.",
          duration_ms: 420,
          summary_normal: "Found two accounts.",
        }),
      },
      {
        afterMs: 1200,
        event: envelope("aaep:agent.awaiting.confirmation", TRANSFER, 4, {
          urgency: "critical",
          cognitive_load: "reduced",
          pace_wpm: 140,
          action: "Transfer 50,000 naira from current to savings",
          consequence:
            "The money moves immediately. Reversing it needs the bank.",
          reply_token: "rpl_demoTransfer0001",
          timeout_seconds: 300,
          default_decision: "reject",
          risk_level: "high",
          irreversible: true,
          summary_normal:
            "Confirmation required before the transfer goes through.",
        }),
      },
    ],
  },
  {
    id: "clarify",
    label: "A clarification the agent cannot answer for you",
    description:
      "The agent has stopped because it does not know which account you "
      + "meant. The question is announced with its choices numbered, and the "
      + "first choice takes focus so a keyboard user does not have to go "
      + "looking for the dialog.",
    events: [
      {
        afterMs: 0,
        event: envelope("aaep:agent.session.started", CLARIFY, 0, {
          urgency: "normal",
          cognitive_load: "low",
          summary_normal: "Starting: pay a bill.",
          request_text: "Pay the electricity bill from my account",
        }),
      },
      {
        afterMs: 900,
        event: envelope("aaep:agent.progress.updated", CLARIFY, 1, {
          urgency: "normal",
          cognitive_load: "low",
          progress_percent: 40,
          step_current: 2,
          step_total: 5,
          step_label: "Finding your accounts",
          summary_normal: "Step 2 of 5: finding your accounts.",
        }),
      },
      {
        afterMs: 1300,
        event: envelope("aaep:agent.awaiting.clarification", CLARIFY, 2, {
          urgency: "critical",
          cognitive_load: "reduced",
          pace_wpm: 140,
          question: "Which account should the bill come from?",
          context: "You have two accounts with this bank.",
          reply_token: "rpl_demoClarify0001",
          timeout_seconds: 300,
          accepted_response_kinds: ["multiple_choice", "freetext"],
          choices: [
            { value: "acct_7821", label: "Current account, ending 7821" },
            { value: "acct_3344", label: "Savings account, ending 3344" },
          ],
          default_response: "acct_7821",
          summary_normal: "The agent needs to know which account to use.",
        }),
      },
    ],
  },
  {
    id: "multilingual",
    label: "A session in Yoruba, with a speech rate hint",
    description:
      "The same protocol in a tonal language. Every event carries "
      + "pace_wpm: 130, the rate the multilingual extension recommends for "
      + "Yoruba, because tone perception takes processing time that a "
      + "syllable-timed language does not demand. A browser subscriber cannot "
      + "set a screen reader's rate, so the value is carried for a host "
      + "application to use; a native subscriber applies it.",
    events: [
      {
        afterMs: 0,
        event: envelope("aaep:agent.session.started", MULTILINGUAL, 0, {
          urgency: "normal",
          cognitive_load: "low",
          pace_wpm: 130,
          localization_hints: {
            primary_language: "yo-NG",
            text_direction: "ltr",
            available_languages: ["yo-NG", "en-NG"],
            fallback_chain: ["yo-NG", "en-NG", "en"],
          },
          summary_normal: "Bẹ̀rẹ̀ sí í ṣiṣẹ́: fi owó ránṣẹ́.",
          request_text: "Fi ẹgbàárùn-ún naira ránṣẹ́ sí àkàǹtì ìfowópamọ́",
        }),
      },
      {
        afterMs: 1100,
        event: envelope("aaep:agent.state.changed", MULTILINGUAL, 1, {
          urgency: "normal",
          cognitive_load: "low",
          pace_wpm: 130,
          localization_hints: {
            primary_language: "yo-NG",
            text_direction: "ltr",
          },
          from_state: "idle",
          to_state: "thinking",
          summary_normal: "Mo ń ṣàyẹ̀wò àwọn àkàǹtì rẹ.",
        }),
      },
      {
        afterMs: 1400,
        event: envelope("aaep:agent.session.completed", MULTILINGUAL, 2, {
          urgency: "normal",
          cognitive_load: "low",
          pace_wpm: 130,
          localization_hints: {
            primary_language: "yo-NG",
            text_direction: "ltr",
          },
          outcome: "success",
          duration_seconds: 4,
          events_emitted: 3,
          summary_normal: "Ti parí. Owó ti lọ sí àkàǹtì ìfowópamọ́.",
        }),
      },
    ],
  },
];
