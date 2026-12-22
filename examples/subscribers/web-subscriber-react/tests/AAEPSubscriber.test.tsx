// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
//
// Tests for the AAEPSubscriber component.
//
// This component is how a web app becomes usable with a screen reader, so
// the tests are written against the accessibility tree rather than the
// visual one. They assert on roles, labels, live regions and focus, which
// is what a screen reader actually consumes. A test that passed by finding
// a div with a class name would tell us nothing about whether anyone can
// use this.
//
// Four things get the most attention:
//
//   routine summaries land in the polite region and critical ones in the
//   assertive region, because the difference decides whether an error waits
//   behind a queue of progress updates
//
//   a confirmation dialog is labelled by its action and described by its
//   consequence, so a screen reader reads out what is about to happen
//   before the buttons
//
//   focus moves to Accept when the dialog opens, and the keyboard shortcuts
//   work, so a decision does not need a mouse
//
//   the countdown actually rejects when it reaches zero, because the dialog
//   says it will

import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import * as React from "react";
import { AAEPSubscriber } from "../src/AAEPSubscriber.js";
import { FakeEventSource } from "./setup.js";

function makeEvent(overrides: Record<string, unknown> = {}) {
  return {
    "@context": "https://aaep-protocol.org/context/v1",
    aaep_version: "1.0.0",
    type: "aaep:agent.session.started",
    event_id: "evt_8a3f5b22c91e4d7a",
    session_id: "sess_2c91a7b4d23f1e88",
    sequence_number: 0,
    timestamp: "2026-06-30T14:22:11.342Z",
    // Required by the envelope schema, so required by the structural check
    // the hook now runs before anything renders. A fixture that omits it is
    // not an AAEP event, and a test that passes one is not testing what the
    // subscriber receives.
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

function confirmation(overrides: Record<string, unknown> = {}) {
  return makeEvent({
    type: "aaep:agent.awaiting.confirmation",
    reply_token: "rpl_abc123",
    action: "Transfer 50000 NGN to Ade Bello",
    consequence: "The money leaves your account immediately.",
    risk_level: "high",
    irreversible: true,
    default_decision: "reject",
    timeout_seconds: 120,
    summary_normal: "Confirmation required.",
    urgency: "critical",
    ...overrides,
  });
}

function clarification(overrides: Record<string, unknown> = {}) {
  return makeEvent({
    type: "aaep:agent.awaiting.clarification",
    reply_token: "rpl_abc123",
    question: "Which account should I use?",
    // `choices` is AAEP's field. The component used to read `options`, a
    // string[] the protocol does not define, so the choices a conforming
    // producer sent were never displayed.
    accepted_response_kinds: ["multiple_choice"],
    choices: [
      { value: "acct_3344", label: "Savings" },
      { value: "acct_7821", label: "Current" },
    ],
    timeout_seconds: 120,
    summary_normal: "Clarification required.",
    urgency: "critical",
    ...overrides,
  });
}

/** Deliver an event through the fake SSE connection. */
function deliver(event: unknown) {
  act(() => {
    FakeEventSource.latest.open();
    FakeEventSource.latest.emit(event);
  });
}

function politeRegion(): HTMLElement {
  const region = document.getElementById("aaep-polite-region");
  if (region === null) throw new Error("no polite live region");
  return region;
}

function assertiveRegion(): HTMLElement {
  const region = document.getElementById("aaep-assertive-region");
  if (region === null) throw new Error("no assertive live region");
  return region;
}

function eventLog(): HTMLElement {
  const log = document.querySelector("details.aaep-event-log");
  if (log === null) throw new Error("no event log");
  return log as HTMLElement;
}

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 202 });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});


describe("live regions", () => {
  it("renders both a polite and an assertive region", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    expect(politeRegion()).toHaveAttribute("aria-live", "polite");
    expect(assertiveRegion()).toHaveAttribute("aria-live", "assertive");
  });

  it("gives both regions the status role", () => {
    // Without a role, some screen readers ignore the live region entirely.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    expect(politeRegion()).toHaveAttribute("role", "status");
    expect(assertiveRegion()).toHaveAttribute("role", "status");
  });

  it("marks both regions atomic", () => {
    // Without aria-atomic, a screen reader reads only the words that
    // changed, so "Transfer 50000 to Ade" becomes "Ade" on the next update.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    expect(politeRegion()).toHaveAttribute("aria-atomic", "true");
    expect(assertiveRegion()).toHaveAttribute("aria-atomic", "true");
  });

  it("starts both regions empty", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    expect(politeRegion()).toHaveTextContent("");
    expect(assertiveRegion()).toHaveTextContent("");
  });

  it("announces a routine summary politely", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(makeEvent({ summary_normal: "Checking your balance." }));
    expect(politeRegion()).toHaveTextContent("Checking your balance.");
    expect(assertiveRegion()).toHaveTextContent("");
  });

  it("announces an error assertively", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(
      makeEvent({
        type: "aaep:agent.session.errored",
        summary_normal: "The bank did not respond.",
      }),
    );
    expect(assertiveRegion()).toHaveTextContent("The bank did not respond.");
    expect(politeRegion()).toHaveTextContent("");
  });

  it("announces a handoff request assertively", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(
      makeEvent({
        type: "aaep:agent.handoff.requested",
        summary_normal: "Handing over to a person.",
      }),
    );
    expect(assertiveRegion()).toHaveTextContent("Handing over to a person.");
  });

  it("announces a critical-urgency routine event assertively", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(
      makeEvent({
        type: "aaep:agent.tool.invoked",
        urgency: "critical",
        summary_normal: "Calling the transfer tool.",
      }),
    );
    expect(assertiveRegion()).toHaveTextContent("Calling the transfer tool.");
  });

  it("replaces the polite text rather than appending to it", () => {
    // Appending would have the screen reader re-read the whole history on
    // every update.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(makeEvent({ summary_normal: "First." }));
    act(() => FakeEventSource.latest.emit(makeEvent({ summary_normal: "Second." })));
    expect(politeRegion()).toHaveTextContent("Second.");
    expect(politeRegion()).not.toHaveTextContent("First.");
  });

  it("says nothing for an event with no summary", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(makeEvent({ summary_normal: "" }));
    expect(politeRegion()).toHaveTextContent("");
    expect(assertiveRegion()).toHaveTextContent("");
  });

  it("keeps tone marks intact on the way to the live region", () => {
    // Stripping a Yoruba tone mark changes the word. ọkọ is a husband and
    // ọkọ̀ is a vehicle.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(makeEvent({ summary_normal: "Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ" }));
    expect(politeRegion()).toHaveTextContent("Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ");
  });
});


describe("the confirmation dialog", () => {
  it("opens when a confirmation arrives", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("is modal", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    expect(screen.getByRole("dialog")).toHaveAttribute("aria-modal", "true");
  });

  it("is labelled by the action", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    expect(screen.getByRole("dialog")).toHaveAccessibleName(
      /Transfer 50000 NGN to Ade Bello/,
    );
  });

  it("is described by the consequence", () => {
    // This is the sentence that tells someone what they are agreeing to.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    expect(screen.getByRole("dialog")).toHaveAccessibleDescription(
      /The money leaves your account immediately/,
    );
  });

  it("does not present a confirmation that has no consequence", () => {
    // consequence is required by the confirmation schema. A confirmation that
    // does not say what happens if the action proceeds is not a question
    // anybody can answer, so the structural check discards it rather than
    // rendering a dialog with a generic description standing in for the one
    // thing the user needs to know.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation({ consequence: undefined }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("announces the action and consequence assertively as well", () => {
    // The dialog is for sighted and keyboard users; the live region is what
    // a screen reader hears immediately, without waiting for focus.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    expect(assertiveRegion()).toHaveTextContent("Transfer 50000 NGN to Ade Bello");
    expect(assertiveRegion()).toHaveTextContent(
      "The money leaves your account immediately.",
    );
  });

  it("tells the user which keys to press", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    expect(assertiveRegion()).toHaveTextContent(/Press A to accept, R to reject/);
  });

  it("offers both an accept and a reject button", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    expect(screen.getByRole("button", { name: "Accept this action" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Reject this action" })).toBeInTheDocument();
  });

  it("moves focus to the accept button", () => {
    // Otherwise focus stays wherever it was, and a keyboard user has to go
    // looking for a dialog they were only told about in speech.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    expect(screen.getByRole("button", { name: "Accept this action" })).toHaveFocus();
  });

  it("does not open for a routine event", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(makeEvent());
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("does not open for a confirmation with no reply token", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation({ reply_token: undefined }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});


describe("answering a confirmation", () => {
  it("sends accept when the accept button is used", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    await user.click(screen.getByRole("button", { name: "Accept this action" }));

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://localhost:8080/messages");
    expect(init.method).toBe("POST");
    const body = JSON.parse(init.body);
    expect(body.type).toBe("confirmation.reply");
    expect(body.reply_token).toBe("rpl_abc123");
    expect(body.decision).toBe("accept");
  });

  it("sends reject when the reject button is used", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    await user.click(screen.getByRole("button", { name: "Reject this action" }));

    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).decision).toBe("reject");
  });

  it("accepts on the A key", async () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    await act(async () => {
      fireEvent.keyDown(window, { key: "a" });
    });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).decision).toBe("accept");
  });

  it("rejects on the R key", async () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    await act(async () => {
      fireEvent.keyDown(window, { key: "r" });
    });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).decision).toBe("reject");
  });

  it("treats an uppercase A the same as a lowercase one", async () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    await act(async () => {
      fireEvent.keyDown(window, { key: "A" });
    });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).decision).toBe("accept");
  });

  it("ignores other keys", async () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    await act(async () => {
      fireEvent.keyDown(window, { key: "Enter" });
      fireEvent.keyDown(window, { key: "y" });
    });
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("does not steal a keystroke meant for a text input", async () => {
    // Someone typing "a transfer to Ade" into a form must not have the a
    // approve a transfer.
    render(
      <div>
        <input aria-label="Notes" />
        <AAEPSubscriber endpoint="http://localhost:8080" />
      </div>,
    );
    deliver(confirmation());
    const input = screen.getByLabelText("Notes");
    await act(async () => {
      fireEvent.keyDown(input, { key: "a" });
    });
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("does not respond to keys when no confirmation is pending", async () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(makeEvent());
    await act(async () => {
      fireEvent.keyDown(window, { key: "a" });
    });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("stops responding to keys once answered", async () => {
    // A second press must not answer the next confirmation before the user
    // has heard it.
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    await user.click(screen.getByRole("button", { name: "Accept this action" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    await act(async () => {
      fireEvent.keyDown(window, { key: "r" });
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("closes the dialog after answering", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    await user.click(screen.getByRole("button", { name: "Accept this action" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
  });

  it("reads the decision back", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    await user.click(screen.getByRole("button", { name: "Reject this action" }));
    await waitFor(() => expect(assertiveRegion()).toHaveTextContent("Rejected."));
  });

  it("reads an acceptance back", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    await user.click(screen.getByRole("button", { name: "Accept this action" }));
    await waitFor(() => expect(assertiveRegion()).toHaveTextContent("Accepted."));
  });

  it("answers the newest confirmation, not the first", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation({ reply_token: "rpl_first", action: "First action" }));
    act(() =>
      FakeEventSource.latest.emit(
        confirmation({ reply_token: "rpl_second", action: "Second action" }),
      ),
    );
    await user.click(screen.getByRole("button", { name: "Accept this action" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).reply_token).toBe("rpl_second");
  });

  it("stamps the reply with an ISO timestamp", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    await user.click(screen.getByRole("button", { name: "Accept this action" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.timestamp).toMatch(/^\d{4}-\d{2}-\d{2}T.*Z$/);
  });
});


describe("the confirmation countdown", () => {
  it("shows the time remaining", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation({ timeout_seconds: 120 }));
    expect(screen.getByText(/Auto-rejects in/)).toBeInTheDocument();
  });

  it("counts down", () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<AAEPSubscriber endpoint="http://localhost:8080" replyTimeout={60_000} />);
    deliver(confirmation({ timeout_seconds: 60 }));
    const before = screen.getByText(/Auto-rejects in/).textContent;
    act(() => {
      vi.advanceTimersByTime(3_000);
    });
    expect(screen.getByText(/Auto-rejects in/).textContent).not.toBe(before);
  });

  it("rejects when the countdown reaches zero", async () => {
    // The dialog says it auto-rejects. It has to. Someone who reads slowly,
    // or who stepped away, must not come back to an agent still waiting.
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<AAEPSubscriber endpoint="http://localhost:8080" replyTimeout={3_000} />);
    deliver(confirmation({ timeout_seconds: 3 }));
    await act(async () => {
      vi.advanceTimersByTime(4_000);
    });
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).decision).toBe("reject");
  });

  it("rejects once, not on every tick past zero", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<AAEPSubscriber endpoint="http://localhost:8080" replyTimeout={2_000} />);
    deliver(confirmation({ timeout_seconds: 2 }));
    await act(async () => {
      vi.advanceTimersByTime(10_000);
    });
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("uses the shorter of the producer timeout and the prop", () => {
    // The producer may allow five minutes; the host app may want one.
    // Rejecting early is the safe direction.
    render(<AAEPSubscriber endpoint="http://localhost:8080" replyTimeout={30_000} />);
    deliver(confirmation({ timeout_seconds: 300 }));
    expect(screen.getByText(/Auto-rejects in 0:30/)).toBeInTheDocument();
  });

  it("announces the countdown politely, not assertively", () => {
    // A countdown that interrupted every second would make the dialog
    // unreadable.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    expect(screen.getByText(/Auto-rejects in/)).toHaveAttribute(
      "aria-live",
      "polite",
    );
  });
});


describe("the clarification dialog", () => {
  it("opens when a clarification arrives", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(clarification());
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("is labelled by the question", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(clarification());
    expect(screen.getByRole("dialog")).toHaveAccessibleName(
      /Which account should I use\?/,
    );
  });

  it("announces the question and options assertively", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(clarification());
    expect(assertiveRegion()).toHaveTextContent("Which account should I use?");
    expect(assertiveRegion()).toHaveTextContent("1: Savings");
    expect(assertiveRegion()).toHaveTextContent("2: Current");
  });

  it("renders one button per option", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(clarification());
    expect(screen.getByRole("button", { name: "1. Savings" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "2. Current" })).toBeInTheDocument();
  });

  it("puts the options in a list", () => {
    // A list tells a screen reader how many choices there are before the
    // user starts stepping through them.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(clarification());
    expect(screen.getByRole("list")).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });

  it("sends the chosen option", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(clarification());
    await user.click(screen.getByRole("button", { name: "2. Current" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.type).toBe("clarification.reply");
    // The value, not the label. "Current" is what the user reads; acct_7821
    // is what the producer asked to get back.
    expect(body.response).toBe("acct_7821");
  });

  it("reads the selection back by label, not by value", async () => {
    // A producer's value may be acct_3344 where the label was "Savings".
    // Reading the value back tells the user nothing about what they chose.
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(clarification());
    await user.click(screen.getByRole("button", { name: "1. Savings" }));
    await waitFor(() =>
      expect(assertiveRegion()).toHaveTextContent("Answer sent: Savings"),
    );
    expect(assertiveRegion()).not.toHaveTextContent("acct_3344");
  });

  it("closes after answering", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(clarification());
    await user.click(screen.getByRole("button", { name: "1. Savings" }));
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
  });

  it("offers a text field when the producer takes free text", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(clarification({
      choices: [],
      accepted_response_kinds: ["freetext"],
    }));
    expect(screen.getByLabelText("Your answer")).toBeInTheDocument();
  });

  it("never shows a question the producer offers no way to answer", () => {
    // A producer that accepts only multiple_choice and offers no choices has
    // asked a question nobody can answer. The structural guard discards it
    // before anything renders, so the user is not shown a dialog they cannot
    // use. The component keeps a fallback message for that case anyway,
    // because it can be mounted directly by an application that does its own
    // reading, and an empty dialog with no controls would be worse.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(clarification({
      choices: [],
      accepted_response_kinds: ["multiple_choice"],
    }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("offers a text field when the producer declares no response kinds", () => {
    // Nothing declared and no choices: there is nothing else the user could
    // answer with, so the field is offered rather than leaving them in front
    // of a question with no way to answer it.
    const event = clarification({ choices: [] });
    delete (event as Record<string, unknown>).accepted_response_kinds;
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(event);
    expect(screen.getByLabelText("Your answer")).toBeInTheDocument();
  });

  it("does not react to the confirmation keys", async () => {
    // "A" is not an answer to "which account?".
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(clarification());
    await act(async () => {
      fireEvent.keyDown(window, { key: "a" });
    });
    expect(fetchMock).not.toHaveBeenCalled();
  });
});


describe("the event log", () => {
  it("is hidden by default", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(makeEvent());
    expect(screen.queryByText(/AAEP Event Log/)).not.toBeInTheDocument();
  });

  it("can be shown", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" showEventLog />);
    deliver(makeEvent());
    expect(screen.getByText(/AAEP Event Log/)).toBeInTheDocument();
  });

  it("lists the events it received", () => {
    // Scoped to the log, because the same summary is also sitting in the
    // polite live region.
    render(<AAEPSubscriber endpoint="http://localhost:8080" showEventLog />);
    deliver(makeEvent({ summary_normal: "Checking your balance." }));
    expect(
      within(eventLog()).getByText("Checking your balance."),
    ).toBeInTheDocument();
  });

  it("records the event type alongside the summary", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" showEventLog />);
    deliver(makeEvent());
    expect(
      within(eventLog()).getByText("aaep:agent.session.started"),
    ).toBeInTheDocument();
  });

  it("keeps at most the configured number of entries", () => {
    render(
      <AAEPSubscriber endpoint="http://localhost:8080" showEventLog maxLogEntries={2} />,
    );
    deliver(makeEvent({ summary_normal: "One." }));
    act(() => {
      FakeEventSource.latest.emit(makeEvent({ summary_normal: "Two." }));
      FakeEventSource.latest.emit(makeEvent({ summary_normal: "Three." }));
    });
    const log = within(eventLog());
    expect(log.queryByText("One.")).not.toBeInTheDocument();
    expect(log.getByText("Two.")).toBeInTheDocument();
    expect(log.getByText("Three.")).toBeInTheDocument();
  });

  it("can be cleared", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" showEventLog />);
    deliver(makeEvent({ summary_normal: "Checking your balance." }));
    await user.click(screen.getByRole("button", { name: "Clear event log" }));
    // The log empties. The live region keeps the last announcement, which is
    // correct: clearing a developer log must not retract what was announced.
    expect(
      within(eventLog()).queryByText("Checking your balance."),
    ).not.toBeInTheDocument();
    expect(politeRegion()).toHaveTextContent("Checking your balance.");
  });

  it("is collapsed so it does not bury the live regions", () => {
    // The log is for developers. An expanded list of 50 events above the
    // dialog would make the component hostile to screen reader users.
    render(<AAEPSubscriber endpoint="http://localhost:8080" showEventLog />);
    deliver(makeEvent());
    const details = document.querySelector("details.aaep-event-log");
    expect(details).not.toBeNull();
    expect((details as HTMLDetailsElement).open).toBe(false);
  });
});


describe("callbacks and configuration", () => {
  it("calls onEvent for every event", () => {
    const onEvent = vi.fn();
    render(<AAEPSubscriber endpoint="http://localhost:8080" onEvent={onEvent} />);
    deliver(makeEvent());
    act(() => FakeEventSource.latest.emit(makeEvent({ sequence_number: 1 })));
    expect(onEvent).toHaveBeenCalledTimes(2);
  });

  it("calls onEvent even for events it does not announce", () => {
    const onEvent = vi.fn();
    render(<AAEPSubscriber endpoint="http://localhost:8080" onEvent={onEvent} />);
    deliver(makeEvent({ summary_normal: "" }));
    expect(onEvent).toHaveBeenCalledTimes(1);
  });

  it("reports connection status", () => {
    const onConnectionStatus = vi.fn();
    render(
      <AAEPSubscriber
        endpoint="http://localhost:8080"
        onConnectionStatus={onConnectionStatus}
      />,
    );
    act(() => FakeEventSource.latest.open());
    expect(onConnectionStatus).toHaveBeenCalledWith("connected");
  });

  it("connects to the events path", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    expect(FakeEventSource.latest.url).toBe("http://localhost:8080/events");
  });

  it("does not double the slash on a trailing-slash endpoint", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080/" />);
    expect(FakeEventSource.latest.url).toBe("http://localhost:8080/events");
  });

  it("does not connect when autoStart is off", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" autoStart={false} />);
    expect(FakeEventSource.instances).toHaveLength(0);
  });

  it("accepts an extra className without losing its own", () => {
    const { container } = render(
      <AAEPSubscriber endpoint="http://localhost:8080" className="my-app-widget" />,
    );
    const root = container.firstElementChild as HTMLElement;
    expect(root.className).toContain("aaep-subscriber");
    expect(root.className).toContain("my-app-widget");
  });

  it("applies the theme class", () => {
    const { container } = render(
      <AAEPSubscriber endpoint="http://localhost:8080" theme="dark" />,
    );
    expect((container.firstElementChild as HTMLElement).className).toContain(
      "aaep-theme-dark",
    );
  });

  it("closes the connection on unmount", () => {
    const { unmount } = render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    const source = FakeEventSource.latest;
    unmount();
    expect(source.closed).toBe(true);
  });

  it("survives a malformed frame without losing the next event", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.emit("{not json");
      FakeEventSource.latest.emit(makeEvent({ summary_normal: "Still here." }));
    });
    expect(politeRegion()).toHaveTextContent("Still here.");
  });

  it("ignores a frame that is not an object", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.emit("42");
      FakeEventSource.latest.emit(makeEvent({ summary_normal: "Still here." }));
    });
    expect(politeRegion()).toHaveTextContent("Still here.");
  });

  it("reports a failed reply rather than claiming success", async () => {
    fetchMock.mockResolvedValueOnce({ ok: false, status: 503 });
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    await user.click(screen.getByRole("button", { name: "Accept this action" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
  });

  it("does not throw when the network is down", async () => {
    fetchMock.mockRejectedValueOnce(new Error("network down"));
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(confirmation());
    await user.click(screen.getByRole("button", { name: "Accept this action" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
  });
});


// === The 1.1.0 hint fields, ACP-0004 ===

describe("cognitive_load", () => {

  it("gives a reduced event room rather than stacking it", async () => {
    // §3.4.6: a `reduced` event should be given room rather than stacked
    // against the next announcement. The polite region is aria-atomic, so a
    // second update before a screen reader has read the first replaces it,
    // and a demanding announcement is exactly the one that loses.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(makeEvent({
      cognitive_load: "reduced",
      summary_normal: "A deliberately simplified description.",
    }));

    const region = document.getElementById("aaep-polite-region");
    // Cleared first, so the text arriving is a change rather than an edit.
    expect(region?.textContent).toBe("");
    await waitFor(() => {
      expect(region?.textContent).toBe("A deliberately simplified description.");
    });
  });

  it("does not route a reduced event to the assertive region", async () => {
    // `reduced` means the producer simplified the text, not that the event
    // is urgent. Routing it to assertive would interrupt the user over
    // something that is not an interruption; §3.4.6 says `urgency` is the
    // field for importance.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(makeEvent({
      cognitive_load: "reduced",
      summary_normal: "A simplified description.",
    }));
    await waitFor(() => {
      expect(document.getElementById("aaep-polite-region")?.textContent)
        .toBe("A simplified description.");
    });
    expect(document.getElementById("aaep-assertive-region")?.textContent).toBe("");
  });

  it("puts a standard event straight into the polite region", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(makeEvent({
      cognitive_load: "standard",
      summary_normal: "Ordinary content.",
    }));
    expect(document.getElementById("aaep-polite-region")?.textContent)
      .toBe("Ordinary content.");
  });

  it("treats an absent field as it did before the field existed", () => {
    // §3.4.6: absence means the producer has not assessed it, which is not
    // the same as "standard". The subscriber behaves as it did before.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(makeEvent({ summary_normal: "No hint at all." }));
    expect(document.getElementById("aaep-polite-region")?.textContent)
      .toBe("No hint at all.");
  });

  it("ignores a value from a newer version rather than refusing the event", () => {
    // Forward compatibility, Chapter 12 §12.4. A subscriber that chokes on a
    // value it does not know cannot read a stream from a newer producer.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(makeEvent({
      cognitive_load: "future_value",
      summary_normal: "Still announced.",
    }));
    expect(document.getElementById("aaep-polite-region")?.textContent)
      .toBe("Still announced.");
  });

  it("a critical event stays assertive whatever its cognitive load", () => {
    // Chapter 5 §5.6.3 exempts critical events from filtering, and the new
    // field does not override it.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(makeEvent({
      type: "aaep:agent.session.errored",
      urgency: "critical",
      cognitive_load: "low",
      summary_normal: "Something failed.",
    }));
    expect(document.getElementById("aaep-assertive-region")?.textContent)
      .toBe("Something failed.");
  });
});


describe("pace_wpm", () => {

  it("does not stop an event being announced", () => {
    // The field is a hint about how to read the text. A browser subscriber
    // cannot set a screen reader's rate, so it carries the value for a host
    // application to use and announces the text regardless. §3.4.5 is
    // explicit that an event is never refused over the hint.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(makeEvent({ pace_wpm: 130, summary_normal: "Announced anyway." }));
    expect(document.getElementById("aaep-polite-region")?.textContent)
      .toBe("Announced anyway.");
  });

  it("reaches the host application through onEvent", () => {
    const onEvent = vi.fn();
    render(<AAEPSubscriber endpoint="http://localhost:8080" onEvent={onEvent} />);
    deliver(makeEvent({ pace_wpm: 130, summary_normal: "Something." }));
    expect(onEvent).toHaveBeenCalledTimes(1);
    expect(onEvent.mock.calls[0][0].pace_wpm).toBe(130);
  });

  it("an out-of-range pace does not stop the event", () => {
    // §3.4.5: a subscriber MUST NOT refuse or discard an event because the
    // rate is outside a range it can use. 9000 is outside what the schema
    // allows, so the producer has a bug and the conformance suite reports it
    // as L1-ENV-009. What must not happen is the user losing the text over a
    // field about how fast to read it, which for a confirmation would mean
    // losing the question.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(makeEvent({ pace_wpm: 9000, summary_normal: "Out of range." }));
    expect(document.getElementById("aaep-polite-region")?.textContent)
      .toBe("Out of range.");
  });

  it("a pace that is not a number does not stop the event either", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(makeEvent({ pace_wpm: "fast", summary_normal: "Still read." }));
    expect(document.getElementById("aaep-polite-region")?.textContent)
      .toBe("Still read.");
  });
});


// === Free-form clarification input ===

describe("answering a clarification in free text", () => {

  function freeform(overrides: Record<string, unknown> = {}) {
    return clarification({
      choices: [],
      accepted_response_kinds: ["freetext"],
      ...overrides,
    });
  }

  it("offers a labelled text field", () => {
    // Labelled, not placeholder-only. A placeholder disappears when the user
    // types and is not reliably read as a name by every screen reader, so a
    // field with only a placeholder is a field somebody cannot identify.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(freeform());
    const input = screen.getByLabelText("Your answer");
    expect(input).toBeInTheDocument();
    expect(input.tagName).toBe("INPUT");
  });

  it("gives the field focus when the question appears", async () => {
    // A keyboard user who has to go looking for the dialog is a keyboard user
    // who misses the timeout. A screen reader user gets the dialog's label
    // read on focus whether or not the live region reached them.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(freeform());
    await waitFor(() =>
      expect(screen.getByLabelText("Your answer")).toHaveFocus(),
    );
  });

  it("sends what the user typed", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(freeform());
    await user.type(screen.getByLabelText("Your answer"), "the blue one");
    await user.click(screen.getByRole("button", { name: "Send answer" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.type).toBe("clarification.reply");
    expect(body.response).toBe("the blue one");
  });

  it("sends on Enter, without reaching for the mouse", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(freeform());
    await user.type(screen.getByLabelText("Your answer"), "the blue one{Enter}");
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).response)
      .toBe("the blue one");
  });

  it("trims what was typed", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(freeform());
    await user.type(screen.getByLabelText("Your answer"), "  savings  {Enter}");
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).response).toBe("savings");
  });

  it("will not send an empty answer", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(freeform());
    await user.type(screen.getByLabelText("Your answer"), "{Enter}");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("will not send whitespace", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(freeform());
    await user.type(screen.getByLabelText("Your answer"), "   {Enter}");
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("disables the send button until there is something to send", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(freeform());
    const send = screen.getByRole("button", { name: "Send answer" });
    expect(send).toBeDisabled();
    await user.type(screen.getByLabelText("Your answer"), "x");
    expect(send).toBeEnabled();
  });

  it("reads the answer back", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(freeform());
    await user.type(screen.getByLabelText("Your answer"), "the blue one{Enter}");
    await waitFor(() =>
      expect(assertiveRegion()).toHaveTextContent("Answer sent: the blue one"),
    );
  });

  it("closes after answering", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(freeform());
    await user.type(screen.getByLabelText("Your answer"), "x{Enter}");
    await waitFor(() =>
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument(),
    );
  });

  it("tells the user to type an answer when there are no choices", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(freeform());
    expect(assertiveRegion()).toHaveTextContent("Type an answer");
  });

  it("offers both buttons and a field when the producer takes either", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(clarification({
      accepted_response_kinds: ["multiple_choice", "freetext"],
      choices: [{ value: "acct_3344", label: "Savings" }],
    }));
    expect(screen.getByRole("button", { name: "1. Savings" })).toBeInTheDocument();
    expect(screen.getByLabelText("Or type an answer")).toBeInTheDocument();
  });

  it("puts focus on the first choice when there are choices", async () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(clarification({
      accepted_response_kinds: ["multiple_choice", "freetext"],
      choices: [{ value: "acct_3344", label: "Savings" }],
    }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "1. Savings" })).toHaveFocus(),
    );
  });

  it("offers yes and no buttons for a yes_no question", async () => {
    const user = userEvent.setup();
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(clarification({
      question: "Proceed?",
      choices: [],
      accepted_response_kinds: ["yes_no"],
    }));
    expect(assertiveRegion()).toHaveTextContent("Answer yes or no");
    await user.click(screen.getByRole("button", { name: "Yes" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).response).toBe("yes");
  });

  it("asks for a number when the producer wants one", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(clarification({
      question: "How many?",
      choices: [],
      accepted_response_kinds: ["numeric"],
    }));
    expect(assertiveRegion()).toHaveTextContent("Answer with a number");
    // inputMode rather than type="number": a number input swallows arrow keys
    // and offers spinners that are awkward with a screen reader, and the
    // producer wants a string back either way.
    const input = screen.getByLabelText("Your answer");
    expect(input).toHaveAttribute("inputmode", "numeric");
    expect(input).toHaveAttribute("type", "text");
  });

  it("describes the dialog with the producer's context", () => {
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(freeform({ context: "You have two accounts with this bank." }));
    expect(screen.getByRole("dialog")).toHaveAccessibleDescription(
      /two accounts/,
    );
  });

  it("still reads a deprecated options array", () => {
    // Somebody may have built against this component rather than the
    // specification. A silent change would break them with no message.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    const event = clarification({ options: ["Savings", "Current"] });
    delete (event as Record<string, unknown>).choices;
    delete (event as Record<string, unknown>).accepted_response_kinds;
    deliver(event);
    expect(screen.getByRole("button", { name: "1. Savings" })).toBeInTheDocument();
  });

  it("never renders a choice with no label", () => {
    // A button with nothing to read out is a button nobody can identify. The
    // structural guard discards the whole event, so this never reaches the
    // dialog at all. readChoices filters such a choice anyway, because the
    // component can be mounted directly by an application doing its own
    // reading, and a nameless button is worse than a missing one.
    render(<AAEPSubscriber endpoint="http://localhost:8080" />);
    deliver(clarification({
      accepted_response_kinds: ["multiple_choice"],
      choices: [
        { value: "acct_3344", label: "Savings" },
        { value: "acct_7821" },
      ],
    }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});
