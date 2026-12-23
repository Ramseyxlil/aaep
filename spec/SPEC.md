# Agent Accessibility Event Protocol (AAEP)

**Version:** 1.1.0
**Status:** Published Specification
**Date:** 2026-12-23
**Editors:** Abdulrafiu Izuafa (`Abdulrafiu@izusoft.tech`)
**Repository:** [github.com/Ramseyxlil/aaep](https://github.com/Ramseyxlil/aaep)
**License:** [Creative Commons Attribution 4.0 International](../LICENSE-CC-BY-4.0)

---

## Status of this document

This document is version **1.1.0** of the Agent Accessibility Event Protocol (AAEP), published on 23 December 2026. Version 1.0.0 was published on 30 June 2026. Producers and subscribers may claim AAEP v1 conformance at the levels defined in [Chapter 9](09-conformance.md), verified by the conformance test suite.

The v1.x series is backward compatible. Required behaviour defined here does not change within v1, and the conformance suite enforces that. Additions arrive as new optional fields, new event types, and new extensions, per [Chapter 12](12-versioning.md).

### What 1.1.0 adds

Two optional envelope fields, one normative rule, and two optional conformance dimensions. Nothing required of a 1.0.0 implementation has changed, and the conformance suite proves it: `L1-COMPAT-001` validates every event against the envelope schema as it shipped in 1.0.0, kept byte for byte in the suite's fixtures rather than reconstructed.

| Addition | Where | Introduced by |
|---|---|---|
| `pace_wpm`, a speech rate recommendation | [§3.4.5](03-event-envelope.md) | [ACP-0004](../governance/proposals/ACP-0004-pace-and-cognitive-load.md) |
| `cognitive_load`, a verbosity hint | [§3.4.6](03-event-envelope.md) | [ACP-0004](../governance/proposals/ACP-0004-pace-and-cognitive-load.md) |
| A missing risk classification is not a safe one | [§6.4.2](06-confirmation-protocol.md) | [ACP-0003](../governance/proposals/ACP-0003-fail-closed-classification.md) |
| Threat T9, an unclassified action presented as safe | [§10.2.2](10-security.md) | [ACP-0003](../governance/proposals/ACP-0003-fail-closed-classification.md) |
| Optional conformance dimensions, which are labels rather than levels | [§9.7](09-conformance.md) | [ACP-0004](../governance/proposals/ACP-0004-pace-and-cognitive-load.md) |

A subscriber written against 1.0.0 ignores both new fields and keeps working. A producer written against 1.0.0 emits neither and remains conforming: both are optional, and absence means the producer has no recommendation rather than a default.

§6.4.2 is the one addition that constrains a producer rather than offering it something. It is not a breaking change under §12.2, because a producer that was already assessing its tools conforms to it unchanged; what it rules out is filling an unknown classification with a permissive default, which was never a conforming thing to assert. A producer that was doing it was already claiming an assessment it had not made.

Work that continues after 1.0.0:

- Review of design decisions with disabled developers is planned and will be recorded in this document.
- Implementer feedback from reference integrations.
- Review by W3C Web Accessibility Initiative reviewers.
- Submission and review at a W3C Community Group is planned.

Milestones the project is working toward:

1. Two independent reference implementations of each conformance level, from outside the project, passing the conformance test suite.
2. Review with disabled developers completed and findings incorporated.
3. A W3C Community Group formed around AAEP.
4. A major agent framework shipping AAEP support.

The roadmap is documented in [governance/ROADMAP.md](../governance/ROADMAP.md).

---

## Abstract

The Agent Accessibility Event Protocol (AAEP) defines a standardized, vendor-neutral, programming-language-neutral format and exchange model that enables AI agents to communicate their lifecycle, internal state, tool invocations, and confirmation requests to assistive technology consumers such as screen readers, voice control software, switch control devices, and other accessibility tools.

AAEP addresses a gap that has emerged with the rise of agentic AI systems: while output rendered to a visual display can be inferred by assistive technology through existing accessibility APIs (UIA on Windows, AT-SPI on Linux, AX API on macOS, ARIA on the web), the internal reasoning state, tool invocations, and asynchronous action streams of an AI agent are not exposed through those APIs. The result is that disabled users frequently experience AI agents as opaque systems that perform actions silently, surface confirmations late or not at all, and produce output flooded with un-paced streaming text. AAEP provides a uniform vocabulary and exchange mechanism so that any compliant agent can interoperate with any compliant subscriber, regardless of programming language, framework, or operating system.

AAEP is designed to coexist with related protocols rather than compete with them. In particular, AAEP is complementary to the Model Context Protocol (MCP), which standardizes how agents discover and call tools; AAEP standardizes how agents communicate about that calling to accessibility consumers. AAEP is also intended to align with W3C Accessible Rich Internet Applications (WAI-ARIA) for web contexts and with platform accessibility APIs (UIA, AT-SPI, AX) for native contexts.

---

## Document organization

This specification is published as a set of chapter files. Readers may consume the chapters individually in the order listed below, or use the joined SPEC.md document generated by the project's continuous integration workflow.

### Chapters

| # | Chapter | Summary |
|---|---|---|
| **1** | [Introduction](01-introduction.md) | Motivation, scope, audience, and high-level overview. |
| **2** | [Terminology and conventions](02-terminology.md) | Definitions of all terms used in normative text; conformance keywords (MUST, SHOULD, MAY) per RFC 2119; notation conventions. |
| **3** | [Event envelope](03-event-envelope.md) | The required fields every AAEP event carries: `@context`, `type`, `event_id`, `session_id`, `timestamp`, `producer`, `verbosity`, `urgency`, `localization_hints`, and `extensions`. |
| **4** | [Core event types](04-core-event-types.md) | The twelve normative event types: lifecycle, reasoning state, tool and action, and human-in-the-loop. |
| **5** | [Subscription handshake](05-subscription-handshake.md) | How a subscriber declares its capabilities and a producer negotiates rate, verbosity, languages, and coalescing. |
| **6** | [Confirmation protocol](06-confirmation-protocol.md) | The blocking flow for irreversible actions: reply tokens, timeouts, default decisions, and security considerations. |
| **7** | [Extensions](07-extensions.md) | How third parties add new event types, fields, and capabilities without breaking interoperability. |
| **8** | [Transports](08-transports.md) | Transport-agnostic requirements; non-normative bindings for Server-Sent Events, WebSocket, local IPC (Windows named pipes, Unix domain sockets), gRPC, and stdio JSON-RPC. |
| **9** | [Conformance](09-conformance.md) | The three conformance levels (Notification, Interactive, Negotiated) and their normative requirements. |
| **10** | [Security considerations](10-security.md) | Threat model, mitigations, signed manifests, and information-disclosure boundaries. |
| **11** | [Internationalization](11-internationalization.md) | Language declaration, locale negotiation, Unicode normalization, right-to-left, and culturally-sensitive verbosity. |
| **12** | [Versioning and evolution](12-versioning.md) | How AAEP changes over time, what constitutes a breaking change, and how implementers track conformance across versions. |

### Appendices

| Appendix | Title | Status |
|---|---|---|
| **A** | [Event state machine](appendix/A-event-state-machine.md) | Non-normative reference for legal event orderings within a session. |
| **B** | [Transport bindings](appendix/B-transport-bindings.md) | Non-normative concrete examples for each major transport. |
| **C** | [Glossary](appendix/C-glossary.md) | Alphabetical index of terms. |
| **D** | [References](appendix/D-references.md) | Normative and informative references cited throughout the specification. |

---

## Reading paths for different audiences

The full specification is approximately 60 pages of prose. Most readers do not need to read all of it. The following reading paths are recommended
### For framework authors and agent developers

Read in order:
1. [Introduction](01-introduction.md)
2. [Event envelope](03-event-envelope.md)
3. [Core event types](04-core-event-types.md)
4. [Subscription handshake](05-subscription-handshake.md)
5. [Conformance, sections on Level 1 and Level 2](09-conformance.md)

Then read the [Implementer's Guide](../guides/IMPLEMENTERS_GUIDE.md) for integration patterns.

### For assistive technology vendors

Read in order:
1. [Introduction](01-introduction.md)
2. [Event envelope](03-event-envelope.md)
3. [Core event types](04-core-event-types.md)
4. [Subscription handshake](05-subscription-handshake.md)
5. [Confirmation protocol](06-confirmation-protocol.md)
6. [Internationalization](11-internationalization.md)

Then read the [Subscribers' Guide](../guides/SUBSCRIBERS_GUIDE.md).

### For standards reviewers and protocol designers

Read the full specification in chapter order, with particular attention to:
- [Terminology and conventions](02-terminology.md) for normative language usage
- [Extensions](07-extensions.md) for the protocol's evolution model
- [Security considerations](10-security.md) for the threat model
- [Versioning and evolution](12-versioning.md) for stability guarantees

### For domain experts designing AAEP extensions

Read:
1. [Introduction](01-introduction.md) (for context)
2. [Event envelope](03-event-envelope.md) (for the structure extensions plug into)
3. [Extensions](07-extensions.md) (the extension model in full)

Then read the [Extensions Guide](../guides/EXTENSIONS_GUIDE.md) for examples.

### For users with disabilities and accessibility advocates

The specification itself is technical, but the [Introduction](01-introduction.md) is written to be accessible to non-technical readers. Many readers in this audience may prefer the project [FAQ](../guides/FAQ.md) as a starting point.

---

## Notation conventions

The specification uses the following notation conventions throughout.

### Conformance keywords

The key words **MUST**, **MUST NOT**, **REQUIRED**, **SHALL**, **SHALL NOT**, **SHOULD**, **SHOULD NOT**, **RECOMMENDED**, **MAY**, and **OPTIONAL** in this document are to be interpreted as described in [BCP 14] ([RFC 2119], [RFC 8174]) when, and only when, they appear in all capitals, as shown here.

A statement that uses **MUST** describes an absolute requirement of the protocol. A statement that uses **SHOULD** describes a strong recommendation that may be deviated from in particular circumstances with full understanding of the consequences. A statement that uses **MAY** describes an optional feature.

### Code blocks

Code blocks render in monospace font and indicate one of
- **JSON examples** of AAEP events or messages
- **JSON Schema fragments**
- **Pseudocode** describing producer or subscriber behavior
- **Real code** in Python, TypeScript, or another language for illustration

Real-language code appears only as illustrative example. The normative definition of any protocol element is always the prose specification and the JSON Schema in the [`schemas/`](../schemas/) directory.

### Schema references

When the specification refers to a JSON Schema, it cites the schema file relative to the repository root, for example
> The envelope MUST conform to [`schemas/envelope.schema.json`](../schemas/envelope.schema.json).

The schema file is the canonical machine-readable definition. The prose definition in the specification is canonical for human interpretation. In the event of unresolvable conflict between prose and schema, the prose specification takes precedence; the schema MUST then be corrected in a subsequent patch release.

### Normative vs. informative

Each chapter, section, or appendix is marked as either **normative** or **informative** at its head.

- **Normative** sections define requirements that conforming implementations MUST satisfy.
- **Informative** sections provide context, examples, and rationale but do not impose requirements.

Appendices and rationale sub-sections within chapters are informative unless explicitly marked otherwise.

### Versioning of internal references

Cross-references within the specification use chapter and section numbers, not page numbers. For example, "see §4.3" refers to chapter 4, section 3. Chapter numbers are stable across minor versions of the specification; major versions may renumber chapters and will document the mapping in [CHANGELOG.md](../CHANGELOG.md).

---

## Relationship to other specifications

AAEP is designed to interoperate with, not replace, the following specifications. Implementers building AAEP support should be familiar with the relevant ones for their domain.

### Web Accessibility Initiative: Accessible Rich Internet Applications (WAI-ARIA)

[WAI-ARIA] defines roles, states, and properties for accessible web content. ARIA addresses the static and DOM-level accessibility of web interfaces. AAEP addresses the dynamic, agent-state-level accessibility of AI systems that may render through web or native interfaces. Where an AAEP-compliant agent renders output to a web page, the rendered output SHOULD conform to ARIA; the AAEP events about that output complement, not replace, ARIA markup.

### Model Context Protocol (MCP)

[MCP] standardizes how LLM applications discover and call tools and resources. AAEP is complementary: where MCP defines the agent-to-tool connection, AAEP defines the agent-to-assistive-technology connection. An agent that uses MCP for tool integration can simultaneously use AAEP for accessibility announcements; the two protocols address orthogonal concerns and do not conflict. A non-normative MCP-to-AAEP bridge example is provided in [`examples/bridges/mcp-aaep-bridge/`](../examples/bridges/mcp-aaep-bridge/).

### Platform accessibility APIs

Operating systems expose accessibility trees through platform APIs: UI Automation (UIA) on Windows, the Accessibility API (AX) on macOS, AT-SPI on Linux, and Android Accessibility Service on Android. AAEP runs at a higher abstraction layer: rather than describing the visual state of a UI, AAEP describes the semantic state of an agent's reasoning and actions. Assistive technologies typically receive both signals: AAEP for agent state, and platform APIs for UI state. AAEP subscribers SHOULD coordinate their announcements with platform accessibility APIs to avoid duplication.

### W3C Activity Streams 2.0 / JSON-LD

AAEP events are JSON-LD documents. The use of `@context` and namespaced types follows the conventions established by [ActivityStreams] and the broader JSON-LD ecosystem. This deliberately constrains AAEP's extension model to one with a successful prior track record, including in ActivityPub, Solid, and W3C Verifiable Credentials.

### Server-Sent Events (SSE), WebSocket, gRPC, JSON-RPC

These are transport protocols. AAEP defines its own message format and exchange semantics, then specifies how those messages can be carried over multiple transports. Chapter 8 and Appendix B detail the bindings.

---

## Editors and contributors

### Lead editor

**Abdulrafiu Izuafa**: Founder, AAEP project
Email: `Abdulrafiu@izusoft.tech`
GitHub: [@Ramseyxlil](https://github.com/Ramseyxlil)
Website: [abdulrafiu.xyz](https://abdulrafiu.xyz)

### Contributors

A current list of contributors is maintained in the Git history and surfaced on the project website. Significant contributions are also credited in [governance/MAINTAINERS.md](../governance/MAINTAINERS.md) and in the acknowledgments section of this specification once a stable 1.0 is published.

### Co-authorship invitation

This specification is in active development and welcomes co-authorship contributions, particularly from
- Disabled developers and users of assistive technology, whose lived experience is the most important input to the protocol's design
- Maintainers of assistive technology (Narrator, NVDA, JAWS, VoiceOver, TalkBack, voice control software)
- Maintainers of agent frameworks (Microsoft Agent Framework, AutoGen, LangChain, Semantic Kernel, Anthropic SDK)
- Researchers in human-computer interaction, accessibility, and agentic AI
- Standards practitioners with W3C, IETF, or ISO experience

Substantial contributors are credited by name in the specification. See [governance/CONTRIBUTING.md](../governance/CONTRIBUTING.md) for the contribution process.

---

## Acknowledgments

*(Named co-authors, review participants, reviewers, and other named contributors will be listed here. Review of design decisions with disabled developers is planned and will be recorded in this document; participants will be credited here by name, with their consent.)*

The author thanks the following prior works for intellectual foundation
- The W3C Web Accessibility Initiative for decades of work establishing that accessibility is achievable through open standards.
- The authors of WAI-ARIA for the model of a small, extensible accessibility vocabulary.
- Nan Chen, Jing Lu, Zilong Wang, Luna K. Qiu, Siming Chen, and Yuqing Yang for *From Struggle to Success* (Chen et al., CHI 2026), whose work motivated the need for the complementary infrastructure AAEP provides.
- Anthropic and the Model Context Protocol contributors for demonstrating that meaningful protocol standardization in the agentic AI space is achievable.

---

## License

This specification is licensed under [Creative Commons Attribution 4.0 International (CC-BY-4.0)](../LICENSE-CC-BY-4.0). Implementations, code, and reference materials in this repository are licensed under the [MIT License](../LICENSE-MIT). See [LICENSE](../LICENSE) for the combined notice.

---

## Next steps for readers

Continue to [Chapter 1: Introduction](01-introduction.md), or jump to the chapter most relevant to your role using the [reading paths](#reading-paths-for-different-audiences) above.
