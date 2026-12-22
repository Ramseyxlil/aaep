// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
/**
 * Build the demo page as a static bundle for the website.
 *
 * Separate from the package build, which is `tsc` and produces the library.
 * This produces a page: HTML, one JS bundle, and the component's stylesheet
 * copied beside it.
 *
 * Output goes to ../../../website/dist/demo, which is where website/build.sh
 * expects it. The site build does not run this itself, because it is a Python
 * script and this needs Node; publish-website.yml runs both in order and the
 * site build fails loudly if the output is missing.
 */

import { copyFileSync } from "node:fs";
import { resolve } from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const here = import.meta.dirname;

export default defineConfig({
  root: resolve(here, "demo"),
  base: "/demo/",
  plugins: [
    react(),
    {
      name: "aaep-copy-subscriber-stylesheet",
      // The component ships its own stylesheet, and the page loads it as a
      // file rather than importing it, so the page's Content-Security-Policy
      // does not have to allow inline styles.
      closeBundle() {
        copyFileSync(
          resolve(here, "src/styles.css"),
          resolve(here, "../../../website/dist/demo/subscriber.css"),
        );
      },
    },
  ],
  build: {
    outDir: resolve(here, "../../../website/dist/demo"),
    emptyOutDir: true,
    // No sourcemaps on the published page. They would ship the whole
    // component source to every visitor for no benefit, and the source is on
    // GitHub where it can be read properly.
    sourcemap: false,
    rollupOptions: {
      output: {
        // Stable names, so the page's Content-Security-Policy and the link
        // checker do not have to know about a content hash.
        entryFileNames: "demo.js",
        chunkFileNames: "demo-[name].js",
        assetFileNames: "demo-[name][extname]",
      },
    },
  },
});
