# AAEP Roadmap

This document describes the planned evolution of the Agent Accessibility Event Protocol.

**Roadmap status:** This roadmap is informational, not contractual. Items can be added, reordered, or removed via the ACP process described in [`GOVERNANCE.md`](./GOVERNANCE.md). The version policy in `GOVERNANCE.md` §5 is binding regardless of what this document says.

**Last updated:** December 23, 2026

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

### Released: v1.1.0, December 23, 2026

The first minor release. Backward-compatible additions only: every
implementation that conformed to 1.0.0 conforms to 1.1.0 unchanged, and the
conformance suite proves it rather than asserting it.

| | |
|---|---|
| Specification | Two optional envelope fields, `pace_wpm` and `cognitive_load` (§3.4.5, §3.4.6); a rule that a missing risk classification is not a safe one (§6.4.2); threat T9 (§10.2.2); optional conformance dimensions (§9.7) |
| Proposals | ACP-0003 and ACP-0004, both Accepted |
| Conformance | `L1-ENV-009` for the new fields, `L1-COMPAT-001` for 1.0 compatibility against a frozen copy of the 1.0.0 schema, `L1-SAFETY-008` for unclassified actions, and two optional dimensions, multilingual and medical-profile |
| Subscribers | VoiceOver (macOS) and Orca (Linux) prototypes, bringing the count to six. The NVDA add-on now ships as an installable `.nvda-addon` attached to the release |
| Extensions | Both reached 1.0: right-to-left support, language detection hints and RFC 4647 fallback chains in the multilingual extension; HIPAA-aware redaction across all 18 Safe Harbor categories, capability negotiation and audit log integration in the medical one |
| Security | A threat model (`governance/THREAT_MODEL.md`), four new gating scanners, and fuzzing on every pull request |
| Website | A running web subscriber on the site, replaying recorded sessions |

**Why these two fields, when the gating condition was never met.** The roadmap
said `pace_wpm` and `cognitive_load` stayed unscheduled until somebody
building a subscriber asked for them, and nobody did. They shipped anyway, as
a maintainer decision, and that is worth stating plainly rather than
retrofitting a justification. What changed is that four subscriber prototypes
now exist across four platforms, and writing them surfaced what the fields
would have to mean on each: VoiceOver cannot carry a rate at all, Speech
Dispatcher's rate is relative rather than absolute, and both of those shape
the specification's wording more than a feature request would have. The fields
are optional, so an implementer who does not want them ignores them.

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

## Q1 2027 (December 2026 to February 2027)

**Focus:** real assistive technology users, which is the thing nothing here
has had.

Shipped already, both in December 2026: v1.0.3 and v1.1.0, described above.
The rest of the quarter:

- **Manual testing with screen reader users.** Six subscriber prototypes now
  exist and none has been through a session with somebody who uses the screen
  reader it targets.
  [`guides/MANUAL_AT_TESTING.md`](../guides/MANUAL_AT_TESTING.md) is the
  checklist; what is missing is people running it. This is the single most
  valuable thing anybody can contribute, and it is not something the
  maintainer can do alone: he is sighted and tests with assistive technology
  rather than depending on it.
- **Further patch releases** as bugs are found. At most one per month.
- **Conformance suite refinements**: more edge cases, clearer failure
  messages. The fuzzing added in 1.1.0 covers the parsers; the suite still
  passes a producer nobody has tried to break by hand.
- **Quickstart translations**: Yoruba, Hausa, Igbo, Spanish, Portuguese and
  French. Volunteer-driven and native-speaker reviewed; see
  [`guides/translations/README.md`](../guides/translations/README.md). These
  were listed for Q3 2026 and none exists. They ship when a native speaker
  volunteers, not on a date set here.

**Will not ship in this period:** new event types, new conformance levels, or
any change to a required field. 1.1.0 added what it added; the protocol needs
to be used before it grows again.

---

## 2027: v1.2.0, if there is one

**Focus:** whatever using 1.1.0 turns out to require.

There is no plan for a 1.2.0 and no list of candidate fields, which is
deliberate. 1.1.0 added two fields against a gating condition that was never
met, and the lesson from writing the subscribers that consume them is that a
field's meaning is decided by the platforms it lands on, not by the
specification that defines it. Another round of optional fields before anybody
has used these two would be guessing twice.

**Gating condition, restated:** at least one subscriber in use by somebody
other than the maintainer. It has not been met. It is the same condition that
was set for 1.1.0, and 1.1.0 shipped without it; this time it is a condition
on scope rather than on timing, and the honest version is that nothing new
goes into the envelope until something is reading what is already there.

### Done, which were stretch goals here

- **VoiceOver subscriber prototype** (macOS): shipped in 1.1.0, untested with
  a VoiceOver user.
- **Orca subscriber prototype** (Linux): shipped in 1.1.0, untested with an
  Orca user.

Both are prototypes in the same sense the NVDA and Narrator ones are: the
event handling is tested without the screen reader running, which is what made
them tractable on unfamiliar platforms, and that is also exactly what those
tests cannot tell you. Neither is published to a package registry.

---

## 2027 and later: extensions ecosystem

**Focus:** Show the extension mechanism works for somebody other than its
author.

The multilingual and medical extensions ship with the protocol, so they prove
the mechanism works for the person who designed it. What has not been shown is
that a third party can write an extension without reading the protocol's
source.

Three of the four items this section used to list shipped in 1.1.0:

- **Right-to-left language support**: done. Arabic and Hebrew, with the
  isolate controls for mixed-direction text, and direction resolved from the
  script subtag rather than the language, so `az-Arab` and `az-Latn` do not
  get the same answer.
- **Language detection hints** and **multi-language fallback chains**: done.
  The detection returns a hint object with its basis and confidence rather
  than a bare tag, because a subscriber's guess about somebody else's text is
  not the same thing as the producer's declaration. The chains are RFC 4647
  lookup, which is what `Accept-Language` already does.
- **Orthogonal conformance labels**: done, as the multilingual and
  medical-profile dimensions in §9.7. They are reported next to the level and
  never as part of it, and a dimension can come back not applicable, which is
  not a failure.

The fourth is the one that matters and is still open:

- **At least one third-party extension.** The two that ship prove the
  mechanism works for the person who designed it. The
  [Extensions Guide](../guides/EXTENSIONS_GUIDE.md) exists to make the other
  case possible, and nothing proves it until somebody takes it.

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
