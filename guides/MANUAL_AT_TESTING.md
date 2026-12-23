# Testing AAEP by hand with a screen reader

**Last updated:** December 22, 2026
**Covers:** NVDA (Windows), Narrator (Windows), VoiceOver (macOS), Orca (Linux)

---

## Why this exists

Everything in this repository is tested automatically, and the automated tests cannot tell you the one thing that matters: whether a person using a screen reader can actually follow what an agent is doing and answer it in time.

`scripts/check-site-a11y` runs axe-core and HTML CodeSniffer against every page. Those find roughly a third of real accessibility problems, and the third they find is the mechanical third: a missing label, a contrast ratio, an unreachable control. They cannot hear. They do not know whether "Transferring 50,000 naira from current to savings. Cannot be easily reversed" is understandable at 400 words per minute, whether the confirmation interrupted at the right moment, whether focus landed somewhere a person can act from, or whether the fifth progress update in four seconds was useful or maddening.

So this is a checklist for doing it by hand. Work through it before a release, and whenever you change anything that reaches a live region, a dialog, or the order events are announced in.

**It takes about 40 minutes per screen reader.** Do not try to do all four in one sitting; you stop hearing things.

---

## Before you start

### What you need

```bash
# One terminal: a producer
pip install aaep-minimal-producer
python -m aaep_minimal_producer.server --port 8080

# Another: drive it
curl -X POST http://localhost:8080/sessions \
  -H "Content-Type: application/json" \
  -d '{"user_message": "Send 50000 naira to Ade Bello"}'
```

For the web subscriber, add `--allow-origin http://localhost:5173` to the producer and run the subscriber's dev server. Without that flag the producer refuses the browser, which is deliberate and is itself worth testing: see [§5](#5-the-origin-refusal).

### Turn your speech rate up

Not to be thorough, but because it is the condition most users are in. A default rate of 160 words per minute is slower than most regular screen reader users read. Set it to something uncomfortable for you, around 350 to 450 words per minute, and work through the list at that rate. Problems that are invisible at 160 are obvious at 400: text that runs together, announcements that collide, a confirmation whose consequence has gone past before you registered the action.

Then do it again at 130, which is where somebody new to a screen reader, or reading a second language, or tired, actually is.

### Keep notes as you go

Write down what you heard, not whether it passed. "Heard 'Confirmation required' then nothing for two seconds then the action" is useful. "Confirmation works" is not.

---

## 1. The confirmation, which is the whole point

The single most important thing AAEP does is put an irreversible action in front of a person before it happens. Everything else is secondary. Test this first and test it hardest.

| # | Do this | It should |
|---|---|---|
| 1.1 | Trigger a high-risk irreversible tool call | Interrupt whatever is being read. Not wait its turn. |
| 1.2 | Listen to the whole announcement | Say what the action is **and** what the consequence is. Both, before you have to decide. |
| 1.3 | Note what has focus | Be on, or one key from, the Accept and Reject controls. You should not have to go looking. |
| 1.4 | Press Tab | Move between Accept and Reject and nowhere else until you have answered. |
| 1.5 | Press Escape | Either reject, or do nothing. It must never accept. |
| 1.6 | Answer Reject | Say so. A silent reply is indistinguishable from one that was never sent. |
| 1.7 | Let one time out without answering | Say what happened and which way it went. Chapter 6 §6.4.1 requires reject for irreversible high-risk. |
| 1.8 | Trigger two confirmations in a row | Not lose the second one. Not stack them so the first is still being read when the second arrives. |
| 1.9 | Trigger a confirmation while a long output is streaming | Interrupt the stream. The stream is not more important than the question. |

**1.10, the one worth doing last.** At 400 words per minute, with the action and consequence read as fast as your engine will read them: could you have answered this correctly if you were not the person who wrote it? If the honest answer is no, the text is wrong, not the user.

---

## 2. The clarification

New in 1.1.0 for the Narrator bridge and the React subscriber.

| # | Do this | It should |
|---|---|---|
| 2.1 | Trigger a clarification with choices | Read the question, then the choices, numbered. |
| 2.2 | Count the choices by ear | Match what the dialog shows. A list role tells you how many there are before you start stepping through them. |
| 2.3 | Note what has focus | Be the first choice. |
| 2.4 | Tab through the choices | Reach each one, and read as the number plus the label. Not the label alone: the numbers are how you match what you heard to what you are on. |
| 2.5 | Choose one | Read the answer back **by label**, not by the value sent. "Current account", not "acct_7821". |
| 2.6 | Trigger a free-text clarification | Put focus in the text field, with a label you can hear. Not a placeholder only. |
| 2.7 | Type an answer and press Enter | Send it. You should not have to find a button. |
| 2.8 | Press Enter with the field empty | Send nothing. |
| 2.9 | Trigger a clarification and answer nothing | Not hang. The producer's default applies and you should be told. |
| 2.10 | Trigger one with both choices and free text | Offer both, and say so. |

---

## 3. The ordinary stream

The part that happens for minutes at a time, where "correct" and "bearable" are different.

| # | Do this | It should |
|---|---|---|
| 3.1 | Run a session with several tool calls | Be followable. You should know what the agent is doing. |
| 3.2 | Count the announcements in the first ten seconds | Be a number you would tolerate for an hour. |
| 3.3 | Trigger a long streaming output | Coalesce. You should not hear each token. |
| 3.4 | Interrupt with your screen reader's silence key | Stop, and then not replay everything it queued. |
| 3.5 | Let a progress update repeat | Not announce "40%" four times. |
| 3.6 | Trigger an error | Interrupt, and say what failed and whether anything can be done. |
| 3.7 | Trigger a session completion | Say the session ended. Silence is not an ending. |

**3.8.** After five minutes of ordinary use, is there anything you would turn off? Note it. Something a user turns off is something that fails for them even though every test passed.

---

## 4. The 1.1.0 hint fields

| # | Do this | It should |
|---|---|---|
| 4.1 | Run the Yoruba session on the demo page, or a producer with `--language yo` | Carry `pace_wpm: 130`. |
| 4.2 | On NVDA or a native subscriber that honours it, listen to the Yoruba text | Be slow enough that the tone marks are distinguishable. `é`, `è` and `e` are three different words. |
| 4.3 | Set your own speech rate explicitly, then run the same session | **Not** change your rate. §3.4.5: a rate you set outranks the producer's hint. This is the one that would take something away from you if it were wrong. |
| 4.4 | Send an event with `cognitive_load: "reduced"` | Be given room. Not stacked against the next announcement. |
| 4.5 | Send `cognitive_load: "reduced"` on a non-critical event | **Not** interrupt. `reduced` means the producer simplified the text, not that the event is urgent. |
| 4.6 | Send `pace_wpm: 9000` | Not refuse the event. The text still reaches you; the hint is ignored. |

---

## 5. The origin refusal

Not an accessibility test, and it belongs in the same pass, because the fix for it could easily have broken the thing it was protecting.

| # | Do this | It should |
|---|---|---|
| 5.1 | Run the CLI subscriber, the NVDA add-on, or `aaep-capture` against a producer with no `--allow-origin` | Work. These send no `Origin` header and must not be refused. |
| 5.2 | Open `http://localhost:8080/events` in a browser tab | Be refused with 403. |
| 5.3 | Start the producer with `--allow-origin http://localhost:5173` and run the React subscriber there | Work. |
| 5.4 | With that running, open the stream from any other origin | Be refused. |

If 5.1 fails, the fix for the vulnerability has broken every non-browser subscriber, which is worse than the vulnerability.

---

## Per-screen-reader notes

### NVDA (Windows)

Free, from [nvaccess.org](https://www.nvaccess.org/). The most widely used screen reader among people who use one by necessity rather than for testing, which makes it the first one to test on.

```
Install the add-on:
  python examples/subscribers/nvda-addon-prototype/build_addon.py
  Open the resulting .nvda-addon file, or get it from a GitHub release.

Speech viewer:    NVDA+N, Tools, Speech Viewer
Silence:          Ctrl
Read current:     NVDA+Tab
Accept / reject:  NVDA+Shift+A, NVDA+Shift+R
```

The speech viewer is the most useful tool in this list. It shows what was spoken, in order, including what was interrupted, which is the thing you cannot reconstruct from memory.

NVDA's rate is a 0 to 100 scale, not words per minute, and the mapping depends on the synthesizer. The add-on logs the `pace_wpm` it received rather than applying it; see the note in `globalPlugin.py`.

### Narrator (Windows)

Built in. `Ctrl+Win+Enter`.

The bridge exposes text through UI Automation and Narrator reads it at whatever rate the user has set. It cannot change that rate and should not: driving somebody's screen reader settings is not a bridge's business. So 4.2 cannot be tested here, and 4.3 passes by construction.

Narrator polls UIA rather than being pushed to, so there is a delay between an event arriving and Narrator reading it. Test 1.8 matters most here: two confirmations close together are where a polling model loses one.

### VoiceOver (macOS)

Built in. `Cmd+F5`.

```
Verbosity:     VoiceOver Utility, Verbosity
Rotor:         VO+U
Read all:      VO+A
Live regions:  VoiceOver Utility, Web, Live Region Announcements
```

There are two things to test, and they answer different questions.

**The VoiceOver bridge** (`examples/subscribers/voiceover-bridge-prototype`) is a prototype that has never been run with a VoiceOver user. Running this checklist against it is the most useful thing anybody with a Mac and VoiceOver can do for this project right now.

Turn on **Allow VoiceOver to be controlled with AppleScript** first, in VoiceOver Utility under General. Without it the bridge falls back to `say`, which is a different voice talking over VoiceOver, and it will tell you so when it starts. Both paths are worth hearing: the fallback is what somebody who misses that setting will get.

The §3.4.5 case has a twist on this platform. VoiceOver's scripting interface carries no rate, so `pace_wpm` changes nothing on the VoiceOver path and your own rate always wins, which is what §3.4.5 asks for. On the `say` path a rate is set per utterance, so that is where a hint can override you and where `--rate` has to hold. Test both.

**The React subscriber** in Safari, which is where VoiceOver's live region support is best, and then in Chrome, where it is different. The difference between the two is worth knowing about if you are shipping a web subscriber.

VoiceOver's handling of `aria-live="assertive"` is noticeably more interruptive than NVDA's. If a confirmation feels violent on VoiceOver and right on NVDA, that is VoiceOver being correct: the event asked to interrupt.

### Orca (Linux, GNOME)

Built in on most GNOME systems. `Super+Alt+S`.

```
Preferences:   orca -s
Flat review:   KP_8 and friends
```

Three things to test here.

**The Orca bridge** (`examples/subscribers/orca-bridge-prototype`) is a prototype that has never been run with an Orca user. It speaks through Speech Dispatcher, the same server Orca uses, so its announcements should come out in your voice and queue against Orca's speech rather than colliding with it. Whether that is actually what happens on a real desktop is the thing nobody has checked.

Install `python3-speechd` if you can. Without it the bridge uses `spd-say`, which cannot stop its own earlier speech, so an urgent announcement waits its turn. Hearing the difference is worth a few minutes: if waiting its turn means hearing a confirmation thirty seconds late, that is a finding.

The priority mapping is this bridge's main claim and the thing to listen for. A progress run should not bury the event after it, and a confirmation should not wait behind a progress run. Both are in the table in the bridge's README, so you can check what it was trying to do against what you heard.

**The React subscriber** in Firefox, which has the best Orca integration.

**The CLI subscriber** in a terminal, which is a different and useful case: a terminal subscriber is read as terminal output, not as live regions, and whether that is followable is a separate question from whether the markup is right.

---

## What to do with what you find

A problem found here is worth more than a test, because it is a problem nobody could have found any other way. File it with what you heard, at what rate, on which screen reader, and what you expected instead. "At 400 wpm on NVDA the consequence runs into the next announcement" is a bug report somebody can act on.

If you are a screen reader user and something here is wrong about how your screen reader behaves, that is the most useful correction this document can get. The maintainer is sighted and is testing with assistive technology rather than depending on it, and that difference shows up in exactly this kind of detail. Please open an issue.

---

## Where this fits

- Automated accessibility: `scripts/check-site-a11y`, run by `.github/workflows/site-quality.yml`
- Subscriber behaviour: the test suites in each subscriber package
- Protocol conformance: `conformance/`, run by `.github/workflows/conformance-tests.yml`
- The security properties this touches: [`governance/THREAT_MODEL.md`](../governance/THREAT_MODEL.md)

None of those replaces this.
