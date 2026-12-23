# AAEP in a clinical setting

What the medical extension does, what it deliberately does not do, and the
things worth knowing before an agent announces anything about a patient out
loud.

[`aaep-ext-medical-hipaa`](../examples/extensions/medical-hipaa/) is a worked
extension for agents operating on clinical data. It covers three things that a
general-purpose protocol should not and cannot: redaction of protected health
information, negotiation of what a subscriber is allowed to receive, and the
audit trail that HIPAA's §164.312(b) requires of a system handling PHI.

Extension id: `aaep-ext-medical-hipaa`.

**This is not legal advice and it is not a compliance product.** Nothing here
makes a deployment HIPAA compliant. It gives you the places where those
decisions go, implemented so you can see what each one costs.

---

## 1. Redaction, and what pattern matching cannot do

```python
from aaep_ext_medical_hipaa import redact_phi, RedactionLevel

redact_phi("Call Mr. Okafor on (555) 555-0142 about MRN 884213")
# "Call Mr. [NAME] on [PHONE] about [MRN]"
```

The honorific survives on purpose. "Dr. [NAME] prescribed this" tells a
listener who is involved; "[NAME] prescribed this" does not.

The pattern set covers all 18 Safe Harbor identifier categories from
45 CFR §164.514(b)(2). Covering a category is not the same as handling it, and
the extension says which is which rather than leaving you to find out:

```python
from aaep_ext_medical_hipaa import safe_harbor_coverage

for category in safe_harbor_coverage():
    print(category["letter"], category["description"], category["note"])
```

Each entry carries the patterns that address it and a note saying how far they
go. Six of the eighteen cannot be addressed by pattern matching at all, and
category (A), names, is the one that matters most:

> Partial. A name following an honorific or the word 'patient' is matched. A
> bare name is a capitalised word, indistinguishable from a place, a drug or a
> hospital, and no pattern can tell them apart.

If you are relying on this for anything real, read that table first. A
de-identification pipeline with a trained model, such as Microsoft Presidio,
is what the categories marked partial need. This extension does not call one:
its redaction is a Safe Harbor pattern pass, and claiming more than that would
be worse than claiming nothing.

### Where to redact

At the producer, before the event is emitted, never at the subscriber.

A subscriber is a screen reader add-on running on somebody's laptop. By the
time the event reaches it, the PHI has crossed a process boundary, has possibly
been written to a capture file, and is one `logger.debug` away from a log
nobody is protecting. Redaction at the subscriber protects the speech and
nothing else.

---

## 2. Capability negotiation, and the asymmetric rule

A medical subscriber tells the producer what it can handle, and the producer
answers with what it will send. Chapter 5 §5.3.4 governs this, and it has one
rule that the medical case makes concrete:

> The honoured set must not be more permissive than the requested set.

```python
from aaep_ext_medical_hipaa import (
    MedicalCapabilities, negotiate, subscription_request_extension,
)

requested = MedicalCapabilities(
    redaction_level="strict",
    purpose_of_use="treatment",
    audit_metadata=True,
    medical_risk_classification=True,
)
result = negotiate(requested, supported=producer_capabilities)

result.acceptable      # whether the session can proceed at all
result.refusals        # what the producer would not agree to, and why
result.substitutions   # where it offered something stricter
```

Most capability negotiation is symmetric: both sides want the overlap. Redaction
is not. If a subscriber asks for `strict` and the producer only does
`standard`, the producer must not quietly send `standard`, because the
subscriber asked for *more* redaction and would be getting *less*. The
negotiation refuses rather than downgrading.

The reverse is fine and is recorded as a substitution: a subscriber that asked
for `standard` and gets `strict` receives less information than it asked for,
which is safe. The result says that happened, so the subscriber can decide
whether less is still useful.

`MedicalCapabilities()` with no arguments gives the safe end of each choice:
strict redaction, audit metadata on, risk classification on, purpose of use
`treatment`. A default that has to be tightened is a default that ships
untightened.

---

## 3. Audit, which is a sink rather than a field

HIPAA §164.312(b) requires a mechanism to record and examine activity in
systems containing PHI. A field on an event saying `audit_required: true` is
not that mechanism: a field nobody writes down is not a record.

So the extension takes a sink:

```python
from aaep_ext_medical_hipaa import MemoryAuditSink, record_event

sink = MemoryAuditSink()
record_event(sink, event, outcome="emitted")

sink.entries   # what was recorded
sink.dropped   # how many records the sink could not take
```

Three implementations ship: `NullAuditSink`, which discards and reports
`enabled = False` so a producer can warn rather than believe it has a trail;
`MemoryAuditSink` for tests; and the `AuditSink` protocol for wiring in
whatever the deployment already uses, which is where a real one belongs. A SIEM,
a database table, an append-only file on a volume somebody else backs up: all
better than a destination this extension invented and nobody knows to protect.

Two properties matter more than the interface.

**An audit record carries no PHI.** `audit_entry_for_event` excludes every
summary field, `args_summary`, the action and the consequence. What it keeps is
the session, the event type, the timestamp, a hashed patient identifier and the
outcome. An audit trail that reproduces the content it is auditing is a second
copy of the PHI in a system built for retention.

**`record` must not raise.** A producer that fails an agent run because the
audit sink was briefly unavailable has turned an observability problem into a
clinical one, and the person waiting on the agent pays for it. `record_event`
never raises; it returns whether the record landed, and a sink reports its own
failures through its own counter.

---

## 4. Risk classification

A medical risk table sits on top of the core classification, because the
consequences differ:

```python
from aaep_ext_medical_hipaa import classify_medical_risk

assessment = classify_medical_risk("order_medication")
assessment.risk_level        # "high"
assessment.irreversible      # whether it cannot be undone
assessment.matched_category   # which table entry matched
assessment.rationale          # why, in words a person can check
```

The core rule still applies and is the one that matters: an unclassified tool
call fails closed. A tool nobody has classified is not low risk and reversible;
it is unknown, and reporting unknown as safe is how a subscriber ends up
announcing "this can be undone" about something that cannot.

---

## 5. Claiming the medical profile dimension

The conformance suite has an optional **medical-profile** dimension, separate
from Levels 1 to 3. A level says the implementation is conforming; a dimension
says it does something extra, and the two are reported separately so neither
can be mistaken for the other.

A producer run computes it from the events it saw. `DIM-MED-001` to
`DIM-MED-005` check that no event carries unredacted PHI, that the extension is
declared, that risk assessments are present on tool calls, that audit metadata
is attached, and that the redaction level in use is stated.

The PHI detector prefers the extension's own pattern list when the extension is
installed, and says which detector ran. A dimension that silently used a weaker
detector would be a dimension that reports a pass nobody earned.

---

## 6. What this extension does not do

It does not make anything compliant. Compliance is a property of a deployment,
its contracts, its access controls and its retention policy, and no library
supplies those.

It does not de-identify to the standard a de-identification pipeline reaches,
and `safe_harbor_coverage()` is the honest statement of how far it gets.

It does not encrypt anything or authenticate anybody. Transport security is the
integrator's job and the specification says so: see
[Chapter 10](../spec/10-security.md) and
[the threat model](../governance/THREAT_MODEL.md).

It has not been reviewed by a privacy officer, a compliance team, or a lawyer.
If you are deploying an agent that announces clinical information to a patient
or a clinician, those reviews are the work; this extension is a starting point
for the engineering part of it.

---

## Where this fits

- [Chapter 5 §5.3.4](../spec/05-subscription-handshake.md): capability negotiation
- [Chapter 7](../spec/07-extensions.md): how extensions are namespaced
- [Chapter 10](../spec/10-security.md): the security requirements this sits inside
- [Threat model](../governance/THREAT_MODEL.md): what is and is not mitigated
- [The extension itself](../examples/extensions/medical-hipaa/)
