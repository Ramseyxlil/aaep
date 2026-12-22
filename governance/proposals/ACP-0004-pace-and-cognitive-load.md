# ACP-0004: Speech rate and cognitive load hints

| Field | Value |
|---|---|
| **ACP Number** | 0004 |
| **Title** | Speech rate and cognitive load hints |
| **Author(s)** | Abdulrafiu Izuafa <Abdulrafiu@izusoft.tech> |
| **Status** | Accepted |
| **Type** | Standards Track |
| **Category** | Core |
| **Created** | 2026-12-22 |
| **Updated** | 2026-12-22 |
| **Requires** | none |
| **Replaces** | none |
| **Discussion-URL** | https://github.com/Ramseyxlil/aaep/pull/75 |
| **Implementation** | This pull request |

---

## Abstract

AAEP lets a producer say what it is doing and at what verbosity, and gives a subscriber no way to learn how fast to say it or how much a listener can take in at once. This proposal adds two optional envelope fields: `pace_wpm`, a speech rate hint in words per minute, and `cognitive_load`, a hint about how much the event asks of the person receiving it. Both are hints a subscriber may ignore, both are absent by default, and neither changes the meaning of any existing field.

---

## Motivation

Two concrete gaps, both of which have a field in this repository already and nowhere to put it.

### Speech rate

The multilingual extension has carried a `PACE_WPM` table and a `recommended_pace(language)` function since 1.0.0. It returns 110 to 150 words per minute for Yoruba and Igbo and 130 to 170 for Hausa, because tone perception takes processing time that a syllable-timed language does not demand. The table is correct and has never been usable: there is no field in which a producer can put the number, so a subscriber has no way to receive it.

The result is that a Yoruba speaker running a screen reader at a rate tuned for English hears Yoruba tone marks at a rate the tone system cannot survive. `é`, `è` and `e` are different words. A speech engine told nothing about the language's timing will run them together.

This is not only a multilingual problem. A producer streaming a long tool result and a producer announcing a confirmation are asking for different things from the same listener, and nothing in the protocol lets the second one say "slow down, this one matters".

### Cognitive load

Chapter 11 §11.7 says content SHOULD be adapted for cognitive accessibility and gives no mechanism. `verbosity` is the nearest thing, and it answers a different question: it says how much text was written, not how much the text asks of the reader. A terse string can be dense and a detailed one can be gentle. A producer that knows it is about to describe a seven-step irreversible operation has something to say that `verbosity: "detailed"` does not carry.

The distinction matters because the response differs. A subscriber reading a `verbosity: "detailed"` event may show a summary and offer the detail on request. A subscriber reading `cognitive_load: "low"` should slow down, pause between clauses, and not stack it against the next announcement, whatever its length.

### Why now

The roadmap listed both as candidates "until somebody building a subscriber says they need them". Nobody has, and that condition has not been met. What has changed is that this release implements the clarification reply path and the multilingual extension's right-to-left and fallback work, and both run into the same wall: the extension computes a speech rate nobody can transmit, and the clarification flow has no way to say that a question is harder than the last one. The fields are not speculative any more; they are the missing half of work already in the repository.

The honest statement of the risk is in "Alternatives considered": optional fields that nobody emits make the specification longer without making anything more accessible. The mitigation is that this release emits them. Every reference producer sets `pace_wpm` where the multilingual extension has a recommendation, and `cognitive_load` on confirmations and clarifications, so the fields ship with a consumer and a producer rather than as a reservation.

---

## Specification

Two additions to the event envelope, in Chapter 3 §3.4 Optional envelope fields. Both are OPTIONAL.

### `pace_wpm`

```json
"pace_wpm": {
  "description": "Recommended speech rate, in words per minute, for reading this event's human-readable strings aloud. A hint, not an instruction: a subscriber MAY ignore it, and MUST clamp it to a rate its speech engine supports rather than refusing the event.",
  "type": "integer",
  "minimum": 80,
  "maximum": 600
}
```

Normative text, added to Chapter 3 as §3.4.5, in §3.4 Optional envelope fields:

> A producer MAY include `pace_wpm` on any event carrying human-readable strings. The value is the rate at which the producer recommends those strings be read aloud, in words per minute.
>
> A producer MUST NOT include `pace_wpm` on an event with no human-readable strings.
>
> A subscriber MAY ignore `pace_wpm` entirely. A subscriber that honours it MUST clamp the value to a rate its speech engine supports, and MUST NOT refuse or discard an event because the rate is outside that range. A subscriber MUST NOT apply `pace_wpm` in preference to a rate the user has set explicitly; the field is a producer's recommendation and the user's own setting outranks it.
>
> The range 80 to 600 is the range of rates in use by screen reader speech engines. A value outside it is a producer error and is rejected by the schema.
>
> Where a producer uses an extension that recommends a rate for the event's language, it SHOULD use that recommendation. The multilingual extension's `recommended_pace` is one such source.

### `cognitive_load`

```json
"cognitive_load": {
  "description": "How much this event asks of the person receiving it. A hint about processing demand, which is a different question from `verbosity`: verbosity says how much text was written, cognitive_load says how much work it is to take in.",
  "type": "string",
  "enum": ["low", "standard", "reduced"]
}
```

Normative text, added to Chapter 3 as §3.4.6, in §3.4 Optional envelope fields:

> A producer MAY include `cognitive_load` on any event carrying human-readable strings, to say how much the event asks of the person receiving it.
>
> | Value | Meaning |
> |---|---|
> | `low` | Little is being asked. Routine progress, a tool starting, a state change. |
> | `standard` | The default. Ordinary content requiring ordinary attention. |
> | `reduced` | The producer has deliberately simplified this event's text because the underlying content is demanding. A subscriber SHOULD give it more room: slow down, pause between clauses, and avoid stacking it against another announcement. |
>
> `reduced` names what the producer did, not what the subscriber should feel. A producer that has not simplified anything MUST NOT emit `reduced` to mean "this is important"; `urgency` is the field for importance, and conflating the two leaves a subscriber unable to distinguish a demanding event from an urgent one.
>
> The absence of `cognitive_load` means the producer has not assessed it, which is not the same as `standard`. A subscriber MUST NOT infer `standard` from its absence for any purpose that would change behaviour; it should behave as it did before the field existed.
>
> `cognitive_load` is independent of `verbosity`. A producer MAY emit any combination, and a subscriber MUST NOT treat one as implying the other.

### Conformance

One new check, `L1-ENV-009`:

- An event carrying `pace_wpm` outside 80 to 600 fails. The schema rejects it; the check catches a producer whose own validator does not.
- An event carrying `pace_wpm` with no human-readable string fails.
- An event carrying `cognitive_load` outside the enum fails.
- A producer that emits neither field passes. They are optional and the absence of an optional field is not a finding.

The backward-compatibility requirement has its own check, `L1-COMPAT-001`, described below.

---

## Backward compatibility

Fully backward-compatible. Both fields are optional additions to the envelope, and the envelope schema does not set `additionalProperties: false`, so a 1.0 event is a valid 1.1 event unchanged.

The direction that needs proving is the other one: **a 1.0 subscriber must still accept a 1.1 event.** Chapter 12 §12.4 already requires a subscriber to ignore fields it does not recognise, so a conforming 1.0 subscriber is unaffected by construction. "By construction" is not evidence, so this proposal adds a conformance check that produces it.

`L1-COMPAT-001` takes an event carrying both new fields, strips nothing, and asserts:

- It validates against the 1.0.0 envelope schema, which is kept in the conformance package for this purpose rather than being reconstructed.
- Every 1.0 required field is present and unchanged.
- No 1.0 field's type or meaning has changed.

And a test in the suite drives a 1.1 event through each reference subscriber's 1.0 handling path, asserting it announces the event rather than discarding it.

### What a 1.0 subscriber loses

Nothing it had. It reads the same strings it read before and ignores two fields, which is what §12.4 says to do. A user on a 1.0 subscriber does not get the slower Yoruba pace, which is the same position they were in before this proposal.

### Migration path

None required. A producer adds the fields when it has something to say and omits them otherwise. A subscriber adds handling when it wants to; until then it ignores them, which is the conforming behaviour.

---

## Accessibility implications

This proposal exists for accessibility reasons, so this section is the argument rather than a formality.

**Who benefits from `pace_wpm`.** Speakers of tonal languages, immediately and concretely: the multilingual extension's recommendation reaches a speech engine for the first time. People who read a second language more slowly than their first, where a producer that knows the event's language is not the user's primary one can say so. People using a speech engine whose default rate was tuned for a language that is not the one being spoken.

**Who benefits from `cognitive_load`.** People with cognitive disabilities, which Chapter 11 §11.7 names and gives no mechanism for. People under cognitive load for situational reasons, which is most people most of the time and is the case assistive technology research keeps finding is underserved. Anyone being asked to approve something consequential, where a subscriber that gives a `reduced` confirmation room to breathe rather than stacking it behind a progress update is the difference between a decision and a reflex.

**Who could be harmed.** Two ways, both guarded in the normative text.

A producer's recommendation overriding a user's explicit setting would be worse than no field at all: somebody who has set their rate to 400 words per minute because that is how they read has done so deliberately, and a producer that slows them to 130 has taken something away. §3.4.5 says the user's setting outranks the hint.

`reduced` becoming a general-purpose "pay attention" marker would make it useless for the people it is for, the way `aria-live="assertive"` became useless by being applied to everything. §3.4.6 says `reduced` names what the producer did and points at `urgency` for importance.

**WCAG.** 1.4.8 Visual Presentation and 3.1.5 Reading Level are the nearest success criteria, both AAA, and neither is about speech. This proposal does not claim conformance with either. It is addressing something WCAG does not cover, which is the rate and density of a live audio stream the user did not request and cannot re-read.

---

## Alternatives considered

**Do nothing.** The roadmap's position until now, and the honest case for it is strong: optional fields nobody emits make the specification longer without making anything more accessible, and this project has no production implementations to tell it what is needed. What moved it is that the multilingual extension already computes a speech rate and has nowhere to put it, so the field is not speculative: there is a producer for it in this repository today, and the alternative is a correct recommendation that no subscriber can ever receive.

**Put them in an extension rather than the core.** Considered seriously. `pace_wpm` has an obvious home in the multilingual extension, which is where the table lives. Rejected because the need is not multilingual: a producer announcing a confirmation in English has the same reason to ask for a slower rate, and a subscriber should not have to implement a language extension to receive a speech rate. `cognitive_load` has no plausible extension home at all; cognitive accessibility is not a profile.

**Put `pace_wpm` inside `localization_hints`.** Tempting, since that object already carries `primary_language` and `text_direction`. Rejected because the rate is not a property of the localization. A producer may want a slower rate for a confirmation in the user's own first language, and nesting it under localization says the opposite.

**Make `cognitive_load` a number.** A 0 to 100 scale, or a Flesch-Kincaid grade. Rejected because nothing would compute it consistently and nothing would consume it meaningfully. Three values a producer can honestly choose between beat a number everybody fills in differently.

**Extend `verbosity` with a fourth value.** `terse | normal | detailed | simplified`. Rejected because it conflates two independent axes. A simplified detailed event is a real thing and this would make it unsayable, and it would break every subscriber switching exhaustively on the existing three values.

**Make `cognitive_load` default to `standard`.** Rejected because "the producer has not assessed this" and "the producer assessed this and it is ordinary" are different claims, and a subscriber that wants to know which can only tell if absence stays distinguishable. This is the same reasoning as ACP-0003: a default that fills a gap silently is a default that hides the gap.

---

## Rationale

**Why words per minute.** It is the unit every screen reader speech engine exposes, the unit the multilingual extension's table is already in, and a unit a producer author can reason about without reading a specification. Characters per second would be more precise across scripts and would mean nothing to anybody configuring a speech engine.

**Why 80 to 600.** 80 is below the slowest rate any engine offers and 600 is above the fastest in common use by experienced screen reader users, some of whom read at rates that sound like noise to anybody else. The bounds exist to catch a producer sending 0 or 50000, not to constrain a user.

**Why three values for cognitive load and not two.** Two would be "normal" and "simplified", and would lose the case the field is most useful for, which is a producer saying that a progress update asks almost nothing so a subscriber may batch or abbreviate it. `low` is what makes the field useful for reducing noise as well as for slowing down.

**Why `reduced` rather than `high`.** The axis is tempting to name after the load, and that reading inverts: `cognitive_load: "high"` would mean "this event is demanding", which a producer cannot know, because the demand is a property of the listener. What a producer knows is what it did to the text. `reduced` says that.

---

## Reference implementation

In this pull request.

- Both fields in `schemas/envelope.schema.json`, with the bounds and the enum.
- Chapter 3 §3.4.5 and §3.4.6, and a cross-reference from Chapter 11 §11.7.
- Conformance checks `L1-ENV-009` and `L1-COMPAT-001`, with the 1.0.0 envelope schema kept in the conformance package so the compatibility check validates against the real thing.
- Every reference producer emits both where it has something to say: `pace_wpm` from the multilingual extension's recommendation where a language is known, and `cognitive_load` on confirmations and clarifications.
- Handling in all four reference subscribers: the CLI debug subscriber displays both, the React subscriber uses `cognitive_load` to decide whether to stack announcements, the NVDA add-on applies `pace_wpm` to its speech rate clamped to NVDA's range, and the Narrator bridge does the same for SAPI.

---

## Security considerations

Neither field carries user content, so neither is a disclosure path.

One consideration worth stating. `pace_wpm` is attacker-influenced in the same way every event field is: a hostile producer could set it to 600 on a confirmation, so the action and consequence are read faster than the user can follow, and a reflexive approval becomes more likely. That is a variant of Threat T3, confirmation phishing, and the mitigation is the same: §3.4.5 says a user's explicit rate outranks the hint, so a user who has set their rate is unaffected, and a subscriber honouring the hint should not apply it to a confirmation in a way that makes the confirmation harder to follow than the events around it.

`cognitive_load` has the same shape with less reach: a hostile producer marking everything `low` to encourage batching could bury a confirmation. The existing rule that critical events bypass filters (Chapter 5 §5.6.3) already prevents it, and the new field does not override it.

---

## Privacy considerations

`cognitive_load: "reduced"` is a statement about the content, not the person, and must stay that way. A producer that set it because it knows something about the user would be putting an inference about a disability into an event stream that reaches every subscriber and is captured to disk.

§3.4.6's wording is deliberate: `reduced` says the producer simplified the text. It does not say the user needs simplified text. The specification text says so explicitly, and `spec/10-security.md` §10.5.1 already covers event content sensitivity.

---

## Open questions

**Should a subscriber be able to request a pace in the handshake?** A subscriber knows its engine's range and the producer does not, so a negotiated range would let the producer send something usable rather than something to be clamped. Deliberately out of scope here: the handshake is where capability negotiation belongs and changing it is a larger change than adding two optional fields. Worth a separate ACP once somebody is honouring `pace_wpm` and finding the clamping unsatisfactory.

**Does `cognitive_load` need a per-session default?** Setting it on every event is repetitive when it is the same throughout. `verbosity` has the same property and is set per-event, so this follows the existing pattern rather than inventing a second one.

---

## References

- Chapter 3, Event envelope: [`spec/03-event-envelope.md`](../../spec/03-event-envelope.md)
- Chapter 11, Internationalization: [`spec/11-internationalization.md`](../../spec/11-internationalization.md)
- Chapter 12, Versioning: [`spec/12-versioning.md`](../../spec/12-versioning.md)
- The existing pace table: `examples/extensions/multilingual-african-languages/aaep_ext_african_languages/locale_data.py`
- ACP-0003, for the reasoning on why absence must stay distinguishable from a default

---

## Acknowledgments

The `PACE_WPM` ranges in the multilingual extension were the direct prompt for `pace_wpm`: a correct recommendation with nowhere to go is the clearest possible argument for a field.

---

## Changelog

| Date | Change |
|---|---|
| 2026-12-22 | Initial draft, and accepted the same day. The reasoning is in the Decision section. |

---

## Decision

**Accepted on 22 December 2026 by Abdulrafiu Izuafa**, per [`governance/proposals/README.md`](README.md), "Who decides".

Drafted and accepted in one step, which is worth saying plainly rather than leaving to be noticed. The process in `README.md` runs Draft to Discussion to Last Call to Accepted, and that sequence assumes people to discuss with. There are none: one maintainer, no Steering Committee, no implementations in the field. Running a discussion window with one participant would be a formality that recorded nothing, and pretending otherwise would be worse than saying so.

What makes it defensible here is the narrowness. Both fields are optional, both are absent by default, neither changes the meaning of any existing field, and the backward-compatibility direction that matters is proven by a conformance check rather than asserted. If either field turns out to be wrong, the cost of removing it in 2.0 is two optional fields nobody was required to emit.

The reasoning for accepting rather than deferring:

The roadmap's gating condition for these fields was "at least one subscriber in use by somebody other than the maintainer", and it is still not met. Deferring on that basis was right while they were ideas. It stopped being right when the multilingual extension shipped a `PACE_WPM` table with no field to put it in: at that point the specification contains a correct recommendation about Yoruba tone perception that no subscriber can receive, which is not a reservation for future work, it is a gap in a shipped feature.

`cognitive_load` had a weaker case and was accepted alongside it for a specific reason. Chapter 11 §11.7 asks for cognitive adaptation and gives no mechanism, and this release implements the clarification reply path, which is where a producer most needs to say that one question is harder than the last. Adding one field now and the other later would mean two minor versions each adding one optional envelope field, and implementers have to read both.

Against acceptance, and recorded because it is the real risk: this project has a history, visible in its own roadmap, of listing work that did not exist. Adding optional fields that no production implementation consumes is a version of the same mistake. The guard is that this release emits and honours both in every reference producer and all four reference subscribers. If a year from now nothing outside this repository uses them, that will be evidence the gating condition was the better rule, and it should be said so in the roadmap rather than quietly forgotten.

The proposal reaches **Final** when 1.1.0 ships.
