// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
/**
 * The demo page.
 *
 * Mounts the shipped AAEPSubscriber component and drives it with a recorded
 * session. Nothing about the component is reimplemented here: its live
 * regions, its structural checks, its confirmation and clarification dialogs
 * and its reply handling are the code an application would get from npm.
 */

import React, { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";

import { AAEPSubscriber } from "../src/index.js";
import type { AAEPEvent } from "../src/index.js";
import { SESSIONS } from "./sessions.js";
import { installReplay, installReplyCapture } from "./replay.js";
import type { ReplayHandle } from "./replay.js";

function Demo(): React.ReactElement {
  const [sessionId, setSessionId] = useState(SESSIONS[0].id);
  const [playing, setPlaying] = useState(false);
  const [mountKey, setMountKey] = useState(0);
  const [lastReply, setLastReply] = useState<Record<string, unknown> | null>(null);
  const [seen, setSeen] = useState<string[]>([]);
  const replayRef = useRef<ReplayHandle | null>(null);
  const uninstallReplyRef = useRef<(() => void) | null>(null);

  const session = SESSIONS.find((s) => s.id === sessionId) ?? SESSIONS[0];

  const stop = useCallback(() => {
    replayRef.current?.stop();
    replayRef.current = null;
    uninstallReplyRef.current?.();
    uninstallReplyRef.current = null;
    setPlaying(false);
  }, []);

  useEffect(() => stop, [stop]);

  const play = useCallback(() => {
    stop();
    setLastReply(null);
    setSeen([]);
    uninstallReplyRef.current = installReplyCapture((body) => {
      setLastReply(body);
    });
    replayRef.current = installReplay(session.events, () => setPlaying(false));
    setPlaying(true);
    // Remounting the subscriber is what makes it open a fresh connection,
    // which is when it picks up the replaying EventSource installed above.
    setMountKey((key) => key + 1);
  }, [session, stop]);

  const onEvent = useCallback((event: AAEPEvent) => {
    setSeen((previous) => [...previous, String(event.type)]);
  }, []);

  return (
    <div className="demo-wrap">
      {/*
        No <main> here: index.html provides it, so one in the React tree
        would nest a second landmark inside the first and a screen reader
        would announce two.
      */}
      <a className="skip-link" href="#demo-stage">Skip to the demo</a>

      <header>
        <h1>AAEP web subscriber</h1>
        <p>
          A running subscriber, not a screenshot. The component below is the
          one published as{" "}
          <code>@aaep/web-subscriber-react</code>, and it is being driven by a
          recorded agent session so you can hear what a screen reader hears.
        </p>
      </header>

      <div className="demo-note">
        <h2 style={{ marginTop: 0, fontSize: "1.125rem" }}>
          Turn a screen reader on
        </h2>
        <p>
          Most of what this page does is inaudible without one. With NVDA,
          VoiceOver or Orca running, press Play and the agent's progress
          arrives in a polite live region while the confirmation interrupts
          with an assertive one. Without a screen reader you will see the
          dialogs and miss the point.
        </p>
      </div>

      <h2 id="demo-stage-heading">Play a session</h2>

      <div className="demo-stage" id="demo-stage">
        <div className="demo-controls">
          <div className="demo-field">
            <label htmlFor="demo-session">Session</label>
            <select
              id="demo-session"
              value={sessionId}
              onChange={(e) => {
                stop();
                setSessionId(e.target.value);
              }}
            >
              {SESSIONS.map((s) => (
                <option key={s.id} value={s.id}>{s.label}</option>
              ))}
            </select>
          </div>
          <button
            type="button"
            className="demo-button demo-button-primary"
            onClick={play}
          >
            {playing ? "Restart" : "Play"}
          </button>
          <button
            type="button"
            className="demo-button"
            onClick={stop}
            disabled={!playing}
          >
            Stop
          </button>
        </div>

        <p className="demo-status">{session.description}</p>

        <AAEPSubscriber
          key={mountKey}
          endpoint="https://aaep-protocol.org/demo"
          showEventLog={true}
          onEvent={onEvent}
        />
      </div>

      <h2>What your answer sent</h2>
      {lastReply === null ? (
        <p className="demo-status">
          Nothing yet. Answer a confirmation or a clarification above and the
          exact JSON the subscriber posted appears here.
        </p>
      ) : (
        <pre><code>{JSON.stringify(lastReply, null, 2)}</code></pre>
      )}

      <h2>Events this run</h2>
      {seen.length === 0 ? (
        <p className="demo-status">None yet.</p>
      ) : (
        <ol>
          {seen.map((type, index) => (
            <li key={`${type}-${index}`}><code>{type}</code></li>
          ))}
        </ol>
      )}

      <h2>Running it against your own producer</h2>
      <p>
        This page replays a recording rather than connecting to anything. That
        is deliberate: a page served from <code>aaep-protocol.org</code>{" "}
        reaching your <code>localhost:8080</code> is the shape of the
        vulnerability AAEP fixed in 1.1.0, and a conforming producer refuses a
        browser origin it was not told about. The live version runs on your
        machine:
      </p>
      <pre><code>{`npm install @aaep/web-subscriber-react
pip install aaep-minimal-producer

# In one terminal
python -m aaep_minimal_producer.server --port 8080 \\
  --allow-origin http://localhost:5173

# In your app
import { AAEPSubscriber } from "@aaep/web-subscriber-react";
import "@aaep/web-subscriber-react/styles.css";

<AAEPSubscriber endpoint="http://localhost:8080" />`}</code></pre>
      <p>
        <code>--allow-origin</code> is how the producer is told your page may
        read its stream. Without it the producer refuses every browser origin,
        which is what stops any other page on your machine from reading the
        same stream.
      </p>

      {/*
        These paths are rendered by React, so scripts/check-site-links cannot
        see them: it reads the built HTML, and this page's HTML is one empty
        div. tests/demo-links.test.tsx checks them instead, against the files
        the site build produces.
      */}
      <h2>See also</h2>
      <ul>
        <li><a href="/spec/">The specification</a></li>
        <li><a href="/guides/SUBSCRIBERS_GUIDE.html">The subscribers guide</a></li>
        <li>
          <a href="/guides/MANUAL_AT_TESTING.html">
            Testing with a screen reader by hand
          </a>
        </li>
        <li>
          <a href="https://github.com/Ramseyxlil/aaep/tree/main/examples/subscribers/web-subscriber-react">
            The component's source
          </a>
        </li>
      </ul>
    </div>
  );
}

const container = document.getElementById("root");
if (container === null) {
  throw new Error("The demo page has no #root element to mount into.");
}
createRoot(container).render(
  <React.StrictMode>
    <Demo />
  </React.StrictMode>,
);
