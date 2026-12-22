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
- *Nothing yet.*

### Changed
- *Nothing yet.*

### Deprecated
- *Nothing yet.*

### Removed
- *Nothing yet.*

### Fixed
- *Nothing yet.*

### Security
- *Nothing yet.*

---

## [1.0.3] - 2026-12-22

**The release 1.0.2 was meant to be.** Same fixes, same contents, now on every
package.

1.0.2 published successfully to both npm packages and to 8 of the 12 PyPI
packages. Four PyPI uploads were rejected:

```
400 'Development Status: 4 - Beta' is not a valid classifier.
```

`aaep-minimal-producer`, `aaep-langchain-producer`, `aaep-maf-producer` and
`aaep-ext-african-languages` each carried classifiers written with a single
colon where PyPI requires a double one, 51 of them in total. A find-and-replace
had shortened the separator months earlier. Nothing catches an invalid
classifier before the upload itself: the wheels build, the tests pass, the
audits pass, and PyPI is the first thing in the chain that validates one, by
which point the tag exists and cannot be moved.

So the four stayed at 1.0.0 while everything else moved to 1.0.2. **1.0.3
carries the same fixes to all fourteen packages at one version**, so no package
is left behind and nobody has to work out which version has which fix.

Nothing in the contents changed between 1.0.2 and 1.0.3. Everything listed
under 1.0.2 below applies to 1.0.3, and the security fixes in particular reach
`aaep-minimal-producer`, `aaep-langchain-producer` and `aaep-maf-producer` for
the first time here.

### Fixed
- 51 invalid PyPI classifiers across four packages, which is what blocked those
  uploads. Every classifier in the repository is now checked against
  `trove-classifiers`, the list PyPI itself validates against, by
  `scripts/check-classifiers` on every push and pull request.
- A GitHub Actions annotation in the website deploy that had been written with
  single colons, so it printed a line instead of raising an annotation. Found
  by diffing every file against its state before the same find-and-replace,
  which turned up this one remaining case and nothing else.

### Added
- `scripts/check-classifiers`, which fails on a classifier PyPI would reject
  and suggests the repaired form.
- `scripts/check-workflow-commands`, which fails on a workflow command written
  with single colons.
- `scripts/check-separator-collapse`, which compares every file against its
  pre-cleanup state and reports any line that differs only by a shortened
  separator.

---

## [1.0.2] - 2026-12-22

A correctness and safety release. The specification, the schemas and the wire
format are unchanged: every implementation that conformed to 1.0.0 still
conforms. What changed is that several of the reference implementations did
not do what 1.0.0 said they did.

**Numbered 1.0.2, not 1.0.1.** Both npm packages already published a 1.0.1 in
June 2026, and a version number cannot be reused on a registry, so 1.0.2 is
the lowest patch version free for every package at once. There is no 1.0.1 of
the Python packages and there never will be.

**If you implement AAEP and run the conformance suite, re-run it.**
Conformance check `L1-SAFETY-007` now **fails** where it previously only
warned, when a producer puts a secret in `args_summary`, `summary_*`,
`consequence` or a confirmation `action`. The check was also rewritten: it
used to fire on correctly redacted output, so a passing run before this
release did not mean what it looked like. See the Security section below.

Two of those matter most. Unclassified tool calls were treated as safe rather
than as unexamined, so the confirmation safeguard never saw the calls whose
consequences nobody had assessed. And `aaep-validate`, installed from PyPI,
could not validate anything at all, because the published wheel shipped
without the schemas and the names it looked for did not exist.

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
- Tests for the six packages that had none: the CLI debug subscriber, the
  Narrator bridge, the NVDA add-on, the OpenTelemetry bridge, the multilingual
  extension and the React web subscriber. 835 tests in all, covering which
  ARIA live region a summary reaches, whether a confirmation gesture answers
  the request the user was just read, and whether a Yoruba tone mark survives
  on its way to a speech engine. None of them need NVDA, Narrator, Windows or
  a screen reader running.
- Tests for `aaep-validate`, which had none. One of them walks the schema map
  and asserts every file it names exists, which is the check that was missing
  when the broken map shipped.
- Tests for `aaep-capture` and `aaep-replay`, which had none, including a
  round trip that captures a live stream, validates it, replays it and
  captures it again.
- New CI workflow `Package Tests`, which runs every package's test suite.
  Before it, CI ran two of the fourteen suites in the repository.
- New CI job `Installed wheels carry the schemas`, which builds each wheel,
  installs it in a clean environment outside the repository and runs the tools
  from there. Run inside a checkout, both packages fall back to the
  repository's `schemas/` directory, which is what hid the packaging bug.
- `scripts/check-installed-wheels`, the script that job runs.
- Documentation for `aaep-capture` and `aaep-replay`, which were listed as
  released but never described.

### Changed
- Every package version is now 1.0.1. `aaep-narrator-bridge` and the NVDA
  add-on were still at 0.1.0, two versions behind the rest of the repository
  and behind the protocol they implement.
- The Node version in CI is now 22 rather than 20.
- Library dependency ranges were raised across every package to clear all 54
  open advisories. Both npm lockfiles were regenerated and now report no
  vulnerabilities; the `npm audit` jobs no longer carry `continue-on-error`
  and are required checks.

### Deprecated
- *Nothing yet.*

### Removed
- *Nothing yet.*

### Fixed
- `aaep-validate` could not validate any event. All twelve entries in its
  schema map named files that do not exist, such as
  `agent_session_started.json` for a file called
  `core/agent.session.started.schema.json`, so every validation ended in
  `FileNotFoundError`. The map is now derived from the event type names, and
  the envelope `$ref` resolves, so envelope-level fields are checked instead
  of being reported as unresolvable.
- The `aaep-tools` and `aaep-conformance` wheels shipped without a single
  schema. `package-data` declared `schemas/*.json` for a directory that was
  never created, and both packages fall back to the repository's `schemas/`
  directory, so every test and every local run found the schemas through the
  fallback. Installed from PyPI, with no checkout above it, neither package
  could load the envelope schema. Both now copy the repository schemas into
  the package at build time, from the one committed copy.
- The React subscriber's confirmation dialog said "Auto-rejects in 2:30" and
  then did nothing when the countdown reached zero. Someone who reads slowly,
  or who stepped away, came back to a dialog past its deadline and an agent
  still waiting. It now rejects when the countdown ends.
- The CLI debug subscriber built reply timestamps with `datetime.utcnow()`,
  which is deprecated and returns a time with no timezone attached. Replies
  now carry timezone-aware UTC.
- `recommended_pace` in the multilingual extension returned the pace table's
  own dictionary, so a subscriber clamping the default to its speech engine's
  range changed the recommendation for every other caller in the process.
- The Narrator bridge, the NVDA add-on and the React subscriber each told
  users a feature was "not yet implemented in v0.1", a version that no longer
  exists. The features are still missing; the sentences no longer name a
  version.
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
- The OpenTelemetry bridge recorded an omitted `irreversible` on an
  `awaiting.confirmation` event as `false`, while recording the same omission
  on `tool.invoked` as unclassified. An operator reading the trace would have
  seen an assessment nobody made. Both now report `"unclassified"`.
- Secrets nested inside tool arguments no longer reach the event stream.
  `safe_args_summary` checked only the outermost argument names, so a secret
  one level down, such as `{"config": {"api_key": "..."}}` or
  `{"headers": [{"Authorization": "Bearer ..."}]}`, was written out in full.
  That summary goes into `args_summary` on every tool event and into the
  action text of `agent.awaiting.confirmation`, both of which reach every
  connected subscriber and are routinely written to disk by `aaep-capture`,
  so an API key, password or bearer token could be disclosed to anything
  listening. The top-level check worked, which is what kept this hidden: the
  control was in place and was being bypassed rather than missing.
  Chapters 4 and 10 state that a producer MUST NOT put secrets in a
  human-readable field, so this was a bypass of a normative rule.

  The helper now walks dictionaries, lists, tuples and sets to a depth of
  four, applying the same check at every level, and renders anything deeper
  as `[truncated]` rather than showing an unchecked value. It also redacts
  secrets that travel inside a string, where no field-name check can see
  them: `Bearer` and `Basic` header values, `token=`, `key=`, `password=`
  and `secret=` query parameters, credentials embedded in a URL, PEM private
  key blocks, JSON Web Tokens, and the recognisable key shapes used by AWS,
  GitHub, GitLab, Slack, Stripe, Google and the `sk-` family. Arguments that
  are not secrets still come through, because a summary that hides
  everything tells the person being asked to approve an action nothing about
  what they are approving.

  All five affected packages share this one helper, so all five are fixed by
  it: `aaep-minimal-producer`, `aaep-langchain-producer`,
  `aaep-anthropic-sdk-producer`, `aaep-maf-producer` and `aaep-mcp-bridge`.
  The TypeScript producer carried the same flaw in its own `safeArgsSummary`
  and is fixed to match. Reported by jikala. GHSA-f4g7-qcfc-2gj6.
- Conformance check `L1-SAFETY-007` could not tell a redacted value from a
  disclosed one. It matched secret-looking words as substrings, so
  `password=[redacted]`, which names a password and reveals nothing, failed
  exactly as `password=swordfish` did, and the nested disclosure above
  passed. A check that fires on correct behaviour is a check that gets
  ignored, which is why it was only a warning. It now looks for a
  secret-named field followed by a value that was not withheld, and for
  credential shapes in any user-facing field, and a disclosure is an error
  rather than a warning, because Chapters 4 and 10 state the rule as MUST
  NOT.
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

| Version | Date       | Status                           |
|---------|------------|----------------------------------|
| 1.0.3   | 2026-12-22 | Correctness and safety release, all packages |
| 1.0.2   | 2026-12-22 | Partial: npm and 8 of 12 PyPI packages |
| 1.0.0   | 2026-06-30 | Initial public release           |

---

[1.0.3]: https://github.com/Ramseyxlil/aaep/releases/tag/v1.0.3
[1.0.2]: https://github.com/Ramseyxlil/aaep/releases/tag/v1.0.2
[1.0.0]: https://github.com/Ramseyxlil/aaep/releases/tag/v1.0.0
