// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
//
// Tests for the useAAEPEvents hook.
//
// The hook is the lowest layer, so the reconnect behaviour matters most. A
// subscriber that gives up after one dropped connection leaves a screen
// reader user with a page that looks live and announces nothing, which is
// worse than one that never connected: at least then the failure is
// obvious.

import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { act, renderHook, waitFor } from "@testing-library/react";
import { useAAEPEvents } from "../src/useAAEPEvents.js";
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

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 202 });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});


describe("connecting", () => {
  it("connects to the events path on mount", () => {
    renderHook(() => useAAEPEvents({ endpoint: "http://localhost:8080" }));
    expect(FakeEventSource.latest.url).toBe("http://localhost:8080/events");
  });

  it("starts idle and reaches connecting immediately", () => {
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    expect(result.current.status).toBe("connecting");
  });

  it("reports connected once the stream opens", () => {
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    act(() => FakeEventSource.latest.open());
    expect(result.current.status).toBe("connected");
  });

  it("stays idle when autoStart is off", () => {
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080", autoStart: false }),
    );
    expect(result.current.status).toBe("idle");
    expect(FakeEventSource.instances).toHaveLength(0);
  });

  it("connects when start is called by hand", () => {
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080", autoStart: false }),
    );
    act(() => result.current.start());
    expect(FakeEventSource.instances).toHaveLength(1);
  });

  it("trims a trailing slash from the endpoint", () => {
    renderHook(() => useAAEPEvents({ endpoint: "http://localhost:8080/" }));
    expect(FakeEventSource.latest.url).toBe("http://localhost:8080/events");
  });

  it("reports every status change through the callback", () => {
    const onConnectionStatus = vi.fn();
    renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080", onConnectionStatus }),
    );
    act(() => FakeEventSource.latest.open());
    expect(onConnectionStatus).toHaveBeenCalledWith("connecting");
    expect(onConnectionStatus).toHaveBeenCalledWith("connected");
  });
});


describe("receiving events", () => {
  it("collects events in order", () => {
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.emit(makeEvent({ sequence_number: 0 }));
      FakeEventSource.latest.emit(makeEvent({ sequence_number: 1 }));
    });
    expect(result.current.events.map((e) => e.sequence_number)).toEqual([0, 1]);
  });

  it("exposes the latest event on its own", () => {
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.emit(makeEvent({ summary_normal: "First." }));
      FakeEventSource.latest.emit(makeEvent({ summary_normal: "Second." }));
    });
    expect(result.current.latestEvent?.summary_normal).toBe("Second.");
  });

  it("calls onEvent for each event", () => {
    const onEvent = vi.fn();
    renderHook(() => useAAEPEvents({ endpoint: "http://localhost:8080", onEvent }));
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.emit(makeEvent());
      FakeEventSource.latest.emit(makeEvent());
    });
    expect(onEvent).toHaveBeenCalledTimes(2);
  });

  it("reports a malformed frame through onError", () => {
    const onError = vi.fn();
    renderHook(() => useAAEPEvents({ endpoint: "http://localhost:8080", onError }));
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.emit("{not json");
    });
    expect(onError).toHaveBeenCalledTimes(1);
    expect(onError.mock.calls[0][0]).toBeInstanceOf(Error);
  });

  it("keeps consuming after a malformed frame", () => {
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.emit("{not json");
      FakeEventSource.latest.emit(makeEvent());
    });
    expect(result.current.events).toHaveLength(1);
  });

  it("ignores a frame that is not an object", () => {
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.emit("42");
      FakeEventSource.latest.emit("null");
    });
    expect(result.current.events).toHaveLength(0);
  });

  it("clears the collected events on request", () => {
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.emit(makeEvent());
    });
    act(() => result.current.clearEvents());
    expect(result.current.events).toHaveLength(0);
    expect(result.current.latestEvent).toBeNull();
  });

  it("preserves non-ascii text through the parse", () => {
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.emit(makeEvent({ summary_normal: "Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ" }));
    });
    expect(result.current.latestEvent?.summary_normal).toBe("Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ");
  });
});


describe("reconnecting", () => {
  it("reports disconnected when the stream drops", () => {
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.fail();
    });
    expect(["disconnected", "reconnecting"]).toContain(result.current.status);
  });

  it("schedules a reconnect rather than giving up", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    renderHook(() => useAAEPEvents({ endpoint: "http://localhost:8080" }));
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.fail();
    });
    await act(async () => {
      vi.advanceTimersByTime(1_500);
    });
    expect(FakeEventSource.instances.length).toBeGreaterThan(1);
  });

  it("closes the dead source before opening a new one", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    renderHook(() => useAAEPEvents({ endpoint: "http://localhost:8080" }));
    const first = FakeEventSource.latest;
    act(() => {
      first.open();
      first.fail();
    });
    expect(first.closed).toBe(true);
    await act(async () => {
      vi.advanceTimersByTime(1_500);
    });
    expect(FakeEventSource.latest).not.toBe(first);
  });

  it("backs off further on each successive failure", async () => {
    // 1s, then 2s. A fixed 1s retry would hammer a producer that is down.
    vi.useFakeTimers({ shouldAdvanceTime: true });
    renderHook(() => useAAEPEvents({ endpoint: "http://localhost:8080" }));
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.fail();
    });
    await act(async () => {
      vi.advanceTimersByTime(1_100);
    });
    const afterFirst = FakeEventSource.instances.length;

    act(() => FakeEventSource.latest.fail());
    await act(async () => {
      vi.advanceTimersByTime(1_100);
    });
    expect(FakeEventSource.instances.length).toBe(afterFirst);

    await act(async () => {
      vi.advanceTimersByTime(1_100);
    });
    expect(FakeEventSource.instances.length).toBeGreaterThan(afterFirst);
  });

  it("stops reconnecting once stop is called", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.fail();
    });
    act(() => result.current.stop());
    const count = FakeEventSource.instances.length;
    await act(async () => {
      vi.advanceTimersByTime(120_000);
    });
    expect(FakeEventSource.instances.length).toBe(count);
    expect(result.current.status).toBe("idle");
  });

  it("does not reconnect after unmount", async () => {
    // A timer that fires after unmount would open a connection nobody is
    // listening to and leak it for the life of the page.
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const { unmount } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.fail();
    });
    unmount();
    const count = FakeEventSource.instances.length;
    await act(async () => {
      vi.advanceTimersByTime(120_000);
    });
    expect(FakeEventSource.instances.length).toBe(count);
  });

  it("resets the backoff after a good connection", async () => {
    // Otherwise a session that drops once an hour ends up waiting a full
    // minute before trying again.
    vi.useFakeTimers({ shouldAdvanceTime: true });
    renderHook(() => useAAEPEvents({ endpoint: "http://localhost:8080" }));
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.fail();
    });
    await act(async () => {
      vi.advanceTimersByTime(1_100);
    });
    act(() => FakeEventSource.latest.open());

    const count = FakeEventSource.instances.length;
    act(() => FakeEventSource.latest.fail());
    await act(async () => {
      vi.advanceTimersByTime(1_100);
    });
    expect(FakeEventSource.instances.length).toBeGreaterThan(count);
  });
});


describe("sending replies", () => {
  it("posts to the messages endpoint", async () => {
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    await act(async () => {
      await result.current.sendReply("rpl_abc123", "confirmation.reply", {
        decision: "reject",
      });
    });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("http://localhost:8080/messages");
    expect(init.method).toBe("POST");
    expect(init.headers["Content-Type"]).toBe("application/json");
  });

  it("includes the token, type and payload", async () => {
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    await act(async () => {
      await result.current.sendReply("rpl_abc123", "confirmation.reply", {
        decision: "reject",
      });
    });
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.reply_token).toBe("rpl_abc123");
    expect(body.type).toBe("confirmation.reply");
    expect(body.decision).toBe("reject");
  });

  it("stamps the reply with a UTC timestamp", async () => {
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    await act(async () => {
      await result.current.sendReply("rpl_abc123", "confirmation.reply", {
        decision: "reject",
      });
    });
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.timestamp.endsWith("Z")).toBe(true);
  });

  it("reports success", async () => {
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    let outcome;
    await act(async () => {
      outcome = await result.current.sendReply("rpl_abc123", "confirmation.reply", {
        decision: "reject",
      });
    });
    expect(outcome).toEqual({ success: true });
  });

  it("reports an HTTP failure with its status", async () => {
    // A caller has to be able to tell the user the decision did not land,
    // rather than leaving them believing the agent was told.
    fetchMock.mockResolvedValueOnce({ ok: false, status: 503 });
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    let outcome;
    await act(async () => {
      outcome = await result.current.sendReply("rpl_abc123", "confirmation.reply", {
        decision: "reject",
      });
    });
    expect(outcome).toEqual({ success: false, error: "HTTP 503" });
  });

  it("reports a network failure rather than throwing", async () => {
    fetchMock.mockRejectedValueOnce(new Error("network down"));
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    let outcome;
    await act(async () => {
      outcome = await result.current.sendReply("rpl_abc123", "confirmation.reply", {
        decision: "reject",
      });
    });
    expect(outcome).toEqual({ success: false, error: "network down" });
  });

  it("does not double the slash on a trailing-slash endpoint", async () => {
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080/" }),
    );
    await act(async () => {
      await result.current.sendReply("rpl_abc123", "confirmation.reply", {
        decision: "reject",
      });
    });
    expect(fetchMock.mock.calls[0][0]).toBe("http://localhost:8080/messages");
  });

  it("can reply while disconnected", async () => {
    // The SSE stream and the reply channel are separate. A dropped stream
    // must not strand a decision the user already made.
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.fail();
    });
    await act(async () => {
      await result.current.sendReply("rpl_abc123", "confirmation.reply", {
        decision: "reject",
      });
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});


describe("lifecycle", () => {
  it("closes the stream on unmount", () => {
    const { unmount } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    const source = FakeEventSource.latest;
    unmount();
    expect(source.closed).toBe(true);
  });

  it("reconnects when the endpoint changes", async () => {
    const { rerender } = renderHook(
      ({ endpoint }) => useAAEPEvents({ endpoint }),
      { initialProps: { endpoint: "http://localhost:8080" } },
    );
    rerender({ endpoint: "http://localhost:9090" });
    await waitFor(() =>
      expect(FakeEventSource.latest.url).toBe("http://localhost:9090/events"),
    );
  });

  it("does not reconnect when only a callback changes", () => {
    // The hook keeps callbacks in a ref so a parent re-render does not drop
    // the connection and lose events.
    const { rerender } = renderHook(
      ({ onEvent }) => useAAEPEvents({ endpoint: "http://localhost:8080", onEvent }),
      { initialProps: { onEvent: vi.fn() } },
    );
    const count = FakeEventSource.instances.length;
    rerender({ onEvent: vi.fn() });
    expect(FakeEventSource.instances.length).toBe(count);
  });

  it("delivers events to the newest callback", () => {
    const first = vi.fn();
    const second = vi.fn();
    const { rerender } = renderHook(
      ({ onEvent }) => useAAEPEvents({ endpoint: "http://localhost:8080", onEvent }),
      { initialProps: { onEvent: first } },
    );
    rerender({ onEvent: second });
    act(() => {
      FakeEventSource.latest.open();
      FakeEventSource.latest.emit(makeEvent());
    });
    expect(second).toHaveBeenCalledTimes(1);
    expect(first).not.toHaveBeenCalled();
  });

  it("can be stopped and started again", () => {
    const { result } = renderHook(() =>
      useAAEPEvents({ endpoint: "http://localhost:8080" }),
    );
    act(() => result.current.stop());
    expect(result.current.status).toBe("idle");
    act(() => result.current.start());
    expect(result.current.status).toBe("connecting");
  });
});
