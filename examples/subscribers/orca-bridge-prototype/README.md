# AAEP Orca bridge

A Linux bridge that subscribes to an AAEP producer and speaks its events
through Speech Dispatcher, which is where Orca's own speech comes from.

That choice is the whole design. Orca has no third-party plugin mechanism
worth building against, and a bridge that ran its own speech engine would talk
over Orca in a second voice. A second Speech Dispatcher client is a supported
arrangement, so announcements come out in your voice, through your output
module, at your volume, and they queue against Orca's speech rather than
colliding with it.

## Status

A prototype. It is not published to PyPI, and the reasons are worth stating
rather than leaving to be discovered:

- It has been exercised entirely through its tests, which cover every decision
  it makes without needing Orca or a speech server. It has **not** been through
  a session with an Orca user, and the manual checklist in
  [`guides/MANUAL_AT_TESTING.md`](../../../guides/MANUAL_AT_TESTING.md) has not
  been run against it on a Linux desktop.
- Nobody should install a screen reader integration on the strength of its
  unit tests. Run it from a checkout, read what it does, and tell us what it
  gets wrong.

```bash
git clone https://github.com/Ramseyxlil/aaep
cd aaep/examples/subscribers/orca-bridge-prototype
pip install -e .
aaep-orca-bridge --endpoint http://localhost:8080
```

## What it needs

Speech Dispatcher, which Orca already requires, and preferably its Python
client:

```bash
# Debian, Ubuntu
sudo apt install speech-dispatcher python3-speechd

# Fedora
sudo dnf install speech-dispatcher python3-speechd

# Arch
sudo pacman -S speech-dispatcher
```

With `python3-speechd` the bridge keeps one connection open, which is what
makes cancellation work: a client that reconnects per message has no handle on
what it said a moment ago. Without it the bridge uses `spd-say`, one process
per announcement, and an urgent announcement waits its turn instead of cutting
in. The bridge says which path it is using when it starts.

Neither program is a dependency of this package. They are things that may be
on the machine, and the bridge reports what it found rather than failing to
install without them.

## Priorities

Speech Dispatcher's priorities carry queue behaviour, which makes them a
better fit for AAEP urgency than anything this bridge could invent.

| AAEP event | Speech Dispatcher priority | Why |
| --- | --- | --- |
| `critical` urgency, `session.errored`, `awaiting.confirmation`, `awaiting.clarification` | `important` | Never discarded. These are the events where silence is the harmful outcome |
| `progress.updated`, `state.changed` | `progress` | Intermediate messages may be skipped and the last is always spoken, which is what a progress event is |
| `output.streaming` | `text` | The agent's own words, at the priority Orca reads document text with |
| Everything else | `message` | Above document text, below anything urgent |

Nothing is mapped to `notification`, which is dropped whenever anything else
is speaking. An AAEP event that can be dropped silently should not have been
announced in the first place.

An event marked `cognitive_load: "reduced"` is moved from `progress` up to
`message`, because §3.4.6 asks for such an event to be given room and
`progress` is the priority that allows messages to be skipped.

## The speech rate is approximate, on purpose

AAEP's `pace_wpm` is words per minute. Speech Dispatcher's rate is a number
from -100 to 100, relative to whatever your output module calls normal. There
is no exact conversion: normal is different for espeak-ng, for Festival, and
for every voice inside them.

`announcer.py` converts through an assumed baseline of 175 words per minute
and says it is assuming. The error that can make is a rate somewhat off a hint
the specification calls a recommendation. The error it must not make is losing
the text, so the conversion clamps rather than failing.

Set `--rate` to your own rate and no producer hint will change it. §3.4.5 says
your setting outranks the recommendation, and the bridge sends no rate at all
in that case, leaving Speech Dispatcher at what you configured.

## Asking questions

When an agent stops to ask permission or for clarification, the bridge raises
a real toolkit dialog: `zenity` on GTK, `kdialog` on Qt. Either is an AT-SPI
tree, which is what Orca reads, so the question is announced and the buttons
are reachable with the keyboard.

A confirmation rejects on everything that is not an explicit approval: a
dialog you closed, one that timed out, a program that is not installed. An
action the producer called irreversible does not happen because nobody
answered.

A clarification sends nothing when you skip it, which is not a failure: the
producer advertised a `default_response` and a timeout, and skipping is
exercising that.

With `--no-dialogs`, or on a machine with neither program, questions are asked
on the terminal. That only works while the terminal has focus, so it is a
fallback rather than an equal option.

## Options

```
--endpoint URL        Producer base URL (default http://localhost:8080)
--dry-run             Record announcements instead of speaking them
--command-only        Use spd-say rather than an open connection
--no-dialogs          Ask on the terminal rather than in a dialog
--client-name NAME    Client name Speech Dispatcher logs this bridge under
--rate WPM            Your speech rate; no producer hint will change it
--ignore-pace         Ignore every pace_wpm hint
--announce-progress   Speak progress and state changes as well
--auto-accept         Answer every confirmation with accept (unattended)
--auto-reject         Answer every confirmation with reject (unattended)
--verbose             Log at debug level
```

`--dry-run` is the way to see what the bridge would say on a machine with no
speech server. It prints every announcement with the priority it would have
used and the rate it would have asked for.

## Layout

| File | What it does |
| --- | --- |
| `announcer.py` | Speech Dispatcher, both clients, and the rate conversion |
| `handler.py` | Which events are announced, at which priority, at which rate |
| `dialogs.py` | The zenity and kdialog prompts, and reading their replies |
| `bridge.py` | The SSE loop, the reply transport and the command line |
| `inbound.py` | Structural checks every event passes before it is acted on |
| `pacing.py` | `pace_wpm` and `cognitive_load`, and the §3.4.5 rules |

`inbound.py` and `pacing.py` are byte-for-byte copies of the same modules in
the other subscribers, checked by `scripts/check-duplicated-modules`. Each
subscriber installs on its own and none of them should have to depend on
another to parse an event safely.

## Tests

```bash
pip install -e '.[dev]'
pytest
```

Every test runs without Orca, without Speech Dispatcher and without a sound
card. Both command runners are injected, so the tests check the argv that
would have been run and the exit codes that would have come back, including
the ones zenity and kdialog disagree about.
