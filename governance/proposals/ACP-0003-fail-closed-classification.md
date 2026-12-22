# ACP-0003: Producers MUST NOT treat a missing risk classification as safe

| Field | Value |
|---|---|
| **ACP Number** | 0003 |
| **Title** | Producers MUST NOT treat a missing risk classification as safe |
| **Author(s)** | Abdulrafiu Izuafa <Abdulrafiu@izusoft.tech> |
| **Status** | Accepted |
| **Type** | Standards Track |
| **Category** | Core |
| **Created** | 2026-12-21 |
| **Updated** | 2026-12-22 |
| **Requires** | none |
| **Replaces** | none |
| **Discussion-URL** | https://github.com/Ramseyxlil/aaep/pull/74 |
| **Implementation** | Already implemented in the reference producers, bridges and extensions; see "Reference implementation" below |

---

## Abstract

The specification defines what `default_decision` must be once a tool call's
`risk_level` and `irreversible` are known, but says nothing about what a
producer should do when it does not know them. Producers have therefore filled
in `risk_level: "low"` and `irreversible: false`, which means the confirmation
safeguard never fires for the one category of call nobody has assessed. This
proposal adds a normative requirement that an unclassified tool call must be
refused or routed through the confirmation protocol as high risk and
irreversible, and adds a matching entry to the threat model.

---

## Motivation

Chapter 6 §6.4.1 is a table keyed on `irreversible` and `risk_level`. It is
precise about the consequence of each combination and silent on their absence.
Chapter 10 enumerates eight threats, none of which is "the producer did not
know".

The gap has a concrete consequence. Every reference producer in this
repository used to resolve an unknown tool to `("low", False)`. A producer
built by reading the specification would do the same, because nothing in the
specification suggests otherwise, and the permissive default is the one that
makes examples run without configuration.

The result is that a tool the integrator never classified, which is the tool
whose consequences nobody examined, is announced to the user as low risk and
reversible, and `agent.awaiting.confirmation` is never emitted for it. An
assistive technology user is told that a call is routine on the authority of
nobody having looked.

This is the inverse of the protocol's own safety property. §6.4.1 already
treats irreversible high-risk actions as requiring `default_decision:
"reject"`, on the reasoning that silence must not be read as consent. The same
reasoning applies one step earlier: absence of an assessment must not be read
as a safe assessment.

The cost of not making the change is that conformant producers can continue to
report unexamined calls as safe, and the conformance suite has no basis to
fail them.

---

## Specification

### Addition to Chapter 6, as a new §6.4.2

Insert after §6.4.1 (Default decision rules), renumbering the subsequent
subsections:

> ### 6.4.2 Unclassified actions
>
> A producer MUST NOT treat the absence of a risk classification as equivalent
> to `risk_level: "low"` or `irreversible: false`.
>
> Where a producer cannot determine a tool's risk level or reversibility, it
> MUST either refuse the invocation or emit `agent.awaiting.confirmation` with
> `risk_level: "high"`, `irreversible: true`, and `default_decision:
> "reject"`.
>
> A producer MAY offer a configuration option that disables this behaviour.
> Where it does, the option MUST be documented as disabling a safety control
> and SHOULD log a warning on each affected invocation.
>
> A producer that emits `agent.tool.invoked` with `risk_level: "low"` and
> `irreversible: false` is asserting that the tool was assessed and found to be
> low risk and reversible. Emitting those values as a fallback for an
> unassessed tool is non-conforming.

### Addition to Chapter 10, as Threat T9

Append to §10.2.2 (Specific threats and mitigations):

> #### Threat T9: unclassified action presented as safe
>
> **Attack:** An agent invokes a tool the producer has no risk metadata for.
> Because the producer fills in permissive defaults, `agent.tool.invoked`
> reports `risk_level: "low"` and `irreversible: false`, no confirmation event
> is emitted, and the subscriber announces a consequential action as routine.
> The user is given no opportunity to intervene, and the announcement actively
> misleads them about the stakes.
>
> This requires no attacker. It occurs whenever an agent is given a tool the
> integrator did not classify, which is the common case for dynamically
> discovered tools such as those advertised by an MCP server.
>
> **Mitigation:** Producers fail closed per Chapter 6 §6.4.2. Subscribers
> SHOULD treat an absent `risk_level` or `irreversible` field as high risk
> rather than low, and SHOULD NOT present an action as low risk on the basis of
> a missing field.

---

## Backward compatibility

**This is a backward-compatible change to the specification and a behavioural
change for producers.**

No schema changes. No new or changed fields. No change to what a subscriber
must accept on the wire.

The compatibility question is about producers, in two parts:

1. **A producer that already classifies every tool is unaffected.** Its
   behaviour does not change, because the new requirement only governs the case
   where a classification is absent.

2. **A producer relying on the permissive default changes behaviour**:
   previously-silent calls now emit `agent.awaiting.confirmation` and block, or
   are refused. That is the point of the change, but it will surface as new
   confirmation prompts in integrations that appeared to work.

Conformance levels are unaffected. A producer that was Level 1 or Level 2
conformant remains so, provided it does not report unassessed tools as safe.

### Migration path

For an integrator seeing new confirmation prompts:

1. Classify the tools. Each reference producer accepts an explicit set or
   registry; `low_risk_tools` and the equivalents declare a tool safe.
2. For a deliberate exception, set the opt-out (`allow_unclassified`,
   `allowUnclassified`, or `"allow_unclassified": true`), which restores the
   previous behaviour and logs a warning per call.

Option 1 is the migration. Option 2 is for integrators who accept the
consequence.

---

## Accessibility implications

**Who this helps.** Any assistive technology user whose agent calls tools the
integrator did not classify. Today they are told such calls are low risk and
reversible, and no confirmation is offered. After this change they are offered
a confirmation, with the action and its consequence described.

The protocol's central promise to an assistive technology user is that a
consequential action will be surfaced before it happens. That promise currently
holds only for actions somebody remembered to annotate.

**Who might be disadvantaged.** Users who will see more confirmation prompts
in integrations whose tools are unclassified. For a user with a cognitive
disability, or anyone for whom each prompt is a real cost, more prompts is a
genuine burden, and a prompt for a harmless lookup is a false alarm that
teaches people to dismiss prompts without reading them.

That cost is real and is the reason the change pairs with an explicit way to
declare a tool safe. The burden falls on the integrator to classify their
tools, which is where it belongs, rather than on the user to absorb the
consequences of an unclassified call. An integrator who classifies their tools
sees no additional prompts at all.

**Nobody is helped by the current default.** A user is not spared a prompt by
it; they are spared a prompt *and* told the action is safe.

---

## Alternatives considered

**1. Do nothing, and document the behaviour in the Implementer's Guide.**
Rejected. The guide is not normative, and the conformance suite cannot fail a
producer for violating a guide. A producer built from the specification would
still default to permissive.

**2. Require the fields rather than specifying a default.** Making
`risk_level` and `irreversible` required on `agent.tool.invoked` would force
producers to supply something, but not to supply something true: the path of
least resistance is still to hard-code `"low"`. It is also a breaking schema
change. Rejected on both counts.

**3. Add a third value, such as `risk_level: "unknown"`.** Honest, and it
would let subscribers distinguish "assessed as low" from "not assessed". But it
is a breaking change for every existing subscriber, which would receive a value
outside the enum it validates against. Worth revisiting for AAEP 2.0; too
costly now for a problem that fails closed without it.

**4. Leave the choice to producers, as a SHOULD rather than a MUST.** This is
the status quo in effect. A SHOULD that every producer ignores in the same
direction, because the permissive direction is easier, is not a safeguard.

**5. Solve it in an extension.** Risk classification is core: `risk_level` and
`irreversible` are fields on a core event type, and §6.4.1 is normative core
text. An extension cannot change what the core requires.

---

## Rationale

The MUST, rather than a SHOULD, is deliberate. The failure mode is silent, it
favours the convenient default, and its consequence falls on the user rather
than on the implementer who chose the default. Those are the conditions under
which a SHOULD is reliably ignored.

Refusal and confirmation are both permitted because the right answer depends on
the integration. A middleware that can veto a call can refuse it, which is the
stronger guarantee. An observational callback API, such as LangChain's, cannot
stop a call in progress; the most it can do is emit the confirmation event so
the subscriber knows, and leave enforcement to the integrator's tool wrapper.
Requiring refusal alone would make the requirement unimplementable in that
class of integration, and a requirement nobody can satisfy is worse than none.

The opt-out exists because a blanket rule with no escape gets worked around
with a fork, and a fork is invisible. An opt-out that logs is visible in the
logs of whoever enabled it.

---

## Reference implementation

Implemented across this repository ahead of the proposal, which is why the
proposal can state what the change costs rather than estimating it:

- `examples/producers/python-minimal`: `classify_risk` returns high and
  irreversible for an unmatched tool; `ToolDescriptor.risk_level` and
  `.irreversible` default to `None`, meaning unclassified.
- `examples/producers/typescript-minimal`: the same in `classifyRisk`, plus
  `toolInvoked` and `awaitConfirmation` fail closed when `riskLevel` is
  omitted.
- `examples/producers/python-anthropic-sdk` and
  `examples/producers/python-microsoft-agent-framework`: gained
  `low_risk_tools`, since neither previously had any way to declare a tool
  safe. The Microsoft Agent Framework middleware refuses the call by raising.
- `examples/producers/python-langchain`: now emits
  `agent.awaiting.confirmation` for irreversible and high-risk tools, which it
  previously never did at any risk level, and exposes
  `reply_token_for_run(run_id)` so the integrator's tool wrapper can enforce
  the decision.
- `examples/bridges/mcp-aaep-bridge`: unconfigured MCP tools, and override
  entries missing a field, resolve to high and irreversible.
- `examples/extensions/medical-hipaa`: unmatched clinical tools default to
  irreversible as well as high risk.
- `examples/bridges/opentelemetry-aaep-bridge`: records a missing
  `risk_level` as `unclassified` rather than `low`.

Conformance coverage: check `L2-CONF-007`
(`check_unclassified_tool_calls_are_gated`) fails a producer that reports a
tool as low risk and reversible while also raising a confirmation for the same
`tool_call_id`, since the contradiction shows the value was a default rather
than an assessment. Scenario `L2-CONF-UNCLASSIFIED` asks a producer to call an
unregistered tool and checks the result.

---

## Security considerations

This proposal is a security change. The threat it addresses is T9 above.

It does not introduce a new attack surface. The new behaviour is more
restrictive than the old, and the failure direction is toward asking the user
rather than toward acting without them.

One consideration worth naming: the opt-out is a documented way to disable a
safety control, and an attacker who can modify an integrator's configuration
can enable it. That is true of any configuration, and such an attacker has
better options available. The warning on each affected call is what makes the
state detectable.

A second: more confirmation prompts means more opportunities for confirmation
phishing (Threat T3). The existing mitigations apply unchanged, and a prompt
that correctly describes an unclassified action is still better than silence.

---

## Privacy considerations

None. No new data is collected, emitted, or retained. The change affects only
the values of two existing fields and whether an existing event type is
emitted.

---

## Open questions

1. **Should subscribers be required, rather than advised, to treat a missing
   field as high risk?** The text above uses SHOULD. A MUST would be stronger,
   but subscribers receive events from producers they do not control, and some
   will be non-conformant in both directions.

2. **Should `risk_level: "unknown"` be added in AAEP 2.0?** Alternative 3
   argues it is the honest representation and too breaking for v1. Worth
   recording as a 2.0 candidate.

3. **Does the name-matching heuristic belong in the specification at all?**
   The reference producers match tool names against a pattern list, which is a
   heuristic the specification does not describe and should probably not
   endorse. This proposal does not address it.

---

## References

- [Chapter 4 §4.3](../../spec/04-core-event-types.md): `agent.tool.invoked` and its fields
- [Chapter 6 §6.4.1](../../spec/06-confirmation-protocol.md): default decision rules, the table this extends
- [Chapter 10 §10.2.2](../../spec/10-security.md): threats T1 to T8
- [Chapter 9](../../spec/09-conformance.md): conformance levels
- [`CHANGELOG.md`](../../CHANGELOG.md): the Unreleased > Security entry describing the implemented change

---

## Acknowledgments

The gap was identified during a review of the reference producers' handling of
tool calls without risk metadata.

---

## Decision

**Accepted on 22 December 2026 by Abdulrafiu Izuafa**, per
[`governance/proposals/README.md`](README.md), "Who decides".

The reasoning, recorded as that section requires:

The gap this proposal closes is not hypothetical and not rare. Every reference
producer in this repository filled it the same permissive way, independently,
which is evidence that the specification invited it: §6.4.1 is a table keyed on
`irreversible` and `risk_level` and says nothing about their absence, so an
implementer reaching that path has no rule to follow and picks the value that
does not interrupt the user. The result was that the confirmation safeguard
never fired for the one category of call nobody had assessed.

Two things decided it. The first is that the failure mode needs no attacker: it
happens whenever an agent is handed a tool the integrator did not classify,
which is the normal case for tools discovered at runtime from an MCP server.
Every other threat in Chapter 10 requires somebody to be trying. The second is
the direction of the error. A producer that fails closed on an unclassified
tool asks the user a question it did not strictly need to ask, which is an
interruption. A producer that fails open performs an unassessed irreversible
action without asking, which is the thing this protocol exists to prevent. An
accessibility protocol that errs towards fewer interruptions at the cost of
unannounced consequential actions has the trade backwards.

The objection worth stating is in "Alternatives considered": this makes some
existing producers non-conforming at a minor version. That is accepted. The
alternative is leaving the specification silent on the case where silence has a
safety consequence, and the escape hatch for integrators who need the old
behaviour is in the normative text, with its own documentation and logging
requirements so that disabling a safety control leaves a trace.

The proposal reaches **Final** when 1.1.0 ships.

---

## Changelog

| Date | Change |
|---|---|
| 2026-12-21 | Initial draft. |
| 2026-12-22 | Accepted. Normative text added to Chapter 6 as §6.4.2 and to Chapter 10 as Threat T9. Conformance check `L1-SAFETY-008` added. |
