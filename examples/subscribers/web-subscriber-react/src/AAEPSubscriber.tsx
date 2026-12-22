// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
/**
 * AAEPSubscriber: the main React component.
 *
 * Renders two ARIA live regions (polite + assertive) for screen reader
 * announcements, plus optional UI for the visible event log and
 * confirmation/clarification dialogs.
 *
 * Designed to be drop-in: import the component, pass an endpoint URL,
 * and it Just Works for AT users.
 */

import * as React from "react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useAAEPEvents } from "./useAAEPEvents.js";
import type {
  AAEPChoice,
  AAEPClarificationEvent,
  AAEPConfirmationEvent,
  AAEPEvent,
  ConnectionStatus,
} from "./types.js";
import {
  isClarificationEvent,
  isConfirmationEvent,
  isCriticalEvent,
} from "./types.js";

export interface AAEPSubscriberProps {
  /** AAEP producer base URL (required) */
  endpoint: string;
  /** Language preference order (default: ["en"]) */
  preferredLanguages?: string[];
  /** Render the visible event log next to live regions (default: false) */
  showEventLog?: boolean;
  /** Maximum events to retain in the visible log (default: 50) */
  maxLogEntries?: number;
  /** Auto-connect on mount (default: true) */
  autoStart?: boolean;
  /** Callback for connection state changes */
  onConnectionStatus?: (status: ConnectionStatus) => void;
  /** Callback for every received event */
  onEvent?: (event: AAEPEvent) => void;
  /** Visual theme (default: "auto") */
  theme?: "light" | "dark" | "auto";
  /** ms before showing a timeout warning to the user (default: 30000) */
  replyTimeout?: number;
  /** Optional className for the root container */
  className?: string;
}

interface PendingReply {
  event: AAEPConfirmationEvent | AAEPClarificationEvent;
  type: "confirmation" | "clarification";
}

/**
 * How long to leave the polite live region empty before putting a `reduced`
 * event into it.
 *
 * §3.4.6 says a subscriber SHOULD give such an event more room and does not
 * say how much. 150ms is long enough for a screen reader to register the
 * region as having changed rather than treating the new text as an edit to
 * what it was already reading, and short enough that nobody waits for it.
 * It is a starting point, not a finding: the right number comes from testing
 * with people who need it, which has not happened.
 */
const REDUCED_LOAD_GAP_MS = 150;

export function AAEPSubscriber(props: AAEPSubscriberProps): React.ReactElement {
  const {
    endpoint,
    preferredLanguages = ["en"],
    showEventLog = false,
    maxLogEntries = 50,
    autoStart = true,
    onConnectionStatus,
    onEvent,
    theme = "auto",
    replyTimeout = 30_000,
    className = "",
  } = props;

  const [politeText, setPoliteText] = useState("");
  const [assertiveText, setAssertiveText] = useState("");
  const [pendingReply, setPendingReply] = useState<PendingReply | null>(null);
  const acceptButtonRef = useRef<HTMLButtonElement | null>(null);

  const handleEvent = useCallback(
    (event: AAEPEvent) => {
      onEvent?.(event);
      const text = selectSummary(event, preferredLanguages);

      if (isConfirmationEvent(event)) {
        setPendingReply({ event, type: "confirmation" });
        setAssertiveText(
          `${text} Press A to accept, R to reject. ` +
          `Action: ${event.action}. ${event.consequence ?? ""}`,
        );
        return;
      }

      if (isClarificationEvent(event)) {
        setPendingReply({ event, type: "clarification" });
        // The question, then the choices numbered, then what kind of answer
        // is wanted. Somebody hearing "Which account?" and nothing else has
        // to go looking for the dialog to find out what the options are, and
        // the numbers are what lets them match what they heard to what they
        // then tab through.
        const choices = readChoices(event);
        const numbered = choices
          .map((choice, index) => `${index + 1}: ${choice.label}`)
          .join(", ");
        const kinds = event.accepted_response_kinds ?? [];
        const howToAnswer = numbered
          ? `Choices: ${numbered}.`
          : kinds.includes("yes_no")
            ? "Answer yes or no."
            : kinds.includes("numeric")
              ? "Answer with a number."
              : "Type an answer.";
        setAssertiveText(`${event.question} ${howToAnswer}`);
        return;
      }

      // Normal events go to polite; critical (errors, handoff) to assertive.
      if (text) {
        if (isCriticalEvent(event)) {
          setAssertiveText(text);
        } else if (event.cognitive_load === "reduced") {
          // §3.4.6: a `reduced` event should be given room rather than
          // stacked against the next announcement. The polite region is
          // aria-atomic, so a second update before a screen reader has read
          // the first replaces it, and a demanding announcement is exactly
          // the one that loses. Clearing the region first makes the new text
          // a distinct change rather than an edit to text that was still
          // being read.
          //
          // This is deliberately not the assertive region. `reduced` means
          // the producer simplified the text, not that the event is urgent,
          // and routing it to assertive would interrupt the user over
          // something that is not an interruption. §3.4.6 is explicit that
          // `urgency` is the field for importance.
          setPoliteText("");
          window.setTimeout(() => setPoliteText(text), REDUCED_LOAD_GAP_MS);
        } else {
          setPoliteText(text);
        }
      }
    },
    [preferredLanguages, onEvent],
  );

  const {
    events,
    status,
    sendReply,
    clearEvents,
  } = useAAEPEvents({
    endpoint,
    autoStart,
    onConnectionStatus,
    onEvent: handleEvent,
  });

  // Focus the Accept button when a confirmation arrives
  useEffect(() => {
    if (pendingReply !== null && pendingReply.type === "confirmation") {
      acceptButtonRef.current?.focus();
    }
  }, [pendingReply]);

  const handleAccept = useCallback(async () => {
    if (pendingReply === null || pendingReply.type !== "confirmation") return;
    const event = pendingReply.event as AAEPConfirmationEvent;
    setPendingReply(null);
    setAssertiveText("Accepted.");
    await sendReply(event.reply_token, "confirmation.reply", {
      decision: "accept",
    });
  }, [pendingReply, sendReply]);

  const handleReject = useCallback(async () => {
    if (pendingReply === null || pendingReply.type !== "confirmation") return;
    const event = pendingReply.event as AAEPConfirmationEvent;
    setPendingReply(null);
    setAssertiveText("Rejected.");
    await sendReply(event.reply_token, "confirmation.reply", {
      decision: "reject",
    });
  }, [pendingReply, sendReply]);

  const handleClarificationAnswer = useCallback(
    async (answer: string) => {
      if (pendingReply === null || pendingReply.type !== "clarification") return;
      const event = pendingReply.event as AAEPClarificationEvent;
      setPendingReply(null);

      // Confirmed back by label where there is one. A producer's value may be
      // "acct_7821" where the label was "Current account", and reading the
      // value back tells the user nothing about what they just chose.
      const choice = readChoices(event).find((c) => c.value === answer);
      setAssertiveText(`Answer sent: ${choice?.label ?? answer}`);

      await sendReply(event.reply_token, "clarification.reply", {
        response: answer,
      });
    },
    [pendingReply, sendReply],
  );

  // Keyboard shortcuts: A = accept, R = reject (only while confirmation pending)
  useEffect(() => {
    if (pendingReply === null || pendingReply.type !== "confirmation") {
      return undefined;
    }
    const handler = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement
          || e.target instanceof HTMLTextAreaElement) {
        return; // don't intercept typing into other inputs
      }
      const key = e.key.toLowerCase();
      if (key === "a") {
        e.preventDefault();
        void handleAccept();
      } else if (key === "r") {
        e.preventDefault();
        void handleReject();
      }
    };
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, [pendingReply, handleAccept, handleReject]);

  const rootClasses = [
    "aaep-subscriber",
    `aaep-theme-${theme}`,
    className,
  ].filter(Boolean).join(" ");

  return (
    <div className={rootClasses}>
      {/* === ARIA live regions === */}
      <div
        role="status"
        aria-live="polite"
        aria-atomic="true"
        className="aaep-live-region aaep-live-polite"
        id="aaep-polite-region"
      >
        {politeText}
      </div>
      <div
        role="status"
        aria-live="assertive"
        aria-atomic="true"
        className="aaep-live-region aaep-live-assertive"
        id="aaep-assertive-region"
      >
        {assertiveText}
      </div>

      {/* === Confirmation UI === */}
      {pendingReply !== null && pendingReply.type === "confirmation" && (
        <ConfirmationDialog
          event={pendingReply.event as AAEPConfirmationEvent}
          onAccept={handleAccept}
          onReject={handleReject}
          acceptButtonRef={acceptButtonRef}
          timeoutMs={replyTimeout}
        />
      )}

      {/* === Clarification UI === */}
      {pendingReply !== null && pendingReply.type === "clarification" && (
        <ClarificationDialog
          event={pendingReply.event as AAEPClarificationEvent}
          onAnswer={handleClarificationAnswer}
        />
      )}

      {/* === Optional event log === */}
      {showEventLog && (
        <EventLog
          events={events.slice(-maxLogEntries)}
          status={status}
          onClear={clearEvents}
        />
      )}
    </div>
  );
}


function ConfirmationDialog({
  event,
  onAccept,
  onReject,
  acceptButtonRef,
  timeoutMs,
}: {
  event: AAEPConfirmationEvent;
  onAccept: () => void;
  onReject: () => void;
  acceptButtonRef: React.RefObject<HTMLButtonElement | null>;
  timeoutMs: number;
}): React.ReactElement {
  const [remaining, setRemaining] = useState<number>(
    Math.min(timeoutMs / 1000, event.timeout_seconds ?? 300),
  );

  // The dialog says "Auto-rejects in 2:30", so it has to actually reject
  // when the countdown runs out. Leaving the dialog open past zero would
  // leave a user who reads slowly, or who stepped away, looking at a
  // promise the component never kept, with the agent still waiting.
  useEffect(() => {
    const interval = window.setInterval(() => {
      setRemaining((r) => {
        const next = Math.max(0, r - 1);
        if (next === 0 && r > 0) {
          onReject();
        }
        return next;
      });
    }, 1000);
    return () => window.clearInterval(interval);
  }, [onReject]);

  const minutes = Math.floor(remaining / 60);
  const seconds = Math.floor(remaining % 60);
  const timeText = `${minutes}:${seconds.toString().padStart(2, "0")}`;

  return (
    <div
      className="aaep-dialog aaep-confirmation"
      role="dialog"
      aria-modal="true"
      aria-labelledby="aaep-confirmation-title"
      aria-describedby="aaep-confirmation-description"
    >
      <h2 id="aaep-confirmation-title" className="aaep-dialog-title">
        Confirm: {event.action}
      </h2>
      <p id="aaep-confirmation-description" className="aaep-dialog-body">
        {event.consequence ?? "This action will be performed."}
      </p>
      <div className="aaep-dialog-actions">
        <button
          ref={acceptButtonRef}
          onClick={onAccept}
          className="aaep-button aaep-button-accept"
          aria-label="Accept this action"
        >
          Accept (A)
        </button>
        <button
          onClick={onReject}
          className="aaep-button aaep-button-reject"
          aria-label="Reject this action"
        >
          Reject (R)
        </button>
      </div>
      <p className="aaep-dialog-timeout" aria-live="polite">
        Auto-rejects in {timeText}
      </p>
    </div>
  );
}


/**
 * Read the choices a clarification event offers, as {value, label}.
 *
 * `choices` is AAEP's field. `options`, a string[], is not: this component
 * used to read only that, so the choices a conforming producer sent were
 * never displayed. It is still read as a fallback, because somebody may have
 * built against this component rather than the specification, and a silent
 * change would break them with no message.
 *
 * A choice missing either half is dropped. A button with no label is a button
 * nobody can identify, and a choice with no value has nothing to send.
 */
function readChoices(event: AAEPClarificationEvent): AAEPChoice[] {
  if (Array.isArray(event.choices)) {
    return event.choices.filter(
      (choice): choice is AAEPChoice =>
        typeof choice === "object"
        && choice !== null
        && typeof (choice as AAEPChoice).value === "string"
        && (choice as AAEPChoice).value.length > 0
        && typeof (choice as AAEPChoice).label === "string"
        && (choice as AAEPChoice).label.length > 0,
    );
  }
  if (Array.isArray(event.options)) {
    // The deprecated shape. The string is both the value and the label.
    return event.options
      .filter((option): option is string => typeof option === "string" && option.length > 0)
      .map((option) => ({ value: option, label: option }));
  }
  return [];
}

/** Whether the producer will take a free-form answer. */
function acceptsFreeText(
  event: AAEPClarificationEvent,
  choices: AAEPChoice[],
): boolean {
  const kinds = event.accepted_response_kinds;
  if (Array.isArray(kinds) && kinds.length > 0) {
    return kinds.includes("freetext") || kinds.includes("numeric");
  }
  // No kinds declared. With no choices there is nothing else a user could
  // answer with, so the field is offered rather than leaving them stuck in
  // front of a question with no way to answer it.
  return choices.length === 0;
}


function ClarificationDialog({
  event,
  onAnswer,
}: {
  event: AAEPClarificationEvent;
  onAnswer: (answer: string) => void;
}): React.ReactElement {
  const choices = readChoices(event);
  const freeText = acceptsFreeText(event, choices);
  const kinds = event.accepted_response_kinds ?? [];
  const yesNo = kinds.includes("yes_no");
  const numeric = kinds.includes("numeric") && !kinds.includes("freetext");

  const [draft, setDraft] = useState("");
  const firstControlRef = useRef<HTMLButtonElement | HTMLInputElement | null>(null);

  // Focus moves to the first control when the question appears. A keyboard
  // user who has to go looking for the dialog is a keyboard user who misses
  // the timeout, and a screen reader user gets the dialog's label read on
  // focus whether or not the live region announcement reached them.
  useEffect(() => {
    firstControlRef.current?.focus();
  }, [event.event_id]);

  const submitDraft = useCallback(() => {
    const answer = draft.trim();
    if (answer.length === 0) return;
    onAnswer(answer);
  }, [draft, onAnswer]);

  const describedBy = event.context
    ? "aaep-clarification-context"
    : undefined;

  return (
    <div
      className="aaep-dialog aaep-clarification"
      role="dialog"
      aria-modal="true"
      aria-labelledby="aaep-clarification-title"
      aria-describedby={describedBy}
    >
      <h2 id="aaep-clarification-title" className="aaep-dialog-title">
        {event.question}
      </h2>

      {event.context ? (
        <p id="aaep-clarification-context" className="aaep-dialog-body">
          {event.context}
        </p>
      ) : null}

      {choices.length > 0 ? (
        <ul className="aaep-options-list">
          {choices.map((choice, index) => (
            <li key={choice.value}>
              <button
                ref={index === 0 ? (firstControlRef as React.Ref<HTMLButtonElement>) : undefined}
                type="button"
                onClick={() => onAnswer(choice.value)}
                className="aaep-button aaep-button-option"
                // No aria-label. The visible text is "1. Savings", and that
                // is exactly what the accessible name should be: the
                // announcement just said "Choices: 1: Savings", and an
                // aria-label of "Savings" alone would take away the number
                // the user needs to match the two.
              >
                {index + 1}. {choice.label}
              </button>
            </li>
          ))}
        </ul>
      ) : null}

      {yesNo && choices.length === 0 ? (
        <div className="aaep-dialog-actions">
          <button
            ref={firstControlRef as React.Ref<HTMLButtonElement>}
            type="button"
            onClick={() => onAnswer("yes")}
            className="aaep-button aaep-button-option"
          >
            Yes
          </button>
          <button
            type="button"
            onClick={() => onAnswer("no")}
            className="aaep-button aaep-button-option"
          >
            No
          </button>
        </div>
      ) : null}

      {freeText ? (
        <div className="aaep-clarification-freetext">
          <label
            htmlFor="aaep-clarification-input"
            className="aaep-clarification-label"
          >
            {choices.length > 0 ? "Or type an answer" : "Your answer"}
          </label>
          <input
            ref={
              choices.length === 0 && !yesNo
                ? (firstControlRef as React.Ref<HTMLInputElement>)
                : undefined
            }
            id="aaep-clarification-input"
            // inputMode rather than type="number": a number input swallows
            // arrow keys and offers spinners that are awkward with a screen
            // reader, and the producer wants a string back either way.
            inputMode={numeric ? "numeric" : "text"}
            type="text"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                submitDraft();
              }
            }}
            className="aaep-clarification-input"
            autoComplete="off"
          />
          <button
            type="button"
            onClick={submitDraft}
            disabled={draft.trim().length === 0}
            className="aaep-button aaep-button-accept"
          >
            Send answer
          </button>
        </div>
      ) : null}

      {choices.length === 0 && !freeText && !yesNo ? (
        <p className="aaep-dialog-body">
          {/* A producer that accepts only multiple_choice and offers no
              choices has asked a question nobody can answer. Saying so beats
              an empty dialog. */}
          This question offers no way to answer it. The agent will use its own
          default{event.default_response ? `, ${event.default_response}` : ""}.
        </p>
      ) : null}
    </div>
  );
}


function EventLog({
  events,
  status,
  onClear,
}: {
  events: AAEPEvent[];
  status: ConnectionStatus;
  onClear: () => void;
}): React.ReactElement {
  return (
    <details className="aaep-event-log">
      <summary>
        AAEP Event Log ({events.length}, status: {status})
        <button
          onClick={onClear}
          aria-label="Clear event log"
          className="aaep-log-clear"
        >
          Clear
        </button>
      </summary>
      <ul className="aaep-log-list">
        {events.map((event, i) => (
          <li key={i} className={`aaep-log-entry aaep-log-${event.urgency ?? "normal"}`}>
            <code className="aaep-log-type">{event.type}</code>
            <span className="aaep-log-summary">
              {event.summary_normal ?? ""}
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}


// Helpers

function selectSummary(event: AAEPEvent, preferredLanguages: string[]): string {
  const eventLang = typeof event.language === "string" ? event.language: "en";
  if (preferredLanguages.includes(eventLang) && event.summary_normal) {
    return event.summary_normal;
  }
  // Note: translation lookup would happen on the producer side; in the
  // browser we just render what's provided. See README for the full design.
  return event.summary_normal ?? "";
}
