# AAEP VoiceOver bridge

A macOS bridge that subscribes to an AAEP producer and speaks its events
through VoiceOver.

VoiceOver has no add-on mechanism, so this is a separate process, the way the
Narrator bridge is a separate process on Windows. It sends text to VoiceOver's
own scripting interface, which is the only supported way to make VoiceOver say
something that came from another program.

## Status

A prototype. It is not published to PyPI, and the reasons are worth stating
rather than leaving to be discovered:

- It has been exercised entirely through its tests, which cover every decision
  it makes without needing VoiceOver. It has **not** been through a session
  with a VoiceOver user, and the manual checklist in
  [`guides/MANUAL_AT_TESTING.md`](../../../guides/MANUAL_AT_TESTING.md) has not
  been run against it on a Mac.
- Nobody should install a screen reader integration on the strength of its
  unit tests. Run it from a checkout, read what it does, and tell us what it
  gets wrong.

```bash
git clone https://github.com/Ramseyxlil/aaep
cd aaep/examples/subscribers/voiceover-bridge-prototype
pip install -e .
aaep-voiceover-bridge --endpoint http://localhost:8080
```

## What it needs from VoiceOver

VoiceOver only accepts text from another program when **Allow VoiceOver to be
controlled with AppleScript** is on. It is off by default.

1. Open VoiceOver Utility (VO-F8 with VoiceOver running, or from System
   Settings, Accessibility, VoiceOver).
2. Go to **General**.
3. Turn on **Allow VoiceOver to be controlled with AppleScript**.

With it on, announcements are spoken in your voice, at your rate, through your
output device, and they queue behind whatever VoiceOver is already saying.

Without it, the bridge falls back to the `say` command, which is plain text to
speech. That uses a system voice rather than your VoiceOver voice and talks
over VoiceOver rather than waiting for it. The bridge says which path it is
using when it starts, because the difference is audible and you should not have
to guess.

## What it cannot do

**It cannot set the speech rate.** VoiceOver's `output` command carries no
rate, so a producer's `pace_wpm` hint changes nothing on the VoiceOver path.
Chapter 3 §3.4.5 asks for the user's own rate to win, so this is the behaviour
the specification wants rather than a gap. On the `say` fallback, where a rate
is given per invocation, the hint is honoured and a rate you set with `--rate`
overrides it.

**It cannot insert text ahead of a queue.** The only way to get ahead of
VoiceOver is to stop it, which loses whatever was being said. The bridge does
that only for `critical` events and for the two events where the agent has
stopped to wait on a person.

## Asking questions

When an agent stops to ask permission or for clarification, the bridge raises
a native macOS alert through `osascript`. VoiceOver reads a native alert
without being asked to, the buttons are reachable with the keyboard, and
Escape cancels, which is what a person expects of a dialog they did not open.

A confirmation rejects on everything that is not an explicit approval: a
dialog you closed, one that timed out, an `osascript` that failed. An action
the producer called irreversible does not happen because nobody answered.

A clarification sends nothing when you skip it, which is not a failure: the
producer advertised a `default_response` and a timeout, and skipping is
exercising that.

With `--no-dialogs`, questions are asked on the terminal instead. That only
works while the terminal has focus and VoiceOver does not announce it, so it
is a fallback rather than an equal option.

## Options

```
--endpoint URL        Producer base URL (default http://localhost:8080)
--dry-run             Record announcements instead of speaking them
--say-only            Use say even if VoiceOver would accept text
--no-dialogs          Ask on the terminal rather than in a dialog
--voice NAME          Voice for say, when the bridge is using it
--rate WPM            Your speech rate; no producer hint will change it
--ignore-pace         Ignore every pace_wpm hint
--announce-progress   Speak progress and state changes as well
--auto-accept         Answer every confirmation with accept (unattended)
--auto-reject         Answer every confirmation with reject (unattended)
--verbose             Log at debug level
```

`--dry-run` is the way to see what the bridge would say on a machine with no
screen reader. It prints every announcement, with an exclamation mark against
the ones that would have interrupted.

## Layout

| File | What it does |
| --- | --- |
| `announcer.py` | Speech, through VoiceOver or `say`, and the AppleScript escaping |
| `handler.py` | Which events are announced, at which priority, at which rate |
| `dialogs.py` | The native alerts, and reading their replies |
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

Every test runs without VoiceOver, without a Mac and without a sound card. The
announcer's command runner and the dialogs' command runner are both injected,
so the tests check the argv that would have been run and the replies that
would have come back.
