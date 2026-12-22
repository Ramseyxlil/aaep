// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
/**
 * AAEP event type definitions.
 *
 * Mirrors the shape of events emitted by AAEP producers. This file is the
 * structural contract between this subscriber and any conforming producer.
 *
 * See the AAEP specification chapter 4 for the canonical event schemas:
 * https://aaep-protocol.org/spec/04-event-types
 */

export type AAEPUrgency = "normal" | "critical";

export type AAEPRiskLevel = "low" | "medium" | "high";

export type AAEPDefaultDecision = "accept" | "reject";

export type AAEPEventType =
  | "aaep:agent.session.started"
  | "aaep:agent.session.completed"
  | "aaep:agent.session.errored"
  | "aaep:agent.session.cancelled"
  | "aaep:agent.state.changed"
  | "aaep:agent.progress.updated"
  | "aaep:agent.tool.invoked"
  | "aaep:agent.tool.completed"
  | "aaep:agent.output.streaming"
  | "aaep:agent.awaiting.confirmation"
  | "aaep:agent.awaiting.clarification"
  | "aaep:agent.handoff.requested";

/**
 * Added in 1.1.0 by ACP-0004. See Chapter 3 §3.4.6.
 *
 * `low`      little is being asked: routine progress, a state change
 * `standard` ordinary content requiring ordinary attention
 * `reduced`  the producer deliberately simplified this event's text
 */
export type CognitiveLoad = "low" | "standard" | "reduced";

/**
 * Common envelope fields present on every AAEP event.
 */
export interface AAEPEventEnvelope {
  type: AAEPEventType;
  session_id: string;
  event_id?: string;
  timestamp: string;
  urgency?: AAEPUrgency;
  /**
   * Added in 1.1.0 by ACP-0004. Recommended speech rate for this event's
   * text, in words per minute, 80 to 600. A hint: clamp it to what the
   * platform supports, never refuse an event over it, and never apply it in
   * preference to a rate the user set. Absent means no recommendation.
   * See Chapter 3 §3.4.5.
   */
  pace_wpm?: number;
  /**
   * Added in 1.1.0 by ACP-0004. How much this event asks of the person
   * receiving it, which is a different question from verbosity: verbosity
   * says how much text was written, this says how much work it is to take in.
   * `reduced` means the producer simplified the text, not that the event is
   * important. Absent means the producer has not assessed it, which is not
   * the same as "standard". See Chapter 3 §3.4.6.
   */
  cognitive_load?: CognitiveLoad;
  language?: string;
  summary_terse?: string;
  summary_normal?: string;
  summary_detailed?: string;
  reply_token?: string;
  producer?: {
    agent_id?: string;
    agent_name?: string;
    agent_version?: string;
    model?: string;
  };
}

/**
 * Structural type for any AAEP event. The envelope fields are guaranteed;
 * type-specific fields are optional and depend on the event type.
 */
export interface AAEPEvent extends AAEPEventEnvelope {
  [key: string]: unknown;
}

/**
 * Specifically-typed confirmation event for type-safe handlers.
 */
export interface AAEPConfirmationEvent extends AAEPEventEnvelope {
  type: "aaep:agent.awaiting.confirmation";
  reply_token: string;
  action: string;
  consequence?: string;
  risk_level?: AAEPRiskLevel;
  irreversible?: boolean;
  default_decision?: AAEPDefaultDecision;
  timeout_seconds?: number;
  [key: string]: unknown;
}

/**
 * Specifically-typed clarification event for type-safe handlers.
 */
/** One structured choice from a clarification event. */
export interface AAEPChoice {
  /** What the subscriber returns in the reply if this choice is selected. */
  value: string;
  /** Human-readable label shown to the user. */
  label: string;
}

/** What kinds of answer a producer says it can process. */
export type AAEPResponseKind =
  | "freetext"
  | "yes_no"
  | "multiple_choice"
  | "numeric";

export interface AAEPClarificationEvent extends AAEPEventEnvelope {
  type: "aaep:agent.awaiting.clarification";
  reply_token: string;
  question: string;
  /**
   * Structured choices, required by the schema when
   * accepted_response_kinds includes "multiple_choice".
   *
   * This component used to read a field called `options`, a string[], which
   * AAEP does not define: the protocol's field is `choices`, an array of
   * {value, label}. So the choices a conforming producer sent were never
   * displayed. `options` is still read as a fallback, because somebody may
   * have built against the component rather than the specification, and it
   * is deprecated.
   */
  choices?: AAEPChoice[];
  /** @deprecated Not an AAEP field. Use `choices`. */
  options?: string[];
  /** Kinds of answer the producer can process. */
  accepted_response_kinds?: AAEPResponseKind[];
  /** Applied if no reply arrives before the timeout. */
  default_response?: string;
  /** Extra context for the question. */
  context?: string;
  timeout_seconds?: number;
  [key: string]: unknown;
}

export type ConnectionStatus =
  | "idle"
  | "connecting"
  | "connected"
  | "disconnected"
  | "error"
  | "reconnecting";

export interface ReplyResult {
  success: boolean;
  error?: string;
}

/**
 * Type guard: is this event an awaiting.confirmation?
 */
export function isConfirmationEvent(
  event: AAEPEvent,
): event is AAEPConfirmationEvent {
  return event.type === "aaep:agent.awaiting.confirmation"
    && typeof event.reply_token === "string"
    && typeof event.action === "string";
}

/**
 * Type guard: is this event an awaiting.clarification?
 */
export function isClarificationEvent(
  event: AAEPEvent,
): event is AAEPClarificationEvent {
  return event.type === "aaep:agent.awaiting.clarification"
    && typeof event.reply_token === "string"
    && typeof event.question === "string";
}

/**
 * Should this event be announced via aria-live="assertive"?
 */
export function isCriticalEvent(event: AAEPEvent): boolean {
  if (event.urgency === "critical") return true;
  return (
    event.type === "aaep:agent.session.errored" ||
    event.type === "aaep:agent.awaiting.confirmation" ||
    event.type === "aaep:agent.awaiting.clarification" ||
    event.type === "aaep:agent.handoff.requested"
  );
}
