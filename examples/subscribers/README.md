# AAEP subscribers

A subscriber receives AAEP events and presents them to a user: a screen reader
add-on, an accessible web component, a debugging terminal. These six are the
reference subscribers.

Four of them are **prototypes**. They are here so the approach can be read and
argued with, not because they are ready to rely on. None of the four has been
through a session with somebody who uses the screen reader it targets, and
that, rather than any missing feature, is what keeps them prototypes.

---

## What is here

| Package | Install | Status |
|---|---|---|
| [`cli-debug/`](cli-debug/) | `pip install aaep-cli-debug` | Working. Prints events to a terminal. The smallest thing that receives AAEP, and the easiest way to see what your producer emits. |
| [`web-subscriber-react/`](web-subscriber-react/) | `npm install @aaep/web-subscriber-react` | Working. A React component that announces events through an ARIA live region. |
| [`nvda-addon-prototype/`](nvda-addon-prototype/) | not published | Prototype. An NVDA add-on, packaged through `manifest.ini`, with no `pip install`. |
| [`narrator-bridge-prototype/`](narrator-bridge-prototype/) | `pip install aaep-narrator-bridge` | Prototype. Bridges to Windows Narrator through UI Automation. |
| [`voiceover-bridge-prototype/`](voiceover-bridge-prototype/) | not published | Prototype. Bridges to macOS VoiceOver through its AppleScript interface. |
| [`orca-bridge-prototype/`](orca-bridge-prototype/) | not published | Prototype. Bridges to Linux Orca through Speech Dispatcher, the server Orca itself speaks through. |

## Start with cli-debug

Point it at a running producer and watch the events arrive. Everything a
subscriber has to do is visible in a few hundred lines there: subscribe,
receive, decide what to announce, and reply to confirmations.

## What a subscriber owes the user

Receiving events is the easy half. The specification is specific about the
rest, and these are the requirements a subscriber gets wrong first:

- **Confirmations are `critical` urgency and must interrupt.** A confirmation
  announced politely behind a queue of streaming output is a confirmation the
  user answers too late.
- **Streaming output must be paced**, not read token by token. See the
  coalescing rules.
- **An irreversible, high-risk action defaults to reject.** If the user does
  not answer, the safe answer is no.
- **Unknown event types and unknown extension fields must not break you.** A
  subscriber that has never heard of an extension still has to announce the
  core event correctly.

## Specification

- [Chapter 5](../../spec/05-subscription-handshake.md): subscribing, and negotiating what you can handle
- [Chapter 6](../../spec/06-confirmation-protocol.md): replying to confirmations and clarifications
- [Chapter 7](../../spec/07-extensions.md): degrading gracefully on extensions you do not know
- [Subscribers' Guide](../../guides/SUBSCRIBERS_GUIDE.md): the practical version of all of the above

## License

MIT; see [`../../LICENSE-MIT`](../../LICENSE-MIT).
