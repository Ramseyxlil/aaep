// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
/**
 * Public entry point for @aaep/web-subscriber-react.
 *
 * Re-exports the main component and supporting types so consumers can:
 *
 *     import {
 *         AAEPSubscriber,
 *         useAAEPEvents,
 *         type AAEPEvent,
 *         type AAEPSubscriberProps,
 *     } from "@aaep/web-subscriber-react";
 */

export { AAEPSubscriber } from "./AAEPSubscriber.js";
export type { AAEPSubscriberProps } from "./AAEPSubscriber.js";

export { useAAEPEvents } from "./useAAEPEvents.js";
export type {
  UseAAEPEventsOptions,
  UseAAEPEventsResult,
} from "./useAAEPEvents.js";

export type {
  AAEPClarificationEvent,
  AAEPConfirmationEvent,
  AAEPDefaultDecision,
  AAEPEvent,
  AAEPEventEnvelope,
  AAEPEventType,
  AAEPChoice,
  AAEPResponseKind,
  AAEPRiskLevel,
  AAEPUrgency,
  CognitiveLoad,
  ConnectionStatus,
  ReplyResult,
} from "./types.js";

export {
  isClarificationEvent,
  isConfirmationEvent,
  isCriticalEvent,
} from "./types.js";

// Exported so an application that consumes AAEP events over its own transport,
// rather than through useAAEPEvents, can run the same checks before rendering
// them. The hook runs them already.
export {
  CORE_EVENT_TYPES,
  MAX_EVENT_CHARS,
  MAX_JSON_DEPTH,
  MAX_JSON_WIDTH,
  checkEvent,
  parsePayload,
} from "./inbound.js";


/** Package metadata for runtime version checks. */
export const VERSION = "1.0.0";
export const AAEP_SPEC_VERSION = "1.0.0";
