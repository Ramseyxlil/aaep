# AAEP Roadmap

This document describes the planned evolution of the Agent Accessibility Event Protocol.

**Roadmap status:** This roadmap is informational, not contractual. Items can be added, reordered, or removed via the ACP process described in [`GOVERNANCE.md`](./GOVERNANCE.md). The version policy in `GOVERNANCE.md` §5 is binding regardless of what this document says.

**Last updated:** December 22, 2026

---

## Where we are

### Released: v1.0.0, June 30, 2026

| | |
|---|---|
| Specification | 12 chapters and 4 appendices |
| Schemas | 18 JSON Schemas (envelope, 12 core events, 5 handshake messages) and one JSON-LD context |
| Conformance | Suite covering Levels 1, 2 and 3 |
| Producers | 5 reference implementations: Python minimal, LangChain, Anthropic SDK, Microsoft Agent Framework, TypeScript minimal |
| Subscribers | 4 reference implementations: CLI debug, NVDA add-on prototype, Narrator bridge prototype, React web subscriber |
| Bridges | 2: Model Context Protocol, OpenTelemetry |
| Extensions | 2: multilingual African languages, medical and HIPAA |
| Tools | `aaep-validate`, `aaep-capture`, `aaep-replay` |
| Guides | Quickstart, Implementer's, Subscribers', Extensions, Tools, FAQ, 5 pattern deep dives |

Earlier versions of this roadmap listed the subscribers, bridges and extensions
as work planned for Q4 2026 and Q1 2027. They were in the repository at launch
and are in the v1.0.0 tag. The roadmap was wrong about that, and this table is
what the tag contains.

### Released: v1.0.3, December 22, 2026

A correctness and safety release. No specification, schema or wire format
changes: every implementation that conforms to 1.0.0 still conforms. It is
numbered 1.0.3 because both npm packages had already published a 1.0.1 in June
2026, and 1.0.2 reached only ten of the fourteen packages before four PyPI
uploads were rejected for invalid classifiers. A registry version cannot be
reused, so 1.0.3 is the first version every package shares. The contents are
listed in [`CHANGELOG.md`](../CHANGELOG.md). In summary:

- Unclassified tool calls now fail closed across every reference producer,
  bridge and extension, rather than being reported as low risk and reversible.
- `aaep-validate` can validate again. Its schema map named twelve files that
  did not exist, and the published wheels shipped without the schemas at all.
- Tests for the six packages that had none, and a CI workflow that runs every
  package's suite. Before it, CI ran two of fourteen.
- Every dependency updated to clear all 54 open advisories.

### Adoption

No production implementations are known to the maintainer. The protocol, the
reference implementations and the conformance suite exist; nothing is known to
be running in production against real users. If you are using AAEP, saying so
in a [Discussion](https://github.com/Ramseyxlil/aaep/discussions) is the single
most useful thing you can do for this roadmap, because several decisions below
are gated on implementation experience that does not exist yet.

### Governance

One maintainer. No Steering Committee, no Advisory Committee, no Working
Groups, no foundation. [`GOVERNANCE.md`](./GOVERNANCE.md) §0 records what
exists and the conditions under which each body comes into being. Nothing in
this roadmap assumes a body that does not exist, and no date below depends on
one appearing.

---

## Q1 2027 (December 2026 to February 2027): v1.0.x stability

**Focus:** Fix what 1.0.0 got wrong, before adding anything.

- **v1.0.3**, as described above. Released.
- **Further patch releases** as bugs are found. At most one per month.
- **Conformance suite refinements**: more edge cases, clearer failure
  messages. The suite currently passes a producer that nobody has tried to
  break.
- **Quickstart translations**: Yoruba, Hausa, Igbo, Spanish, Portuguese and
  French. Volunteer-driven and native-speaker reviewed; see
  [`guides/translations/README.md`](../guides/translations/README.md). These
  were listed for Q3 2026 and none exist. They ship when a native speaker
  volunteers, not on a date set here.

**Will not ship in this period:** new events, new conformance levels, schema
changes. The protocol needs implementation experience before it evolves, and
there is none yet.

---

## 2027: v1.1.0, subscriber feedback

**Focus:** Whatever the first real subscribers turn out to need.

The reference subscribers exist but no screen reader ships AAEP support, so
nothing here can be scheduled honestly. v1.1.0 is backward-compatible
additions only, driven by what implementers ask for. Two candidates have been
discussed and neither has been requested by anybody using the protocol:

- `pace_wpm`, a speech rate hint for text-to-speech throttling.
- `cognitive_load`, a verbosity hint.

Both stay unscheduled until somebody building a subscriber says they need
them. Adding optional fields that nobody consumes makes the specification
longer without making anything more accessible.

**Gating condition:** at least one subscriber in use by somebody other than
the maintainer.

### Stretch goals

Neither is scheduled. Both happen if somebody with the platform and the time
takes them on:

- **VoiceOver subscriber prototype** (macOS)
- **Orca subscriber prototype** (Linux, GNOME)

The NVDA and Narrator prototypes are the pattern to follow. Both are
structured so the event handling is testable without the screen reader
running, which is what makes a prototype on an unfamiliar platform tractable.

---

## 2027 and later: extensions ecosystem

**Focus:** Show the extension mechanism works for somebody other than its
author.

The multilingual and medical extensions ship with the protocol, so they prove
the mechanism works for the person who designed it. What has not been shown is
that a third party can write an extension without reading the protocol's
source.

Unscheduled, in rough order of readiness:

- **Right-to-left language support** in the multilingual extension: Arabic and
  Hebrew. The extension currently covers Yoruba, Hausa and Igbo, all written
  in Latin script, so the text direction handling has never been exercised.
- **Language detection hints** and **multi-language fallback chains**.
- **Orthogonal conformance labels**, so an implementation can claim
  "multilingual conformance" or "medical-profile conformance" alongside its
  level. This needs the extensions to have been used in anger first; a
  conformance label for something nobody has implemented tests nothing.
- **At least one third-party extension**, which is the actual milestone. The
  [Extensions Guide](../guides/EXTENSIONS_GUIDE.md) exists to make that
  possible.

---

## Longer term

These are directions, not commitments, and none of them has a date. They
depend on interest and capacity that does not exist today.

### Standards body publication

Submitting AAEP to W3C or IETF as a proposed standard. This needs
implementation experience and more than one maintainer; a specification with
no deployments and one author is not ready for a standards body, and
submitting it early would waste reviewers' time.

### Adjacent profiles

AAEP-compatible profiles have been suggested for IoT accessibility, in-game
accessibility, and educational and AAC use cases. Each needs somebody from
that domain to lead it. None has one.

### v2.0.0

Only after at least four years of v1.x stability, and only if v1.x genuinely
cannot support real user needs. The bar for breaking compatibility is
deliberately high: every implementation that breaks is an assistive technology
that stops working for somebody. Earliest plausible date is 2030, and the more
likely outcome is that it never happens.

---

## What we're explicitly NOT doing

Setting expectations matters. These are things AAEP will not become.

### We will not become a transport protocol

AAEP defines event schemas and semantics. It does not define a wire transport. Producers may serve AAEP over HTTP/SSE, WebSocket, gRPC, IPC, or any other transport. We provide examples and recommendations, but the transport is the implementer's choice.

We will not introduce mandatory transport bindings.

### We will not become a model alignment specification

AAEP is about how agents communicate with AT users. It does not specify how agents should behave at the model level: what should be aligned, what should be filtered, how RLHF should be tuned. Those are separate questions; AAEP only addresses what agents must surface to AT once they decide to act.

We will not introduce AAEP-mandated alignment requirements.

### We will not duplicate existing accessibility specs

ARIA, WCAG, ATAG, EPUB Accessibility, and other established specs cover their domains. AAEP focuses on a specific gap (live agent-AT communication) that those specs don't address. Where they overlap (e.g., screen reader announcement semantics), we defer to them and provide bridges.

We will not redefine ARIA-live, alt text, or heading semantics.

### We will not gate participation

AAEP's specification is freely usable. Conformance levels are objective and verifiable. No certification body. No paid memberships. No required licenses for implementations (the spec is CC-BY-4.0; reference code is MIT).

We will not introduce paid certifications or required memberships.

### We will not chase fashion

LLM ecosystem evolution is dramatic. New frameworks emerge monthly. AAEP will support major patterns through bridges and adapters but will not restructure the protocol around any specific framework. AAEP must outlive the current AI hype cycle.

We will not bake LangChain, AutoGen, MCP, or any single framework into the protocol's core.

---

## Priorities can change

This roadmap reflects current intentions. It is revised by an ACP at the significant or constitutional decision tier, per [`GOVERNANCE.md`](./GOVERNANCE.md) §4. Until a Steering Committee exists, the maintainer approves those in public, with the reasoning recorded on the pull request, as §0 of that document sets out.

When this roadmap changes materially, the changes appear here with a date. The previous version is preserved in git history.

---

## How to influence the roadmap

If you want to:

- **Speed up an item:** volunteer to implement it. Most items here have no date because nobody has committed to them, not because they are hard. Adding capacity is what moves a date.
- **Add an item:** file an ACP. Roadmap items come from accepted ACPs.
- **Remove an item:** argue for it on an issue or a Discussion. Items that nobody is working on and nobody has asked for are candidates for removal, and this document is shorter than it was for that reason.
- **Question the priority order:** open a Discussion.

The most useful thing anybody can do right now is tell the project that they are using AAEP, or trying to. Several items above are waiting on exactly that.

---

## Acknowledgments

This roadmap is informed by:

- The Python Steering Council's annual priorities documents
- The Rust roadmap process
- The W3C Accessible Platform Architectures Working Group charters
- The Open Source Initiative's standards evolution guidance

We thank these communities for showing how to evolve specifications openly and predictably over multi-year horizons.
