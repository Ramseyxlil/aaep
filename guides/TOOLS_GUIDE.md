# AAEP Command Line Tools

**Validating, capturing and replaying AAEP event streams.**

Three commands ship in the `aaep-tools` package:

| Command | What it does |
|---------|--------------|
| `aaep-validate` | Checks events against the published JSON Schemas |
| `aaep-capture` | Records a live event stream to a JSONL file |
| `aaep-replay` | Serves a recorded file back as an SSE stream |

Together they cover the loop that most AAEP debugging comes down to: record
what an agent actually emitted, check whether it was valid, and feed it back
to a subscriber as many times as it takes to understand what went wrong.

That loop matters more here than in most protocols. An accessibility bug is
often about timing or wording rather than structure, and it is reported by
somebody who cannot easily reproduce it on demand. A capture turns "the
confirmation was read out before the consequence" into a file a maintainer
can replay on their own machine.

---

## Installing

```bash
pip install aaep-tools
```

The package bundles the JSON Schemas, so validation works with no checkout
and no network access.

```bash
aaep-validate --version
aaep-capture --version
aaep-replay --version
```

Each prints its own version and the AAEP specification version it implements.

---

## aaep-validate

Validates one event, a JSONL stream, or several files, against the envelope
schema and the schema for the event's own type.

```bash
# A single event from a file
aaep-validate event.json

# A captured stream, one event per line
aaep-validate captured.jsonl

# Several files at once
aaep-validate events/*.json

# From a pipe
cat event.json | aaep-validate -

# Machine-readable, one JSON object per event
aaep-validate --json captured.jsonl | jq 'select(.valid == false)'

# Silent. Only the exit code.
aaep-validate --quiet captured.jsonl
```

### Exit codes

| Code | Meaning |
|------|---------|
| 0 | Every event validated |
| 1 | At least one event failed validation |
| 2 | Could not run: a file was missing, unreadable, or not JSON |

The distinction matters in CI. Exit 1 means the agent emitted something
wrong. Exit 2 means the check itself did not happen, which is not the same
thing and should not be reported as a pass.

### What it checks

Every event is validated twice: once against the envelope schema, which
covers `@context`, `type`, `event_id`, `session_id`, `timestamp`, `producer`,
`urgency` and `verbosity`, and once against the schema for its own `type`,
which covers the fields particular to that event.

An unknown `type` is reported as unknown rather than skipped. A producer that
invents an event type gets told so, instead of having it quietly accepted.

---

## aaep-capture

Connects to a producer's `/events` endpoint and writes every event it
receives to a file, one JSON object per line.

```bash
# Until you press Ctrl-C
aaep-capture --endpoint http://localhost:8080 --output session.jsonl

# For sixty seconds
aaep-capture --endpoint http://localhost:8080 --output session.jsonl --timeout 60

# Exactly one hundred events
aaep-capture --endpoint http://localhost:8080 --output session.jsonl --max-events 100

# To stdout, so it can be piped
aaep-capture --endpoint http://localhost:8080 --output - | aaep-validate -
```

### Filtering

```bash
# Only critical-urgency events: errors, confirmations, clarifications, handoffs
aaep-capture --endpoint http://localhost:8080 --output critical.jsonl \
    --filter-urgency critical

# Only tool events. The filter matches a suffix, so the aaep:agent. prefix
# is optional.
aaep-capture --endpoint http://localhost:8080 --output tools.jsonl \
    --filter-type tool.invoked --filter-type tool.completed

# One session out of many
aaep-capture --endpoint http://localhost:8080 --output one.jsonl \
    --filter-session sess_2c91a7b4d23f1e88
```

Filters combine with AND. `--filter-type` may be repeated and matches if any
of its values match.

`--max-events` counts events that were *captured*, not events that arrived,
so `--max-events 5 --filter-type tool.invoked` gives you five tool
invocations rather than five events of which some are tool invocations.

### What the file contains

Exactly what arrived, with nothing normalised. Text is written as UTF-8
without escaping, so a Yoruba summary stays readable in the file:

```json
{"type": "aaep:agent.session.started", "summary_normal": "Mò ń bẹ̀rẹ̀ iṣẹ́ rẹ", ...}
```

rather than as `ọ` escapes. That is deliberate. A capture is something a
person reads while trying to work out why a tone mark was dropped, and a file
full of escapes is useless for that.

Each line is flushed as it is written, so a capture interrupted with Ctrl-C
is complete and readable up to the last event received.

### Stop reasons

The command reports why it stopped: `timeout`, `max_events`, `interrupted`
(Ctrl-C), `connection_lost` (the producer closed the stream), `completed`, or
a connection or HTTP error. A capture that ended because the producer went
away looks the same on disk as one that ended because you asked it to, so the
reason is worth reading.

---

## aaep-replay

Serves a captured file back as an SSE endpoint, so a subscriber can consume
it as though a real agent were running.

```bash
# Original pace, on port 9000
aaep-replay --file session.jsonl --port 9000

# Ten times faster
aaep-replay --file session.jsonl --speed 10

# Half speed, for watching a sequence that is too fast to follow
aaep-replay --file session.jsonl --speed 0.5

# No waiting at all
aaep-replay --file session.jsonl --no-delay

# Round and round, for soak testing a subscriber
aaep-replay --file session.jsonl --no-delay --loop
```

Then point a subscriber at it:

```bash
aaep-listen --endpoint http://localhost:9000
```

### Timing

Gaps between events come from their `timestamp` fields, divided by `--speed`.
Preserving the original gaps is the point: a screen reader bug about two
announcements landing on top of each other only reproduces if the gap between
them is the gap that was recorded.

Timestamps that are missing, malformed, or out of order do not stop a replay.
Those events are emitted immediately rather than being dropped, and timing
resumes from the next event that has a usable timestamp.

### Connect your subscriber first

`aaep-replay` is a live stream, not a queue. It starts emitting as soon as it
starts, and events emitted while nothing is connected are gone. Two ways
round it:

- Start `aaep-replay`, connect your subscriber, and let the replay run with
  `--loop` so the next cycle gives you the whole stream from the beginning.
- Or start the replay and connect within the first event's delay, which for a
  capture whose first two events are seconds apart is usually enough.

`GET /healthz` reports `events_emitted`, `active_subscribers` and
`replay_done`, which is the quickest way to tell whether your subscriber
actually attached.

### Binding

`--host` defaults to `127.0.0.1`. The replay server has no authentication and
serves whatever is in the file, so binding it to a public interface puts a
recorded session, including whatever text it contains, on the network for
anyone to read. Change it only on a network you control.

---

## The loop in practice

Reproducing somebody else's accessibility bug, without their agent, their API
keys or their account:

```bash
# They run this against their agent and send you the file
aaep-capture --endpoint http://localhost:8080 --output bug.jsonl

# You check it is valid AAEP before blaming the subscriber
aaep-validate bug.jsonl

# You replay it at the pace it happened
aaep-replay --file bug.jsonl --port 9000

# And watch it arrive, as many times as it takes
aaep-listen --endpoint http://localhost:9000
```

If `aaep-validate` reports a failure, the producer is at fault and the capture
is the evidence. If it passes, the capture is a reproducible test case for the
subscriber, and it can be committed as one.

---

## Using them from Python

Everything the commands do is available as a library.

```python
from aaep_tools.validate import validate_event, validate_file

result = validate_event(event)
if not result.valid:
    for error in result.errors:
        print(error)

for result in validate_file("captured.jsonl"):
    print(result.valid, result.event_type)
```

```python
import asyncio
from aaep_tools.capture import capture_stream

async def record():
    with open("session.jsonl", "w", encoding="utf-8") as f:
        captured, reason = await capture_stream(
            "http://localhost:8080",
            f,
            max_events=100,
            filter_urgency="critical",
        )
    print(f"{captured} events, stopped because: {reason}")

asyncio.run(record())
```

```python
from aaep_tools.replay import load_events

events = load_events("session.jsonl")
print(f"{len(events)} events")
print(sorted({e['type'] for e in events}))
```

`load_events` raises on a malformed line, naming the file and line number,
rather than skipping it. A replay of a stream that is not the one in the file
would be worse than no replay at all, because the difference is exactly what
somebody is trying to debug.

---

## Links

- [aaep-tools README](https://github.com/Ramseyxlil/aaep/blob/main/tools/aaep-tools/README.md)
- [Subscribers guide](SUBSCRIBERS_GUIDE.md)
- [Implementers guide](IMPLEMENTERS_GUIDE.md)
- [Specification](../spec/SPEC.md)
- [JSON Schemas](https://aaep-protocol.org/schemas/v1/)
