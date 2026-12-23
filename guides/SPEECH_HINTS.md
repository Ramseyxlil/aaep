# Speech hints: `pace_wpm` and `cognitive_load`

Two optional envelope fields, added in 1.1.0 by
[ACP-0004](../governance/proposals/ACP-0004-pace-and-cognitive-load.md). Both
are hints about how an event's text should reach a person. Neither changes what
the event means, and a subscriber that ignores both is still conforming.

This guide is the practical version of [§3.4.5 and §3.4.6](../spec/03-event-envelope.md).
The specification says what is required; this says what to do about it, and
what four real screen reader integrations found when they tried.

---

## The short version

**If you are writing a producer**, set `pace_wpm` when you know something about
the language the text is in, and leave it out otherwise. Set `cognitive_load`
only to describe what you did to the text, never to say how important it is.

**If you are writing a subscriber**, you may ignore both. If you honour
`pace_wpm`, clamp it to what your engine can do, never refuse an event over it,
and never let it override a rate the user set. If you honour `cognitive_load`,
treat `reduced` as "give this room", not as "this is urgent".

**If you are only interested in whether you broke anything**, run the
conformance suite: `L1-ENV-009` checks both fields and `L1-COMPAT-001` checks
that an event carrying them is still a valid 1.0 event.

---

## 1. `pace_wpm`

An integer, 80 to 600, giving the speech rate in words per minute at which the
producer recommends this event's human-readable strings be read.

### Why a producer would know better than a subscriber

Usually it does not, which is why the field is optional and why most events
should not carry it. The case where it does is language.

Tone perception takes processing time that a syllable-timed language does not
demand. In Yoruba, `é`, `è` and `e` are three different words, and a speech
engine running at a rate tuned for English runs them together. The multilingual
extension recommends 110 to 150 words per minute for Yoruba and Igbo and 130 to
170 for Hausa for that reason, and a producer emitting Yoruba text knows the
text is Yoruba while the subscriber may only know that it does not recognise
the language tag.

So: a producer that is using an extension with a rate recommendation for the
event's language SHOULD use it. A producer with no such information should omit
the field rather than guess.

### What a producer must not do

Do not put `pace_wpm` on an event with no human-readable strings. There is
nothing to read, so a rate at which to read it is meaningless, and a subscriber
given one has to guess what was intended.

In the reference producers, this is a list rather than a judgement call:

```python
HUMAN_READABLE_FIELDS = (
    "summary_brief", "summary_normal", "summary_verbose",
    "chunk", "action", "consequence", "question", "args_summary",
)
```

An event with none of those fields gets no hint.

### What a subscriber must do

Three requirements, in the order they matter.

**A rate the user set wins.** Somebody who reads at 400 words per minute has
chosen that, and a producer recommending 130 must not take it from them. This
is the one requirement in the field's whole definition that, broken, makes
things worse for the person the field is supposed to help.

**Clamp, never refuse.** A rate your engine cannot reach becomes the nearest
one it can. An event is never dropped because its hint was out of range: the
hint is about the text, and losing the text over the hint loses the thing the
user needed.

**Say what you did.** A subscriber that cannot act on the field at all should
say so once, at startup, rather than silently ignoring it.

The shared helper in the Python subscribers answers all three in one call:

```python
from aaep_nvda_subscriber.pacing import speech_adjustments

adjustments = speech_adjustments(
    event,
    honour_pace=config.honour_pace_wpm,
    user_rate_wpm=config.user_speech_rate_wpm,   # None if they have not set one
    engine_min=config.engine_rate_min_wpm,
    engine_max=config.engine_rate_max_wpm,
)
# adjustments.rate_wpm is None when nothing should change
```

`rate_wpm` comes back as `None` when the user has set a rate, which means
"change nothing". That is right for an engine holding a persistent rate
setting, and wrong for anything that takes a rate per utterance: see the
VoiceOver note below.

### What four platforms actually allow

| Subscriber | Can it set a rate? | What that means |
|---|---|---|
| NVDA add-on | Yes, per utterance | The hint is honoured, clamped to the synthesiser's range |
| Narrator bridge | Yes, through the announcer | Same |
| VoiceOver bridge | Not on the VoiceOver path | VoiceOver's scripting interface carries no rate, so the user's rate governs everything. On the `say` fallback a rate is set per utterance, so the hint applies there |
| Orca bridge | Yes, converted | Speech Dispatcher's rate is -100 to 100, relative to whatever the output module calls normal, so the conversion goes through an assumed baseline and says so |

Two things worth taking from that table.

A subscriber that cannot honour the hint is not a deficient subscriber. The
VoiceOver path not carrying a rate means the user's own rate always wins, which
is exactly what §3.4.5 asks for.

A subscriber whose speech is stateless has an extra obligation. `None` means
"leave the rate alone", and a path that takes a rate per utterance has no rate
to leave alone: it falls back to a system default, which is not the user's
setting. Such a subscriber has to pass the user's own rate explicitly. The
VoiceOver bridge does this, and the comment in its handler says why.

---

## 2. `cognitive_load`

A string, one of `low`, `standard` or `reduced`, saying how much the event
asks of the person receiving it.

### Absent is not `standard`

An absent `cognitive_load` means the producer has not assessed it. A subscriber
must behave as it did before the field existed, which is not the same as
behaving as though the producer said `standard`.

This matters for forward compatibility too. A value from a later version that
this subscriber has never heard of is treated the same way as an absent one:
as if the field were not there. A subscriber that falls back to `standard` on
an unknown value is asserting something the producer did not say.

### `reduced` describes the producer, not the reader

`reduced` means the producer deliberately simplified this event's text because
the underlying content is demanding. It does not mean the event is important.

That distinction is the whole reason the field is separate from `urgency`, and
it has a precedent worth remembering: `aria-live="assertive"` became useless by
being applied to everything that mattered to the author. A producer that emits
`reduced` to mean "pay attention" makes the field useless for the people it is
for, who are the people least able to work around it.

So, for a producer: set `reduced` when you simplified the text. Set `low` for
routine progress. Set `standard` for ordinary content. Set nothing if you have
not thought about it, which is an honest answer.

### What a subscriber should do with `reduced`

§3.4.6 says a subscriber SHOULD give a `reduced` event more room. In the
reference subscribers that means two things.

**Slow down a little.** The shared helper multiplies the rate by 0.85 when the
event is `reduced`, unless the user has set their own rate, in which case
nothing changes.

**Do not bury it.** Every subscriber has a priority that means "write this down
but do not say it", used for progress and state changes. A `reduced` progress
event is moved out of that and into the next priority up, because the producer
has said this one is demanding and the whole point of giving room is not
discarding it.

The NVDA add-on and the Narrator bridge both got this wrong at first: they
computed the adjustment, raised the priority, and then announced at a hardcoded
low one, so marking an event `reduced` made no difference to anybody. Both have
a regression test now. If you are implementing this, that is the mistake to
check for: it is invisible unless something asserts on the priority.

---

## 3. Backward compatibility

Both fields are optional additions, so a 1.0 subscriber ignores them and keeps
working. The conformance suite proves it rather than asserting it.

`L1-COMPAT-001` validates every event against the envelope schema **as it
shipped in 1.0.0**, kept byte for byte in the suite's fixtures, rather than
against a reconstruction. A reconstruction would be written by whoever is
making the change it is meant to catch.

The check also reports a top-level field it does not recognise. 1.0.0 does not
set `additionalProperties: false`, so a new envelope field validates fine and a
1.0 subscriber ignores it, which is conforming. It is reported anyway, because
an envelope field added without being recorded is a field nothing is checking
the compatibility of.

---

## 4. Testing your implementation

**A producer.** Run the conformance suite against it. `L1-ENV-009` checks that
`pace_wpm` is in range, that it is an integer rather than a string or a
boolean, that `cognitive_load` is one of the three values, and that neither
appears on an event with no human-readable text.

**A subscriber.** The requirements that matter are not about parsing, so a
schema check will not find them. Test these:

- An event with `pace_wpm: 130` and a user rate of 400 reads at 400.
- An event with `pace_wpm: 50000` is still announced.
- An event with `cognitive_load: "extremely-reduced"`, which does not exist,
  behaves exactly like an event with no `cognitive_load` at all.
- A `reduced` progress event is not silently dropped by whatever normally
  discards progress events.

The four reference subscribers each have these, written against an injected
announcer so they run without a screen reader. They are worth reading before
writing your own.

---

## Where this fits

- [Chapter 3 §3.4.5 and §3.4.6](../spec/03-event-envelope.md): the normative definitions
- [ACP-0004](../governance/proposals/ACP-0004-pace-and-cognitive-load.md): why both fields exist and what was rejected
- [Chapter 12](../spec/12-versioning.md): what a minor version may add
- [Subscribers' guide](SUBSCRIBERS_GUIDE.md): everything else a subscriber owes the user
- [Manual testing checklist](MANUAL_AT_TESTING.md): how to check these by ear, which is the only way to check them properly
