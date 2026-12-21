# Changelog

All notable changes to the AAEP specification, schemas, conformance test suite, and reference materials are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and AAEP versioning adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html) with the following protocol-specific conventions:

- **Major version (X.0.0)**: breaking changes to the wire format, event semantics, or subscription handshake. Implementations conforming to a prior major version may no longer conform.
- **Minor version (0.X.0)**: backward-compatible additions: new event types, new optional fields, new conformance levels, new transport bindings, or new extension mechanisms.
- **Patch version (0.0.X)**: clarifications, typo fixes, schema corrections that do not change semantics, and editorial improvements.

Conformance claims should reference the major version (e.g., "AAEP v1 Level 2 conformant"). Implementations may also claim conformance to a specific minor version when relying on features introduced in that minor version.

The process for proposing changes is documented in [governance/CONTRIBUTING.md](governance/CONTRIBUTING.md). Substantial changes follow the AAEP Change Proposal (ACP) workflow described in [governance/proposals/template.md](governance/proposals/template.md).

---

## [Unreleased]

Changes prepared for the next release will be listed here. When a release is cut, this section is renamed to the new version number and a fresh `[Unreleased]` block is created above it.

### Added
- `governance/COMMUNITY_NORMS.md`, holding the accessibility-specific community
  norms and the confidentiality commitments that apply alongside the Code of
  Conduct. `CODE_OF_CONDUCT.md` is now the Contributor Covenant 2.1 with only
  the contact addresses filled in, so the project-specific material lives in
  its own document and the standard text stays recognisable.
- `governance/proposals/ACP-0003-fail-closed-classification.md`, a Draft
  proposal to add the normative wording for the fail-closed change described
  under Security below. The specification text itself is unchanged pending
  that proposal.
- `governance/SUPPORT.md`, and generated copies of the community health files
  in `.github/` so GitHub detects them, produced by
  `scripts/sync-community-files`.
- `codemeta.json`, matching `CITATION.cff`.
- `website/src/.well-known/security.txt`, per RFC 9116.

### Changed
- *Nothing yet.*

### Deprecated
- *Nothing yet.*

### Removed
- *Nothing yet.*

### Fixed
- The Pages deploy no longer drops dot-prefixed paths.
  `actions/upload-pages-artifact` defaults `include-hidden-files` to false,
  which adds `--exclude=.[^/]*` to the tar it builds, so `.well-known/` and
  `.nojekyll` were removed from every artifact after a successful build. That
  is why `/.well-known/security.txt` and `/.well-known/funding-manifest-urls`
  returned 404 in production. The workflow now sets `include-hidden-files:
  true` and verifies the entries are present in the artifact before deploying.
- Broken links: 9 in the built site, 6 on the live site, 8 across the
  repository's markdown, and 10 dead external links. The site build now fails
  on a broken internal link or anchor instead of reporting it as a warning.
- `CITATION.cff` did not validate: its `references` entries were missing the
  required `authors` field.
- Every page of the site declared the home page as its canonical URL.

### Security
- Unclassified tool calls now fail closed in every reference producer, bridge
  and extension. Previously, when a tool had no risk classification, the
  integration examples filled in `risk_level: "low"` and `irreversible: false`
  and carried on. A tool nobody has classified is not known to be safe, only
  unexamined, so that default meant the confirmation safeguard never saw the
  calls that most needed it: exactly the ones whose consequences nobody had
  assessed. An unclassified tool is now treated as high risk and irreversible,
  which routes it through the confirmation protocol, and the Microsoft Agent
  Framework middleware blocks it outright by raising when the user declines.
  Integrators who want the old behaviour can set `allow_unclassified` (or
  `allowUnclassified` in TypeScript, or `"allow_unclassified": true` in the
  MCP bridge's risk config), which logs a warning on every unclassified call
  so that turning off a safety control is visible in the logs.
- Producers now have a way to state that a tool *is* safe. The Anthropic SDK
  adapter and the Microsoft Agent Framework middleware previously accepted
  only `high_risk_tools` and `irreversible_tools`, so there was no way to
  declare a tool low risk; both now take `low_risk_tools`. Without that, every
  unlisted tool would have been gated with no way to opt a known-safe tool
  out.
- The LangChain callback handler now emits `agent.awaiting.confirmation` for
  irreversible and high-risk tools, which it previously never did for any
  risk level. LangChain's callback API cannot stop a tool call in progress, so
  the handler also exposes `reply_token_for_run(run_id)` and logs a warning
  explaining that the decision has to be enforced in the integrator's tool
  wrapper.
- `ToolDescriptor.risk_level` and `ToolDescriptor.irreversible` now default to
  `None` rather than to `"low"` and `False`. A descriptor written without them
  is one whose author did not say what the tool does, which is not the same
  thing as one that says the tool is safe.
- The OpenTelemetry bridge now records `aaep.risk_level` as `"unclassified"`
  when an event omits it, rather than as `"low"`. Recording `"low"` told an
  operator reading the trace that somebody had assessed the tool as safe, when
  nobody had.
- The medical and HIPAA extension now defaults unmatched clinical tools to
  irreversible as well as high risk. An unclassified tool in a clinical
  setting is as likely to be an order that cannot be recalled as a lookup that
  can.
- Added conformance check `L2-CONF-007` and scenario `L2-CONF-UNCLASSIFIED`,
  which fail a producer that reports a tool as low risk and reversible while
  also raising a confirmation for the same `tool_call_id`. The contradiction
  shows the reported risk was a default rather than an assessment.
- Added property-based tests, driven by Hypothesis, over envelope validation
  and the schema validators, so a malformed or hostile event is reported
  rather than raising out of the validator.

---

## [1.0.0] - 2026-06-30

First public release of the Agent Accessibility Event Protocol.

### Added

#### Specification (`spec/`)
- Twelve core event types organized into four families: Lifecycle, Reasoning State, Tool and Action, and Human-in-the-Loop.
- Event envelope with required fields: `@context`, `type`, `event_id`, `session_id`, `timestamp`, `producer`, `verbosity`, `urgency`, `localization_hints`.
- Subscription handshake protocol with capability negotiation.
- Confirmation reply protocol with reply tokens and timeout semantics.
- Extension mechanism via JSON-LD `@context` arrays and namespaced `type` URIs.
- Three conformance levels: Level 1 (Notification), Level 2 (Interactive), Level 3 (Negotiated).
- Transport-agnostic core with non-normative appendix covering SSE, WebSocket, local IPC, and stdio JSON-RPC.
- Security threat model addressing producer dishonesty, information disclosure, and event flooding.
- Internationalization guidance covering language declaration, locale negotiation, and Unicode handling.

#### Schemas (`schemas/`)
- JSON Schemas for the envelope and all twelve core event types.
- JSON Schemas for subscription request, subscription accepted, subscription rejected, confirmation reply, and clarification reply messages.
- Canonical JSON-LD context document at `schemas/context/aaep-v1.jsonld`.

#### Conformance suite (`conformance/`)
- Installable Python package `aaep-conformance`.
- Level 1, Level 2, and Level 3 test suites.
- 29 self-tests covering envelope, lifecycle, tools, streaming, confirmation, handshake, safety, and reporter logic.
- Machine-readable conformance reports in JSON and HTML formats.

#### Reference implementations (`examples/`)
- **Producers:** Python minimal, Python LangChain integration, Python Anthropic SDK integration, Python Microsoft Agent Framework integration, TypeScript minimal.
- **Subscribers:** CLI debug, NVDA add-on prototype, web subscriber (React), Narrator bridge prototype.
- **Bridges:** Model Context Protocol (MCP) to AAEP, OpenTelemetry to AAEP.
- **Extensions:** Multilingual African languages (Yoruba, Hausa, Igbo), Medical HIPAA-aware extension.

#### Tools (`tools/`)
- `aaep-validate`: validates a single event against its schema.
- `aaep-capture`: captures a live AAEP event stream.
- `aaep-replay`: replays captured streams against subscribers.

#### Guides (`guides/`)
- Implementer's Guide with five integration patterns: middleware-based, callback-based, decorator-based, event-emitter-based, and manual-loop.
- Subscribers' Guide for assistive technology vendors.
- Extensions Guide for designing and publishing AAEP extensions.
- Quickstart tutorial.
- FAQ.

#### Governance (`governance/`)
- Governance document defining decision-making process, maintainer roles, and foundation transition criteria.
- Contribution guide with AAEP Change Proposal (ACP) workflow.
- Code of Conduct based on Contributor Covenant 2.1.
- Security disclosure policy with 90-day coordinated disclosure timeline.
- Maintainers list, extensions registry, adopters list, roadmap, trademark policy.
- ACP-0001 (Protocol Launch) and ACP-0002 (Multilingual Extension), plus the ACP template.

#### Repository infrastructure
- `README.md`, `LICENSE` (split-license notice), `LICENSE-MIT`, `LICENSE-CC-BY-4.0`, `NOTICE`.
- `CITATION.cff` for academic citation.
- `.gitignore` and `.editorconfig`.
- GitHub Actions workflows: conformance tests, schema validation, spec build, website publication.
- Issue templates for bug reports, feature requests, and spec clarifications.
- Pull request template with mandatory accessibility implications section.
- `CODEOWNERS`, `dependabot.yml`, `FUNDING.yml`.

#### Website (`website/`)
- Source for `https://aaep-protocol.org`.
- Landing page, 404 page, accessibility-first stylesheet.
- Build script that renders spec, guides, and governance from markdown to HTML.
- Canonical schema URLs hosted at `https://aaep-protocol.org/schemas/v1/`.

### Stability commitments

- Backward-compatible schema and behavioral stability throughout the v1.x series.
- Full support window: June 2026 through June 2031 (5 years).
- Security-only maintenance: through June 2033 (2 additional years).

### Known limitations of v1.0.0

- No production assistive technology integration ships with this release. NVDA, JAWS, Narrator, VoiceOver, and TalkBack support is on the v1.x roadmap.
- No external organizations are listed as production adopters at launch (per the empty-by-design `ADOPTERS.md`).
- The foundation transition has not yet begun; the protocol is governed during a bootstrap period per `GOVERNANCE.md`.

---

## Version history summary

| Version | Date       | Status                |
|---------|------------|-----------------------|
| 1.0.0   | 2026-06-30 | Initial public release |

---

[1.0.0]: https://github.com/Ramseyxlil/aaep/releases/tag/v1.0.0