// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
/**
 * Copy the stylesheet into dist, so the package's own exports resolve.
 *
 * package.json exports "./styles.css" as "./dist/styles.css", and tsc does
 * not copy anything that is not TypeScript. Without this,
 *
 *   import "@aaep/web-subscriber-react/styles.css";
 *
 * which is what the README and the demo page both tell people to write, fails
 * with ERR_MODULE_NOT_FOUND. It did, in every published version up to 1.0.3.
 *
 * Node rather than cp, so the build works the same on Windows.
 */

import { copyFileSync, existsSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const source = resolve(here, "../src/styles.css");
const target = resolve(here, "../dist/styles.css");

if (!existsSync(source)) {
  console.error(`[copy-styles] ${source} does not exist.`);
  process.exit(1);
}

mkdirSync(dirname(target), { recursive: true });
copyFileSync(source, target);
console.log(`[copy-styles] ${target}`);
