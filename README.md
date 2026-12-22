# AAEP: Agent Accessibility Event Protocol

> **AAEP is an open protocol that lets AI agents tell assistive technology what they are doing, in a language any screen reader, voice control, or alternative input device can understand.**

[![Conformance Tests](https://github.com/Ramseyxlil/aaep/actions/workflows/conformance-tests.yml/badge.svg)](https://github.com/Ramseyxlil/aaep/actions/workflows/conformance-tests.yml)
[![Spec Build](https://github.com/Ramseyxlil/aaep/actions/workflows/spec-build.yml/badge.svg)](https://github.com/Ramseyxlil/aaep/actions/workflows/spec-build.yml)
[![CodeQL](https://github.com/Ramseyxlil/aaep/actions/workflows/codeql.yml/badge.svg)](https://github.com/Ramseyxlil/aaep/actions/workflows/codeql.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Ramseyxlil/aaep/badge)](https://scorecard.dev/viewer/?uri=github.com/Ramseyxlil/aaep)
[![PyPI: aaep-conformance](https://img.shields.io/pypi/v/aaep-conformance?label=pypi%20aaep-conformance)](https://pypi.org/project/aaep-conformance/)
[![npm: @aaep/typescript-producer](https://img.shields.io/npm/v/@aaep/typescript-producer?label=npm%20%40aaep%2Ftypescript-producer)](https://www.npmjs.com/package/@aaep/typescript-producer)
[![Spec: CC-BY-4.0](https://img.shields.io/badge/spec-CC--BY--4.0-lightgrey)](LICENSE-CC-BY-4.0)
[![Code: MIT](https://img.shields.io/badge/code-MIT-green)](LICENSE-MIT)
[![Spec version](https://img.shields.io/badge/spec-v1.0.0-blue)](spec/SPEC.md)
[![Website](https://img.shields.io/badge/website-aaep--protocol.org-blue)](https://aaep-protocol.org)

---

## What this is, in one paragraph

AI agents are being deployed everywhere: in chat apps, in IDEs, in customer-service portals, in mobile assistants. For sighted users with no disabilities, these agents work reasonably well. For the more than one billion people worldwide who use assistive technology, agents are often unusable: state changes are invisible, tool calls are silent, streaming output floods the screen reader, and irreversible actions happen without surfaced confirmation. Every product team solves this differently, badly, or not at all. There is no shared language between agents and assistive technology. **AAEP is that shared language.**

## What this is not

- **AAEP is not a library.** There is no `pip install aaep` that turns your agent accessible.
- **AAEP is not a service.** There is no central server to run, no cloud account to register.
- **AAEP is not tied to any vendor.** It works with Microsoft Agent Framework, AutoGen, LangChain, Semantic Kernel, the Anthropic SDK, OpenAI, custom agents, and frameworks that have not been invented yet.
- **AAEP is not specific to any assistive technology.** It works with Narrator, NVDA, JAWS, VoiceOver, TalkBack, voice control, switch control, and assistive devices that have not been invented yet.

AAEP is a **specification**: a precise document that defines the events agents emit, the way subscribers receive them, and the contracts between the two. Implementers read the spec, write a few hundred lines of integration code in their own codebase, and ship. The protocol does the rest.

## How a developer adopts AAEP

```python
# Pseudocode. Real example code lives in examples/producers/.
# At each lifecycle point in your agent, emit an AAEP event.

emit({
    "@context": "https://aaep-protocol.org/context/v1",
    "type": "aaep:agent.tool.invoked",
    "event_id": "evt_8a3f...",
    "session_id": "sess_2c91...",
    "timestamp": "2026-06-30T14:22:11Z",
    "tool": "transfer_funds",
    "description": "Transfer money between accounts",
    "summary_normal": "Initiating transfer of $500 to savings",
    "risk_level": "high",
    "irreversible": true
})
```

That JSON object is the entire contract. Any AAEP-compliant subscriber, anywhere in the world, can receive it and announce the agent's action appropriately to the user. The developer wrote one event. The protocol carried it. The subscriber translated it into speech, braille, or whatever the user needed.

For a complete worked integration, read **[examples/producers/python-langchain/README.md](examples/producers/python-langchain/README.md)**.

## How a user experiences AAEP

The user never sees the protocol. They use whatever assistive technology they normally use. If that assistive technology supports AAEP, and the agents they interact with support AAEP, things start working. Confirmations get announced cleanly. Tool calls become audible. Streaming output is paced for human comprehension. Irreversible actions are blocked until explicit consent. Multi-agent orchestration becomes navigable.

The user experiences AAEP as "AI suddenly stopped being broken."

## Install

The conformance test suite is on PyPI:

```bash
pip install aaep-conformance
aaep-conformance --version
```

The minimal Python producer is on PyPI:

```bash
pip install aaep-minimal-producer
```

The TypeScript producer is on npm:

```bash
npm install @aaep/typescript-producer
```

A React-based web subscriber is on npm:

```bash
npm install @aaep/web-subscriber-react
```

Additional reference packages for LangChain, Anthropic SDK, Microsoft Agent Framework, MCP bridge, OpenTelemetry bridge, and the multilingual and medical extensions are also available on PyPI; see **[examples/](examples/)**.

## Where to start

**If you want to understand what AAEP is and why it exists:**
Read **[spec/01-introduction.md](spec/01-introduction.md)**.

**If you want to implement AAEP for your agent or framework:**
Read **[guides/QUICKSTART.md](guides/QUICKSTART.md)** (30 minutes), then **[guides/IMPLEMENTERS_GUIDE.md](guides/IMPLEMENTERS_GUIDE.md)**.

**If you want to build an AAEP-aware subscriber (screen reader, voice control, accessible UI):**
Read **[guides/SUBSCRIBERS_GUIDE.md](guides/SUBSCRIBERS_GUIDE.md)**.

**If you want to read the full specification:**
Read **[spec/SPEC.md](spec/SPEC.md)** (the joined document) or browse the chapter files in **[spec/](spec/)**.

**If you want to extend AAEP for a specific domain:**
Read **[guides/EXTENSIONS_GUIDE.md](guides/EXTENSIONS_GUIDE.md)**.

**If you want to validate, capture or replay an event stream:**
Read **[guides/TOOLS_GUIDE.md](guides/TOOLS_GUIDE.md)**.

**If you want to verify your implementation is correct:**
Run the conformance test suite from **[conformance/](conformance/)**, then work through **[guides/MANUAL_AT_TESTING.md](guides/MANUAL_AT_TESTING.md)** with a screen reader actually running. The automated suite finds what automated suites find; it cannot hear.

## Repository layout

```
aaep/
├── spec/              ← The specification, by chapter
├── schemas/           ← JSON Schemas for every event type
├── guides/            ← Implementer's Guide, Subscribers' Guide, Quickstart, FAQ
├── conformance/       ← Conformance test suite (installable Python package)
├── examples/          ← Reference producers, subscribers, bridges, extensions
├── tools/             ← CLI utilities for validating, capturing, replaying events
├── governance/        ← Project governance, contribution rules, ADOPTERS, proposals
├── website/           ← Source for aaep-protocol.org
└── .github/           ← Issue templates, PR templates, CI workflows
```

For a full explanation of why each folder exists, read **[governance/GOVERNANCE.md](governance/GOVERNANCE.md)**.

## Core principles

1. **Protocols outlive libraries.** AAEP is a specification; implementations are downstream artifacts.
2. **Rigid core, extensible periphery.** Twelve standard event types with fixed semantics; an extension mechanism that lets anyone add new types, fields, transports, and capabilities without breaking compatibility.
3. **No vendor capture.** Spec is CC-BY-4.0, code is MIT, governance is open, no single company can take AAEP private.
4. **Disabled users are co-authors.** Review of design decisions with disabled developers is planned and will be recorded in [`spec/SPEC.md`](spec/SPEC.md). Participants will be credited there by name, with their consent.
5. **Conformance is verifiable.** Claims of AAEP support must pass an open test suite. Without enforcement, "compliance" is marketing.

## Conformance levels

| Level | Name | Requirements |
|---|---|---|
| **1** | Notification | Producer emits lifecycle and state events; subscriber can announce them. No reply channel required. |
| **2** | Interactive | Adds confirmation, clarification, and handoff with a working reply channel and timeout semantics. |
| **3** | Negotiated | Adds subscription handshake, backpressure, coalescing negotiation, and signed manifests. The full protocol. |

A producer or subscriber that passes the conformance test suite at a given level may claim that level publicly. See **[spec/09-conformance.md](spec/09-conformance.md)** for full requirements.

## Stability and support window

AAEP v1.0.0 launched on 30 June 2026. The stability commitments for the v1.x
series are:

- **Backward-compatible** schema and behavioural stability throughout the v1.x series. This one is enforced by the conformance suite, not by a promise.
- **Intended full support window:** June 2026 through June 2031 (5 years).
- **Intended security-only maintenance:** through June 2033 (2 further years).

The project intends to provide long-term support for 1.x. Details will be set once there are more maintainers. See [governance/GOVERNANCE.md](governance/GOVERNANCE.md) §5.3.

See **[governance/ROADMAP.md](governance/ROADMAP.md)** for the public roadmap.

## Adopters

There are no external adopters yet. [`governance/ADOPTERS.md`](governance/ADOPTERS.md) is the list; the implementations in [`examples/`](examples/) are the project's own.

If you have shipped AAEP support, open a pull request adding yourself. The criteria for listing are in that file.

## Governance

AAEP was founded by **Abdulrafiu Izuafa**, currently its only maintainer. A Steering Committee, working groups, and a foundation are planned; [`governance/GOVERNANCE.md`](governance/GOVERNANCE.md) opens with a table of which bodies exist today and the condition that brings each planned one into being.

Decisions are made in public, in the repository, with the reasoning recorded. Major changes are tracked as AAEP Change Proposals in [`governance/proposals/`](governance/proposals/), which has its own [README](governance/proposals/README.md) explaining the process.

Maintainers are listed in [`governance/MAINTAINERS.md`](governance/MAINTAINERS.md).

## License

This repository uses a split-license model:

- **Specification, schemas, and documentation** are licensed under [Creative Commons Attribution 4.0 International (CC-BY-4.0)](LICENSE-CC-BY-4.0).
- **Code, examples, conformance tests, and tools** are licensed under the [MIT License](LICENSE-MIT).

This combination lets anyone, including commercial entities, implement and ship AAEP freely with appropriate attribution. See **[LICENSE](LICENSE)** for the combined notice and **[NOTICE](NOTICE)** for attributions.

## Security

**Do not report security issues in public Issues, Discussions, pull requests, or on social media.**

Report privately through [GitHub Private Vulnerability Reporting](https://github.com/Ramseyxlil/aaep/security/advisories/new), or email **security@aaep-protocol.org** if you cannot use GitHub.

[`governance/SECURITY.md`](governance/SECURITY.md) sets out what to include, the response timelines (acknowledgement within 3 working days, first assessment within 10), the 90-day coordinated disclosure default, and how credit works. Machine-readable contact details are at [`/.well-known/security.txt`](https://aaep-protocol.org/.well-known/security.txt), per RFC 9116.

## Contributing

Start with [`governance/CONTRIBUTING.md`](governance/CONTRIBUTING.md). It covers the development setup, the pull request expectations, the DCO sign-off (`git commit -s`), and when a change needs an ACP rather than a pull request.

Every pull request needs an accessibility implications section. That is the one requirement that is never waived: AAEP exists to make agents usable with assistive technology, so a change that cannot say who it affects has not made its case.

Good first contributions: run the conformance suite against your own agent and report what broke, add a translation to the multilingual extension, or fix something in the guides that did not work when you followed it.

## Code of Conduct

[`governance/CODE_OF_CONDUCT.md`](governance/CODE_OF_CONDUCT.md) is the Contributor Covenant 2.1, unmodified apart from the contact addresses.

Report concerns to **conduct@aaep-protocol.org**, or to **conduct-escalation@aaep-protocol.org** if the report concerns the maintainer. Appeals go to **conduct-appeals@aaep-protocol.org**. With one maintainer, all three currently reach the same person; they are listed separately so the routing does not have to change later.

## Support

[`governance/SUPPORT.md`](governance/SUPPORT.md) says where things go:

| What | Where |
|---|---|
| Questions, ideas, open-ended discussion | [GitHub Discussions](https://github.com/Ramseyxlil/aaep/discussions) |
| Bugs and specific, actionable requests | [GitHub Issues](https://github.com/Ramseyxlil/aaep/issues) |
| Security vulnerabilities | [Private Vulnerability Reporting](https://github.com/Ramseyxlil/aaep/security/advisories/new) |

There is no support contract and no commercial support. `SUPPORT.md` describes typical response times rather than promising any.

## Support AAEP

AAEP is maintained by one person. If your work depends on it, you can sponsor
that maintenance through [GitHub Sponsors](https://github.com/sponsors/Ramseyxlil).

Sponsorship goes to three things:

- **Maintenance.** Keeping the specification, the schemas, the conformance
  suite and the reference packages on PyPI and npm working and current.
- **Security fixes.** Triaging private reports and shipping patched releases,
  as described in [`governance/SECURITY.md`](governance/SECURITY.md).
- **Accessibility testing with assistive technology users.** Paying disabled
  people for their time to test whether this protocol does what it claims,
  rather than relying on automated checks that catch roughly a third of real
  accessibility problems.

Sponsorship does not buy support, influence over the specification, or a
listing. Issues and pull requests from sponsors are handled the same way as
anyone else's, and the governance process in
[`governance/GOVERNANCE.md`](governance/GOVERNANCE.md) is unchanged by it.

Contributing time is worth as much as money, and
[`governance/CONTRIBUTING.md`](governance/CONTRIBUTING.md) is the place to
start. Translations and testing with real assistive technology are the two
things most needed right now.

## Cite AAEP

Use the metadata in [`CITATION.cff`](CITATION.cff), which GitHub turns into a "Cite this repository" button with BibTeX and APA output. [`codemeta.json`](codemeta.json) carries the same metadata in CodeMeta form for software registries.

Cite the specification version you worked against, which is currently `1.0.0`.

## Contact

- **Maintainer:** Abdulrafiu Izuafa (`Abdulrafiu@izusoft.tech`)
- **Issues and discussions:** [github.com/Ramseyxlil/aaep](https://github.com/Ramseyxlil/aaep)
- **Website:** [aaep-protocol.org](https://aaep-protocol.org)

---

*AAEP exists because accessibility cannot be retrofitted into agentic AI; it must be designed in. This protocol is one piece of that work. Contributions, criticism, and adoption are all welcome.*