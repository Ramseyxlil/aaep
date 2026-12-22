#!/usr/bin/env node
// Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
// SPDX-License-Identifier: MIT
/**
 * HTTP/SSE server wrapping the TypeScript AgentLoop for conformance testing.
 *
 * Endpoints (identical to the Python example servers):
 *     POST /sessions   - Start a new session
 *     GET  /events     - SSE event stream
 *     POST /messages   - Reply messages (confirmation, clarification)
 *     GET  /healthz    - Health check
 *
 * Run with:
 *     npm run server                  (auto-restart via tsx)
 *     node dist/server.js             (after `npm run build`)
 *
 * Then test with:
 *     aaep-conformance producer --endpoint http://localhost:8084 --level 2
 *
 * Cross-language conformance: the same Python conformance suite verifies
 * this TypeScript server. Pass Level 2 here AND in the Python examples
 * = AAEP is language-independent in practice, not just in theory.
 */

import { createServer, IncomingMessage, ServerResponse } from "node:http";
import { AAEPEmitter } from "./emitter.js";
import { AgentLoop } from "./agent.js";
import type { AAEPEvent } from "./types.js";


// === Event broadcaster ===

class EventBroadcaster {
    private readonly subscribers: Set<ServerResponse> = new Set();
    private readonly buffer: AAEPEvent[] = [];
    private readonly maxBuffer = 1000;

    publish(event: AAEPEvent): void {
        this.buffer.push(event);
        if (this.buffer.length > this.maxBuffer) {
            // Critical event bypass: never drop critical events on overflow
            const dropIndex = this.buffer.findIndex((e) => e.urgency !== "critical");
            if (dropIndex >= 0) {
                this.buffer.splice(dropIndex, 1);
            } else {
                this.buffer.shift();  // all critical; reluctantly drop oldest
            }
        }

        const data = `data: ${JSON.stringify(event)}\n\n`;
        for (const res of this.subscribers) {
            try {
                res.write(data);
            } catch {
                this.subscribers.delete(res);
            }
        }
    }

    addSubscriber(res: ServerResponse): void {
        this.subscribers.add(res);
        // Replay buffer to new subscribers
        for (const event of this.buffer) {
            try {
                res.write(`data: ${JSON.stringify(event)}\n\n`);
            } catch {
                this.subscribers.delete(res);
                return;
            }
        }
    }

    removeSubscriber(res: ServerResponse): void {
        this.subscribers.delete(res);
    }
}


// === Request body parsing ===

async function readJsonBody(req: IncomingMessage): Promise<unknown> {
    return new Promise((resolve, reject) => {
        const chunks: Buffer[] = [];
        req.on("data", (chunk: Buffer) => chunks.push(chunk));
        req.on("end", () => {
            try {
                const text = Buffer.concat(chunks).toString("utf-8");
                resolve(text ? JSON.parse(text) : {});
            } catch (err) {
                reject(err);
            }
        });
        req.on("error", reject);
    });
}


// === Origin policy ===
//
// This server binds to the loopback interface, which makes it reachable from
// every page the user's browser loads. A browser attaches an Origin header to
// such a request; a local subscriber such as the CLI debug tool does not. So a
// request with no Origin is allowed and a request with one is allowed only if
// that origin was named explicitly, and no response ever carries
// Access-Control-Allow-Origin: *.
//
// Set AAEP_ALLOW_ORIGIN to a comma-separated list to permit specific origins,
// for example when developing against the React subscriber. Anything served
// from an allowed origin can read this agent's event stream and answer its
// confirmations, so the list should be short and local.
//
// Kept in step with http_safety.py in the Python minimal producer.

const ALLOWED_ORIGINS: ReadonlySet<string> = new Set(
    (process.env.AAEP_ALLOW_ORIGIN ?? "")
        .split(",")
        .map((o) => o.trim().replace(/\/$/, ""))
        .filter((o) => o.length > 0),
);

/**
 * Longest an untrusted value is allowed to be in one log line. An Origin is a
 * scheme, a host and a port; anything longer is either a mistake or an attempt
 * to push other lines out of view.
 */
const MAX_LOGGED_CHARS = 128;

/**
 * Render an inbound value so it cannot forge a log line.
 *
 * A refused request is logged with the Origin it sent, which the sender
 * chooses. A value carrying a newline writes a second line into the output,
 * and a reader or a log shipper has no way to tell it from a line this server
 * wrote. Unprintable characters, which includes the bidirectional overrides,
 * are named rather than emitted, and the result is truncated.
 *
 * Kept in step with safe_for_log in http_safety.py.
 */
function safeForLog(value: string | undefined): string {
    if (value === undefined) return "<none>";
    let cleaned = "";
    for (const char of value) {
        const point = char.codePointAt(0) ?? 0;
        // Control characters, the C1 range, and the format characters that
        // reorder text. Everything else goes through unchanged, so a host name
        // in any script still reads as itself.
        const unprintable =
            point < 0x20
            || (point >= 0x7f && point <= 0x9f)
            || (point >= 0x200e && point <= 0x200f)
            || (point >= 0x202a && point <= 0x202e)
            || (point >= 0x2066 && point <= 0x2069);
        if (!unprintable) {
            cleaned += char;
        } else if (point <= 0xff) {
            cleaned += `\\x${point.toString(16).padStart(2, "0")}`;
        } else {
            cleaned += `\\u${point.toString(16).padStart(4, "0")}`;
        }
    }
    if (cleaned.length > MAX_LOGGED_CHARS) {
        cleaned = `${cleaned.slice(0, MAX_LOGGED_CHARS)}... (${value.length} characters)`;
    }
    return cleaned;
}

function originAllowed(origin: string | undefined): boolean {
    if (origin === undefined) return true;
    return ALLOWED_ORIGINS.has(origin.replace(/\/$/, ""));
}

function corsHeaders(origin: string | undefined): Record<string, string> {
    if (origin === undefined || !originAllowed(origin)) {
        return { Vary: "Origin" };
    }
    return {
        "Access-Control-Allow-Origin": origin,
        "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
        "Access-Control-Allow-Headers": "Content-Type",
        "Access-Control-Max-Age": "600",
        Vary: "Origin",
    };
}


// === Main ===

async function main(): Promise<void> {
    const port = Number(process.env.PORT ?? 8084);
    const host = process.env.HOST ?? "127.0.0.1";

    const broadcaster = new EventBroadcaster();
    const emitter = new AAEPEmitter({
        sendEvent: (event) => broadcaster.publish(event),
        agentId: "aaep-typescript-server",
        agentName: "AAEP TypeScript Test Server",
        model: "mock-model",
    });
    const agent = new AgentLoop({ emitter });

    const server = createServer(async (req, res) => {
        const origin = req.headers.origin;

        if (!originAllowed(origin)) {
            // 403 rather than a quiet CORS failure, so the refusal shows up
            // in this server's own output and not only in a browser console.
            console.error(
                `Refused a request from origin ${safeForLog(origin)} to ` +
                `${safeForLog(req.url)}. Set AAEP_ALLOW_ORIGIN to permit it.`,
            );
            res.writeHead(403, {
                "Content-Type": "application/json",
                Vary: "Origin",
            });
            res.end(JSON.stringify({ error: "origin not allowed" }));
            return;
        }

        // CORS preflight
        if (req.method === "OPTIONS") {
            res.writeHead(204, corsHeaders(origin));
            res.end();
            return;
        }

        const url = req.url ?? "/";

        try {
            // GET /healthz
            if (req.method === "GET" && url === "/healthz") {
                res.writeHead(200, {
                    ...corsHeaders(origin),
                    "Content-Type": "application/json",
                });
                res.end(JSON.stringify({
                    status: "ok",
                    aaep_version: "1.0.0",
                    implementation: "typescript-minimal",
                }));
                return;
            }

            // GET /events (SSE stream)
            if (req.method === "GET" && url === "/events") {
                res.writeHead(200, {
                    ...corsHeaders(origin),
                    "Content-Type": "text/event-stream",
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                });
                broadcaster.addSubscriber(res);
                req.on("close", () => broadcaster.removeSubscriber(res));
                return;
            }

            // POST /sessions
            if (req.method === "POST" && url === "/sessions") {
                const body = (await readJsonBody(req)) as {
                    user_message?: unknown;
                    user_id?: unknown;
                };

                if (typeof body.user_message !== "string" || !body.user_message.trim()) {
                    res.writeHead(400, {
                        ...corsHeaders(origin),
                        "Content-Type": "application/json",
                    });
                    res.end(JSON.stringify({ error: "user_message must be a non-empty string" }));
                    return;
                }

                // Schedule the agent run as a background task
                agent.run(body.user_message, {
                    userId: typeof body.user_id === "string" ? body.user_id : undefined,
                }).catch((err) => {
                    console.error("Session failed:", err);
                });

                // Small delay to let the session.started event be queued
                await new Promise((resolve) => setTimeout(resolve, 50));

                res.writeHead(202, {
                    ...corsHeaders(origin),
                    "Content-Type": "application/json",
                });
                res.end(JSON.stringify({
                    status: "started",
                    user_message: body.user_message,
                }));
                return;
            }

            // POST /messages
            if (req.method === "POST" && url === "/messages") {
                const body = (await readJsonBody(req)) as Record<string, unknown>;
                const replyToken = body.reply_token;

                if (typeof replyToken !== "string" || !replyToken) {
                    res.writeHead(400, {
                        ...corsHeaders(origin),
                        "Content-Type": "application/json",
                    });
                    res.end(JSON.stringify({ error: "reply_token is required" }));
                    return;
                }

                const msgType = body.type;

                // When the reply names a session, it is checked against the
                // session the confirmation was raised in. A reply that names
                // the wrong one is not an answer to this question.
                const sessionId = typeof body.session_id === "string"
                    ? body.session_id
                    : undefined;

                // 409 rather than 200. submitReply refuses an unknown token, a
                // token whose window has closed, a second reply to a question
                // already answered, and a reply naming a different session.
                // Reporting every one of those as "received" told a subscriber
                // its answer had been recorded when it had not, and left the
                // user believing they had approved or refused something.
                const refuse = (): void => {
                    res.writeHead(409, {
                        ...corsHeaders(origin),
                        "Content-Type": "application/json",
                    });
                    res.end(JSON.stringify({
                        error: "reply_token is unknown, expired, already "
                            + "answered, or belongs to another session",
                    }));
                };

                if (msgType === "confirmation.reply") {
                    const decision = body.decision;
                    if (decision !== "accept" && decision !== "reject") {
                        res.writeHead(400, {
                            ...corsHeaders(origin),
                            "Content-Type": "application/json",
                        });
                        res.end(JSON.stringify({ error: "decision must be accept or reject" }));
                        return;
                    }
                    if (!emitter.submitReply(replyToken, decision, sessionId)) {
                        refuse();
                        return;
                    }
                    res.writeHead(200, {
                        ...corsHeaders(origin),
                        "Content-Type": "application/json",
                    });
                    res.end(JSON.stringify({ status: "received" }));
                    return;
                }

                if (msgType === "clarification.reply") {
                    const response = body.response;
                    if (typeof response !== "string") {
                        res.writeHead(400, {
                            ...corsHeaders(origin),
                            "Content-Type": "application/json",
                        });
                        res.end(JSON.stringify({
                            error: "response must be a string",
                        }));
                        return;
                    }
                    if (!emitter.submitReply(replyToken, response, sessionId)) {
                        refuse();
                        return;
                    }
                    res.writeHead(200, {
                        ...corsHeaders(origin),
                        "Content-Type": "application/json",
                    });
                    res.end(JSON.stringify({ status: "received" }));
                    return;
                }

                res.writeHead(400, {
                    ...corsHeaders(origin),
                    "Content-Type": "application/json",
                });
                res.end(JSON.stringify({ error: `unsupported message type: ${String(msgType)}` }));
                return;
            }

            // 404
            res.writeHead(404, {
                ...corsHeaders(origin),
                "Content-Type": "application/json",
            });
            res.end(JSON.stringify({ error: "Not found" }));

        } catch (error: unknown) {
            const err = error instanceof Error ? error : new Error(String(error));
            console.error("Request handler error:", err);
            res.writeHead(500, {
                ...corsHeaders(origin),
                "Content-Type": "application/json",
            });
            res.end(JSON.stringify({ error: err.message }));
        }
    });

    server.listen(port, host, () => {
        console.log(`Starting AAEP TypeScript server on http://${host}:${port}`);
        console.log(`Test with: aaep-conformance producer --endpoint http://${host}:${port} --level 2`);
    });

    // Graceful shutdown
    process.on("SIGINT", () => {
        console.log("\nShutting down...");
        server.close(() => process.exit(0));
    });
}


// === Entry point ===

main().catch((err) => {
    console.error("Server failed:", err);
    process.exit(1);
});
