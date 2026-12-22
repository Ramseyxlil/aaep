// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
/**
 * An EventSource that replays a recorded session.
 *
 * The demo drives the real `AAEPSubscriber` and the real `useAAEPEvents`
 * hook, which open an EventSource. Standing a replaying implementation in for
 * EventSource is what lets the whole component run unchanged: the hook's
 * reconnection, its structural checks, its live regions and its dialogs are
 * all the shipped code, not a copy written for the page.
 *
 * Why not a real producer. A page on aaep-protocol.org reaching a visitor's
 * `localhost:8080` is precisely the shape of the vulnerability this project
 * fixed in 1.1.0: a public page reading a loopback agent's event stream. The
 * producer refuses a browser origin it was not told about, which is the point
 * of that fix, so such a demo could not work and should not. A recorded
 * session shows what the subscriber does; a visitor who wants the live thing
 * runs it against their own producer, which the page says.
 */

import type { RecordedEvent } from "./sessions.js";

type Listener = (event: MessageEvent) => void;

export interface ReplayHandle {
  /** Stop the replay and close the connection. */
  stop(): void;
  /** True while events are still being delivered. */
  readonly running: boolean;
}

/**
 * Install a replaying EventSource on `window`, returning a handle.
 *
 * `onFinished` fires once the last recorded event has been delivered, so the
 * page can re-enable its play button rather than leaving a visitor unsure
 * whether anything else is coming.
 */
export function installReplay(
  events: RecordedEvent[],
  onFinished: () => void,
): ReplayHandle {
  let stopped = false;
  const timers: number[] = [];
  let instance: ReplayEventSource | null = null;

  class ReplayEventSource implements Partial<EventSource> {
    static readonly CONNECTING = 0;
    static readonly OPEN = 1;
    static readonly CLOSED = 2;

    readonly CONNECTING = 0;
    readonly OPEN = 1;
    readonly CLOSED = 2;

    readonly url: string;
    readonly withCredentials = false;
    readyState = 0;

    onopen: ((this: EventSource, ev: Event) => unknown) | null = null;
    onmessage: Listener | null = null;
    onerror: ((this: EventSource, ev: Event) => unknown) | null = null;

    constructor(url: string) {
      this.url = url;
      instance = this;

      // A tick before "connected", so the hook's own connecting state is a
      // state the page actually passes through rather than one it skips.
      timers.push(window.setTimeout(() => {
        if (stopped) return;
        this.readyState = this.OPEN;
        this.onopen?.call(this as unknown as EventSource, new Event("open"));
        this.scheduleAll();
      }, 50));
    }

    private scheduleAll(): void {
      let elapsed = 0;
      events.forEach((recorded, index) => {
        elapsed += recorded.afterMs;
        timers.push(window.setTimeout(() => {
          if (stopped) return;
          this.onmessage?.(
            new MessageEvent("message", {
              data: JSON.stringify(recorded.event),
            }),
          );
          if (index === events.length - 1) {
            onFinished();
          }
        }, elapsed));
      });
      if (events.length === 0) {
        onFinished();
      }
    }

    addEventListener(): void {
      // The hook assigns onmessage directly. Nothing here listens by name, so
      // this is a no-op rather than a partial implementation that would look
      // like it works.
    }

    removeEventListener(): void {}

    dispatchEvent(): boolean {
      return false;
    }

    close(): void {
      this.readyState = this.CLOSED;
      stopped = true;
      for (const timer of timers) {
        window.clearTimeout(timer);
      }
    }
  }

  const original = window.EventSource;
  (window as unknown as { EventSource: unknown }).EventSource = ReplayEventSource;

  return {
    get running() {
      return !stopped;
    },
    stop() {
      stopped = true;
      for (const timer of timers) {
        window.clearTimeout(timer);
      }
      instance?.close();
      (window as unknown as { EventSource: unknown }).EventSource = original;
    },
  };
}

/**
 * A fetch that accepts a reply and reports what it was sent.
 *
 * The subscriber POSTs its reply to the producer. There is no producer here,
 * so this stands in, and it records the body rather than discarding it: the
 * page shows the visitor the exact JSON their answer produced, which is the
 * part an implementer most needs to see.
 */
export function installReplyCapture(
  onReply: (body: Record<string, unknown>) => void,
): () => void {
  const original = window.fetch;

  window.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : String(input);
    if (url.includes("/messages") && init?.body) {
      try {
        onReply(JSON.parse(String(init.body)) as Record<string, unknown>);
      } catch {
        // A body that does not parse is a bug in the subscriber, not
        // something the page should hide. Reported through the same channel.
        onReply({ error: "the subscriber sent a body that is not JSON" });
      }
      return new Response(JSON.stringify({ status: "received" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }
    return original(input, init);
  }) as typeof window.fetch;

  return () => {
    window.fetch = original;
  };
}
