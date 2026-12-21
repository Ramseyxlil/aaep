# Draft answers: OpenSSF Best Practices badge (passing level)

Draft answers for https://www.bestpractices.dev, written against what this
repository actually contains, not against what it intends to contain.

**Read before pasting.** Answers marked **BLOCKED** depend on a step in
[`MAINTAINER_SETUP.md`](MAINTAINER_SETUP.md) that needs doing first. Complete
the step, then give the answer.

Each entry gives the criterion name, the answer to select, and the URL or
justification text to paste.

---

## Basics

| Criterion | Answer | Paste |
|---|---|---|
| `description_good` | Met | The README opens with a one-sentence description and a "What this is, in one paragraph" section. https://github.com/Ramseyxlil/aaep#readme |
| `interact` | Met | https://github.com/Ramseyxlil/aaep/blob/main/governance/SUPPORT.md explains that questions go to Discussions, bugs to Issues, and security reports to Private Vulnerability Reporting. |
| `contribution` | Met | https://github.com/Ramseyxlil/aaep/blob/main/governance/CONTRIBUTING.md |
| `contribution_requirements` | Met | CONTRIBUTING.md states the requirements: Conventional Commits, DCO sign-off with `git commit -s`, an accessibility implications section on every pull request, and the ACP process for normative changes. The pull request template repeats them as a checklist. |
| `license_location` | Met | https://github.com/Ramseyxlil/aaep/blob/main/LICENSE, with https://github.com/Ramseyxlil/aaep/blob/main/LICENSE-MIT and https://github.com/Ramseyxlil/aaep/blob/main/LICENSE-CC-BY-4.0 |
| `floss_license` | Met | MIT for code, CC-BY-4.0 for the specification text. Both are FLOSS licences. |
| `floss_license_osi` | Met | MIT is OSI-approved. The split is deliberate: code MIT, specification text CC-BY-4.0, so that the specification can be reproduced with attribution while implementations stay unencumbered. |
| `documentation_basics` | Met | https://aaep-protocol.org/guides/ holds the Quickstart, the Implementer's Guide, the Subscribers' Guide, the Extensions Guide and the FAQ. |
| `documentation_interface` | Met | The specification at https://aaep-protocol.org/spec/ defines the full external interface: the event envelope, twelve core event types, the subscription handshake, and the confirmation protocol. JSON Schemas for every event type are at https://aaep-protocol.org/schemas/v1/ |
| `sites_https` | Met | https://aaep-protocol.org and https://github.com/Ramseyxlil/aaep both serve HTTPS. |
| `discussion` | **BLOCKED** | Needs section 5 of MAINTAINER_SETUP.md. Once Discussions is enabled: https://github.com/Ramseyxlil/aaep/discussions |
| `english` | Met | All documentation is in English. The protocol itself carries multilingual content, and the multilingual extension ships Yoruba, Hausa and Igbo translations, but the project's own documentation is English. |
| `maintained` | Met | The project is actively maintained. `governance/GOVERNANCE.md` §0 states the current maintainer count and which governance bodies are planned. |

---

## Change control

| Criterion | Answer | Paste |
|---|---|---|
| `repo_public` | Met | https://github.com/Ramseyxlil/aaep |
| `repo_track` | Met | Git. |
| `repo_distributed` | Met | Git is a distributed version control system. |
| `repo_interim` | Met | Work is pushed as commits on `main` and on branches between releases, so interim versions are always available. |
| `version_unique` | Met | Packages carry a version in `pyproject.toml` or `package.json`; the specification carries one in `spec/SPEC.md`. The release workflow refuses to run if a tag's version does not match every package's declared version. |
| `version_semver` | Met | Semantic Versioning 2.0.0, with protocol-specific conventions documented in https://github.com/Ramseyxlil/aaep/blob/main/CHANGELOG.md and https://aaep-protocol.org/spec/12-versioning.html |
| `version_tags` | Met | Releases are tagged `vMAJOR.MINOR.PATCH`, which is what triggers `.github/workflows/release.yml`. |
| `release_notes` | Met | https://github.com/Ramseyxlil/aaep/blob/main/CHANGELOG.md follows Keep a Changelog. The release workflow also generates GitHub release notes that link to it. |
| `release_notes_vulns` | Met | CHANGELOG.md has a `Security` section per release, and `governance/SECURITY.md` §5.2 and §6.2 commit to recording fixes and crediting reporters there as well as in the GitHub advisory. |

---

## Reporting

| Criterion | Answer | Paste |
|---|---|---|
| `report_process` | Met | https://github.com/Ramseyxlil/aaep/blob/main/governance/SUPPORT.md |
| `report_tracker` | Met | https://github.com/Ramseyxlil/aaep/issues, with seven YAML issue forms covering bugs, features, specification clarifications, specification change proposals, new extensions, conformance suite issues and documentation. Blank issues are disabled so every report arrives with the information needed to act on it. |
| `report_responses` | Met | SUPPORT.md states that issues are triaged when read, with no fixed response time, and gives typical turnarounds for Discussions, issues, security reports and pull requests. |
| `enhancement_responses` | Met | Feature requests use a dedicated form; substantive protocol changes go through the ACP process in `governance/proposals/`, which records acceptance or rejection with reasoning on the pull request. |
| `report_archive` | Met | GitHub Issues and, once enabled, Discussions are publicly archived and searchable. |
| `vulnerability_report_process` | Met | https://github.com/Ramseyxlil/aaep/blob/main/governance/SECURITY.md and https://aaep-protocol.org/.well-known/security.txt (RFC 9116). |
| `vulnerability_report_private` | **BLOCKED** | Needs section 1 of MAINTAINER_SETUP.md. Once Private Vulnerability Reporting is enabled: reports go to https://github.com/Ramseyxlil/aaep/security/advisories/new, with security@aaep-protocol.org as a second channel for anyone who cannot use GitHub. |
| `vulnerability_report_response` | Met | SECURITY.md §5 commits to acknowledgement within 3 working days and a first assessment within 10 working days, and to telling the reporter before a target slips rather than after. |

---

## Quality

| Criterion | Answer | Paste |
|---|---|---|
| `build` | Met | Python packages build with `python -m build`; the TypeScript packages with `npm run build`; the website with `website/build.sh`. All three run in CI. |
| `build_common_tools` | Met | setuptools and `build` for Python, `tsc` and npm for TypeScript, bash and Python for the site build. |
| `build_floss_tools` | Met | Every build tool is FLOSS. |
| `test` | Met | `conformance/tests/` holds 65 tests, including property-based tests. Four producers have their own suites. The conformance suite itself tests any producer over the wire at three levels, which is the test that matters: it checks an implementation against the specification rather than against its own assumptions. |
| `test_invocation` | Met | `pytest` from a package directory, `npm test` for the TypeScript packages. Each package README documents its own command, and says plainly when a package has no tests. |
| `test_most` | Met | The conformance suite, the shared emitter, the risk classification in every producer and bridge, and the envelope and schema validators all have tests. Six packages have no test suite yet: `tools/aaep-tools`, the OpenTelemetry bridge, the multilingual extension, the CLI subscriber, the Narrator bridge and the React subscriber. Each of their READMEs says so. |
| `test_continuous_integration` | Met | https://github.com/Ramseyxlil/aaep/actions. Nine workflows run on every push and pull request: conformance tests, spec build, schema validation, site quality (links and WCAG 2.2 AA), repository hygiene, CodeQL, supply chain, Scorecard and release. |
| `test_policy` | Met | CONTRIBUTING.md and the pull request template both require tests with a change, and the template asks for the conformance suite result. |
| `tests_are_added` | Met | The most recent change is an example: the fail-closed risk classification work added negative tests through each producer's real adapter, a conformance check (`L2-CONF-007`), a conformance scenario (`L2-CONF-UNCLASSIFIED`), and property-based tests. |
| `tests_documented_added` | Met | Documented in CONTRIBUTING.md and enforced by the pull request template checklist. |
| `warnings` | Met | ruff and mypy in strict mode are configured in every Python `pyproject.toml`; `tsc --noEmit` type-checks the TypeScript and runs in `schema-validation.yml`. |
| `warnings_fixed` | Met | The build and the test suites run clean. Two upstream deprecation warnings remain: `jsonschema.RefResolver` in `conformance/aaep_conformance/checks/envelope.py`, and a pytest-asyncio fixture-scope notice. Both come from dependencies; the first needs a dependency change, tracked separately. |
| `warnings_strict` | Met | `[tool.mypy] strict = true` in every Python package; ruff selects pycodestyle, pyflakes, isort, bugbear, comprehensions, pyupgrade and ruff-specific rules. |

---

## Security

| Criterion | Answer | Paste |
|---|---|---|
| `know_secure_design` | Met | https://aaep-protocol.org/spec/10-security.html defines the threat model with eight enumerated threats and their mitigations, and the trust boundaries. SECURITY.md §7 restates the model and names what is outside it. The protocol's central safety property is that an irreversible, high-risk action must default to reject, which the conformance suite tests and the reference implementations enforce at runtime. |
| `know_common_errors` | Met | The specification addresses injection into announced text, replay of confirmation replies, confirmation phishing, event flooding, secret disclosure through `args_summary`, and producer impersonation. The reference emitter redacts secret-looking argument values before an event goes on the wire, and there is a conformance check for that. |
| `crypto_published` | N/A | AAEP defines no cryptographic algorithms. It relies on TLS at the transport layer and, at Level 3, on signed producer manifests using standard signature schemes. |
| `crypto_call` | Met | Where the reference implementations touch cryptography they use the `cryptography` package rather than implementing primitives. |
| `crypto_floss` | Met | `cryptography` and the platform TLS stacks are FLOSS. |
| `crypto_keylength` | N/A | No key lengths are specified by the protocol; signed manifests defer to the signature scheme in use. |
| `crypto_working` | Met | No broken algorithm is specified or used. |
| `crypto_weaknesses` | Met | The specification does not mandate MD5, SHA-1, DES or RC4. |
| `crypto_pfs` | Met | Transport security is TLS, which provides forward secrecy with modern cipher suites. The protocol does not override the transport's cipher selection. |
| `crypto_password_storage` | N/A | AAEP stores no passwords and has no accounts. |
| `crypto_random` | Met | Identifiers and reply tokens are generated with `secrets.token_hex` in Python and the equivalent in TypeScript, not with `random`. SECURITY.md and the specification state that reply tokens are **not** security credentials: they carry enough entropy to prevent accidental collision, and authorisation is the transport's job. |
| `delivery_mitm` | Met | Packages are distributed through PyPI and npm over HTTPS. The release workflow signs every file with Sigstore, publishes PEP 740 attestations to PyPI, uses `npm publish --provenance`, and generates GitHub build provenance attestations. Verification commands are in the generated release notes and in MAINTAINER_SETUP.md §6. |
| `delivery_unsigned` | Met | Releases are signed, as above. PyPI publishing uses Trusted Publishing, so no long-lived upload token exists. |
| `vulnerabilities_fixed_60_days` | Met | SECURITY.md §5 targets 30 days for critical and high, 90 for medium, 180 for low, from confirmation. The medium and low targets exceed 60 days. |
| `vulnerabilities_critical_fixed` | Met | No unfixed critical vulnerability is known. |
| `no_leaked_credentials` | Met | gitleaks over the full history reports no leaks. `.gitleaks.toml` allowlists the specification's example `reply_token` values, the RFC 6455 example WebSocket nonce, and the fake credentials used by the argument-redaction tests, each by literal value rather than by path. gitleaks also runs in CI on every push, over full history. Enable push protection as well; see MAINTAINER_SETUP.md §3. |

---

## Analysis

| Criterion | Answer | Paste |
|---|---|---|
| `static_analysis` | Met | CodeQL with the `security-and-quality` query set, for `python` and `javascript-typescript`, on every push and pull request and weekly: `.github/workflows/codeql.yml`. Plus ruff and mypy in strict mode, and `tsc --noEmit`. |
| `static_analysis_common_vulnerabilities` | Met | CodeQL's security queries cover injection, path traversal and the rest of its catalogue for both languages. |
| `static_analysis_fixed` | Met | CodeQL findings appear in the Security tab and are addressed before release. |
| `static_analysis_often` | Met | On every push, every pull request, and weekly on a schedule, so queries released after a file was written still get applied to it. |
| `dynamic_analysis` | Met | Property-based tests with Hypothesis in `conformance/tests/test_properties.py` fuzz the envelope validators and the schema validators, asserting that malformed or hostile input is reported rather than raising out of the validator. They run as their own CI step with a fixed seed. The conformance suite is itself dynamic analysis: it drives a running producer over HTTP and checks its behaviour against the specification. |
| `dynamic_analysis_unsafe` | N/A | No memory-unsafe language is used. Python and TypeScript only. |
| `dynamic_analysis_enable_assertions` | Met | Tests run with assertions enabled; Python is not run with `-O`. |
| `dynamic_analysis_fixed` | Met | The fail-closed risk classification change was fixed and covered by new tests at every level: unit, adapter, conformance and property-based. |

---

## Criteria worth re-reading before you submit

Three answers above state a limitation directly:

- `test_most` names the six packages with no tests.
- `warnings_fixed` names the two upstream deprecation warnings.
- `vulnerabilities_fixed_60_days` notes that the medium and low targets exceed
  60 days.

Leave them as they are. The badge is a claim anyone can check against the
repository, so each answer should match what is there.
