// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
//
// Test setup: jest-dom matchers, and an EventSource stand-in.
//
// jsdom has no EventSource, and the hook constructs one on mount. Rather
// than mock the hook away, the tests drive a fake EventSource, so the path
// from an SSE frame to a live region announcement is the real one.

import "@testing-library/jest-dom/vitest";
import { afterEach } from "vitest";
import { cleanup } from "@testing-library/react";

export class FakeEventSource {
  static instances: FakeEventSource[] = [];

  url: string;
  readyState = 0;
  onopen: ((this: EventSource, ev: Event) => unknown) | null = null;
  onmessage: ((this: EventSource, ev: MessageEvent) => unknown) | null = null;
  onerror: ((this: EventSource, ev: Event) => unknown) | null = null;
  closed = false;

  constructor(url: string) {
    this.url = url;
    FakeEventSource.instances.push(this);
  }

  close(): void {
    this.closed = true;
    this.readyState = 2;
  }

  addEventListener(): void {
    // The hook uses the on* properties, not addEventListener.
  }

  removeEventListener(): void {
    // See above.
  }

  dispatchEvent(): boolean {
    return true;
  }

  /** Pretend the connection opened. */
  open(): void {
    this.readyState = 1;
    this.onopen?.call(this as unknown as EventSource, new Event("open"));
  }

  /** Deliver one SSE message carrying a JSON payload. */
  emit(data: unknown): void {
    const payload = typeof data === "string" ? data : JSON.stringify(data);
    this.onmessage?.call(
      this as unknown as EventSource,
      new MessageEvent("message", { data: payload }),
    );
  }

  /** Pretend the connection dropped. */
  fail(): void {
    this.onerror?.call(this as unknown as EventSource, new Event("error"));
  }

  static get latest(): FakeEventSource {
    const source = FakeEventSource.instances.at(-1);
    if (source === undefined) {
      throw new Error("no EventSource was created");
    }
    return source;
  }

  static reset(): void {
    FakeEventSource.instances = [];
  }
}

// eslint-disable-next-line @typescript-eslint/no-explicit-any
(globalThis as any).EventSource = FakeEventSource;

afterEach(() => {
  cleanup();
  FakeEventSource.reset();
});
