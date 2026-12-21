// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
//
// The tests render the component into jsdom and assert on the accessibility
// tree: which live region a summary landed in, where focus went, what the
// dialog is labelled by. None of that is observable without a DOM, so these
// run in jsdom rather than node.

import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./tests/setup.ts"],
    include: ["tests/**/*.test.{ts,tsx}"],
  },
});
