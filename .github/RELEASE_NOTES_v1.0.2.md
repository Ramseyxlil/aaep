# AAEP v1.0.2

A correctness and safety release. **The specification, the schemas and the wire format are unchanged.** Every implementation that conformed to 1.0.0 still conforms, and no event a 1.0.0 producer emits becomes invalid.

What changed is that several of the reference implementations did not do what 1.0.0 said they did.

## If you implement AAEP, read this part

**Re-run the conformance suite.** Conformance check `L1-SAFETY-007` now **fails** where it previously only warned, when a producer puts a secret into `args_summary`, `summary_terse`, `summary_normal`, `summary_detailed`, `consequence`, or the `action` text of a confirmation.

The check was also rewritten, and this is the part worth your attention: it used to match secret-looking words as substrings, so it could not tell `password=[redacted]` from `password=swordfish`. Both failed. A nested disclosure such as `config={'api_key': 'abc123'}` passed. **A green run against the old check did not mean what it looked like.** Chapters 4 and 10 state the rule as MUST NOT, so a disclosure is now reported as an error.

If your producer redacts correctly, you should find the suite is quieter than before, not noisier: the false positives on correct output are gone.

## Why 1.0.2 and not 1.0.1

Both npm packages published a 1.0.1 in June 2026, and a version number cannot be reused on a registry. 1.0.2 is the lowest patch version that was free for all fourteen packages at once, so every package is released at the same number. There is no 1.0.1 of any Python package and there never will be.

## Security

**Secrets nested inside tool arguments no longer reach the event stream.** `safe_args_summary` checked only the outermost argument names, so a secret one level down was written out in full:

```
{"config": {"api_key": "..."}}                 -> config={'api_key': '...'}
{"headers": [{"Authorization": "Bearer ..."}]} -> headers=[{'Authorization': 'Bearer ...'}]
```

That summary goes into `args_summary` on every tool event and into the action text of `agent.awaiting.confirmation`. Both reach every connected subscriber and are routinely written to disk by `aaep-capture`, so an API key, password or bearer token could be disclosed to anything listening. The top-level check worked, which is what kept this out of sight: the control was in place and was being bypassed rather than missing.

The helper now walks dictionaries, lists, tuples and sets to a depth of four, applying the check at every level, and renders anything deeper as `[truncated]` rather than showing a value the check never reached. It also redacts secrets carried inside a string, where no field-name check can see them: `Bearer` and `Basic` header values, `token=`, `key=`, `password=`, `secret=`, `auth=` and `credential=` parameters, credentials embedded in a URL, PEM private key blocks, JSON Web Tokens, and the key shapes used by AWS, GitHub, GitLab, Slack, Stripe, Google and the `sk-` family.

Arguments that are not secrets still come through. The summary is read aloud to the person being asked to approve an action, so hiding everything would have been its own failure.

Affects `aaep-minimal-producer`, `aaep-langchain-producer`, `aaep-anthropic-sdk-producer`, `aaep-maf-producer` and `aaep-mcp-bridge`, all of which share the one helper, plus `@aaep/typescript-producer`, which carried the same flaw in its own implementation. Reported by **jikala**. GHSA-f4g7-qcfc-2gj6.

**Unclassified tool calls now fail closed** across every reference producer, bridge and extension. Previously a tool with no risk classification was reported as `risk_level: "low"` and `irreversible: false`, so the confirmation safeguard never saw the calls whose consequences nobody had assessed. An unclassified tool is now treated as high risk and irreversible. Integrators who want the old behaviour can set `allow_unclassified`, which logs a warning on every unclassified call.

The Anthropic SDK adapter and the Microsoft Agent Framework middleware now accept `low_risk_tools`, because without it there was no way to declare a tool safe and every unlisted tool would have been gated. The LangChain callback handler now emits `agent.awaiting.confirmation`, which it previously never did at any risk level.

## Fixed

**`aaep-validate` could not validate anything.** All twelve entries in its schema map named files that do not exist, so every validation ended in `FileNotFoundError`. The map is now derived from the event type names, and the envelope `$ref` resolves, so envelope-level fields are checked instead of being reported as unresolvable.

**The `aaep-tools` and `aaep-conformance` wheels shipped without a single schema.** `package-data` declared a directory that was never created, and both packages fall back to the repository's `schemas/`, so every test and every local run found the schemas through the fallback. Installed from PyPI, with no checkout above it, neither package could load the envelope schema. Both now copy the schemas into the package at build time, and a CI job installs each wheel outside the repository and runs the tools from there.

**The React subscriber's confirmation dialog promised an auto-reject it never performed.** It rendered "Auto-rejects in 2:30" and did nothing at zero, leaving the agent waiting on somebody who had already run out of time.

**The OpenTelemetry bridge contradicted itself about unclassified risk**, recording an omitted `irreversible` as `false` on a confirmation while recording the same omission as unclassified on a tool invocation.

Also: `datetime.utcnow()` in the CLI subscriber's reply timestamps, a shared mutable returned by `recommended_pace`, and three messages that told users a feature was "not yet implemented in v0.1", a version that no longer exists.

## Added

Tests for the six packages that had none: the CLI debug subscriber, the Narrator bridge, the NVDA add-on, the OpenTelemetry bridge, the multilingual extension and the React web subscriber. CI previously ran two of the fourteen test suites in the repository; it now runs all of them. The emphasis is on what decides whether the protocol works for the person it is for: which ARIA live region a summary reaches, whether a confirmation gesture answers the request the user was just read, and whether a Yoruba tone mark survives on its way to a speech engine.

Also tests for `aaep-validate`, `aaep-capture` and `aaep-replay`, which had none, and `guides/TOOLS_GUIDE.md`, which documents all three for the first time.

## Changed

Every dependency updated to clear all 54 open advisories. Both npm lockfiles were regenerated and report no vulnerabilities, and the `npm audit` jobs no longer carry `continue-on-error`.

`aaep-narrator-bridge` and the NVDA add-on were still at 0.1.0, two versions behind the rest of the repository. Both are now at the common version, and `aaep-narrator-bridge` is in the release workflow for the first time, having been in neither the build nor the publish matrix.

`governance/ROADMAP.md` has been rewritten against what the repository actually contains. Every subscriber, bridge and extension it listed as future work is in the v1.0.0 tag.

## Verifying this release

Every artifact is signed with Sigstore and carries a CycloneDX SBOM and a GitHub build provenance attestation. The Python packages are published to PyPI through Trusted Publishing and the npm packages through npm trusted publishing, so no long-lived upload token exists for either.

```bash
gh attestation verify aaep_tools-1.0.2-py3-none-any.whl --repo Ramseyxlil/aaep
npm view @aaep/typescript-producer@1.0.2
```

## Full detail

[`CHANGELOG.md`](https://github.com/Ramseyxlil/aaep/blob/main/CHANGELOG.md).
