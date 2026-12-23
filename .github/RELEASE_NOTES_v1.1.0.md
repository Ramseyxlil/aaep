# AAEP v1.1.0

The first minor release. **Backward-compatible additions only.** Every implementation that conformed to 1.0.0 conforms to 1.1.0 unchanged, and the conformance suite proves it rather than asserting it: `L1-COMPAT-001` validates every event against the envelope schema as it shipped in 1.0.0, kept byte for byte in the suite's fixtures rather than reconstructed, because a reconstruction would be written by whoever is making the change it is meant to catch.

## If you implement AAEP, read this part

Three things to do, in this order.

**1. Re-run the conformance suite.** It has four new checks:

| Check | What it does |
|---|---|
| `L1-ENV-009` | Validates the two new envelope fields |
| `L1-COMPAT-001` | Validates that your 1.1 events are still valid 1.0 events |
| `L1-SAFETY-008` | Fails a stream where every tool call is reported as low risk and reversible with no evidence that anything was assessed |
| `L2-TOOL-005` | Now reports on a stream containing two identical tool invocations, where it used to raise `ValueError` |

**2. Check your risk classification against §6.4.2.** A producer must not treat a missing risk classification as equivalent to `risk_level: "low"` and `irreversible: false`. If yours filled an unknown classification with permissive defaults, it was claiming an assessment it had not made, and `L1-SAFETY-008` now says so. This is Threat T9, and it needs no attacker: it happens whenever an agent is handed a tool the integrator did not classify, which is the normal case for tools discovered at runtime.

**3. Nothing else.** No required field changed. No event type changed. No schema became stricter.

### If you depend on the published packages

Three of them dropped dependencies that nothing imported. `aaep-conformance` no longer pulls in `pyld`, `pyyaml`, `jinja2`, `pydantic` or `cryptography`; `aaep-minimal-producer` no longer pulls in `pydantic`. If your own code relied on one of those arriving transitively, declare it yourself.

The Narrator bridge dropped its `[ui]` extra, which installed `pystray` and `pillow` for a system tray icon and configuration window the prototype does not have.

## What is new in the protocol

Two optional envelope fields, one normative rule, and a way to report something next to a conformance level without it being part of one.

**`pace_wpm`** (§3.4.5), an integer from 80 to 600, recommends the speech rate for an event's human-readable strings. A hint: a subscriber may ignore it, must clamp it rather than refuse an event over it, and **must not apply it in preference to a rate the user set**. Somebody who reads at 400 words per minute chose that, and a producer recommending 130 must not take it from them.

**`cognitive_load`** (§3.4.6), one of `low`, `standard` or `reduced`, says how much an event asks of the person receiving it. `reduced` describes what the producer did to the text, not how important the event is; `urgency` is the field for importance. An absent value means the producer has not assessed it, which is **not** the same as `standard`.

Both come from [ACP-0004](https://github.com/Ramseyxlil/aaep/blob/v1.1.0/governance/proposals/ACP-0004-pace-and-cognitive-load.md). Writing four screen reader integrations against them is what settled their wording: VoiceOver's scripting interface carries no speech rate at all, so the user's rate always governs there, and Speech Dispatcher's rate is relative to whatever the output module calls normal rather than absolute. Both of those shaped §3.4.5 more than a feature request would have. [`guides/SPEECH_HINTS.md`](https://github.com/Ramseyxlil/aaep/blob/v1.1.0/guides/SPEECH_HINTS.md) is the practical version.

**Optional conformance dimensions** (§9.7), **multilingual** and **medical-profile**, are reported next to a level and never as part of one. A level is a conformance claim; a dimension is a label. A dimension can come back **not applicable**, which is not a failure, and a dimension that fails to compute cannot cost you the run.

## New in this release

**Two more screen readers.** A **VoiceOver bridge** for macOS, speaking through VoiceOver's own AppleScript interface with a `say` fallback and asking questions through a native alert. An **Orca bridge** for Linux, speaking through Speech Dispatcher, the server Orca itself uses, so announcements come out in the user's voice and queue against Orca's speech rather than colliding with it. Both are prototypes, neither is on PyPI, and **neither has been through a session with somebody who uses the screen reader it targets.** That, rather than any missing feature, is what keeps them prototypes.

**The NVDA add-on is installable.** It builds as a `.nvda-addon` in CI and is attached to this release.

**Both extensions reached 1.0.** The multilingual extension gained right-to-left support for Arabic and Hebrew, language detection hints that report their basis and confidence rather than returning a bare tag, and RFC 4647 fallback chains. The medical extension gained patterns for all 18 Safe Harbor identifier categories with a coverage table saying how far each one goes, capability negotiation with the asymmetric redaction rule, and audit log integration through a sink rather than a field.

**A threat model.** [`governance/THREAT_MODEL.md`](https://github.com/Ramseyxlil/aaep/blob/v1.1.0/governance/THREAT_MODEL.md) records the assets, the trust boundaries, nine threats with their mitigations and where each one is tested, and a section on what is **not** mitigated. Signed manifests are unimplemented, transport authentication is the integrator's job, an attacker with code execution on the machine wins, and there has been no external audit.

## Security

Two defects fixed in the reference implementations, both found by reading what the scanners reported rather than by a report from outside.

**A session task could be collected while it was still running.** Seven handlers started work with `asyncio.create_task` and dropped the only strong reference to it. The event loop keeps a weak one, so the task could be garbage collected part way through, and the symptom was a session that stopped emitting events with nothing in the log to say why. For somebody listening through a screen reader, announcements stop and the agent looks like it hung.

**Five modules called `sys.exit(2)` at import time** when a dependency was missing, which ends whatever imported them. A library does not get to make that call. Each now holds the failure and reports it from the command, with the same message and the same exit code a person saw before.

Also fixed: `cognitive_load: "reduced"` did nothing in the NVDA add-on or the Narrator bridge, because both computed the §3.4.6 adjustment and then announced at a hardcoded low priority; the React subscriber never displayed a conforming `choices` list, because it read only the 1.0.0 `options` spelling; the MCP bridge answered 200 to a refused reply; and every dependency floor that still admitted a release with a published advisory was raised.

Four scanners are now gating checks, pinned by digest with least-privilege permissions: Semgrep, Bandit, OSV-Scanner and zizmor. Fuzzing runs on every pull request through ClusterFuzzLite, with Atheris targets for envelope parsing, schema validation, `safe_args_summary` and the conformance checks.

## What has not changed

No production implementation is known to the maintainer, and no screen reader ships AAEP support. Six subscriber prototypes exist and none has been used by somebody who depends on a screen reader. If you are in a position to run [`guides/MANUAL_AT_TESTING.md`](https://github.com/Ramseyxlil/aaep/blob/v1.1.0/guides/MANUAL_AT_TESTING.md) against any of them, that is worth more to this project than any feature in this release.

Full detail is in [CHANGELOG.md](https://github.com/Ramseyxlil/aaep/blob/v1.1.0/CHANGELOG.md).
