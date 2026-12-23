# Multilingual AAEP

How to carry agent events in more than one language, and what the multilingual
extension does that the core protocol deliberately does not.

The core protocol handles language the way it handles everything else: it gives
you the fields and stays out of the decisions. `localization_hints` carries a
language tag, a text direction and a list of available languages, and
`summary_brief`, `summary_normal` and `summary_verbose` carry the text.
Everything past that, which is to say everything that makes a multilingual
subscriber work, is an extension's job.

[`aaep-ext-african-languages`](../examples/extensions/multilingual-african-languages/)
is a worked one. It started as a translation table for Yoruba, Hausa and Igbo,
and in extension 1.0 it gained the three things a multilingual subscriber turns
out to need: right-to-left support, language detection hints, and fallback
chains.

Extension id: `aaep-ext-african-languages`.

---

## 1. Direction, which is not a property of a language

Yoruba, Hausa and Igbo are all written left to right, so `text_direction` has
existed since 1.0.0 and has never been exercised. Arabic and Hebrew are the
reason to exercise it.

```python
from aaep_ext_african_languages import text_direction_for_language

text_direction_for_language("ar")        # Direction.RTL
text_direction_for_language("he")        # Direction.RTL
text_direction_for_language("yo")        # Direction.LTR
text_direction_for_language("az-Arab")   # Direction.RTL, from the script subtag
text_direction_for_language("xyz")       # Direction.AUTO, meaning do not know
```

Three things in that list are worth noticing.

**The script subtag wins.** `az-Arab` is right to left and `az-Latn` is left to
right, and the language subtag is the same. A lookup table keyed on language
alone gets one of those two wrong.

**Unknown is `auto`, not `ltr`.** A subscriber that defaults an unrecognised
tag to left to right renders Arabic backwards for anybody whose tag it did not
recognise. `auto` means "let the renderer work it out from the text", which is
what the Unicode Bidirectional Algorithm does and what HTML's `dir="auto"`
asks for.

**Mixed text is normal.** An agent reporting a tool call in an Arabic session
produces a sentence with an English identifier in the middle of it. That is the
case the isolate controls exist for:

```python
from aaep_ext_african_languages import isolate, is_mixed_direction

is_mixed_direction("الملف config.yaml")     # True
isolate("config.yaml", direction=Direction.LTR)
# wraps the run in U+2066 .. U+2069 so it does not reorder the sentence
```

### What a subscriber must do with direction

Strip the bidi controls from anything it is about to log, and from anything it
is about to display as plain text in a context that does not handle them.

```python
from aaep_ext_african_languages import has_bidi_controls, strip_bidi_controls
```

A right-to-left override in event text can make a logged line read as the
opposite of what it says, which is the same class of problem as the trojan
source attack on compilers. The reference producers' `safe_for_log` escapes
these characters by codepoint before anything reaches a log, and a subscriber
rendering event text into a terminal should do the same.

---

## 2. Detection is a hint, and says so

`detect_language_hint` looks at a string and guesses. It returns a hint object
rather than a tag, and the difference is the point:

```python
from aaep_ext_african_languages import detect_language_hint

hint = detect_language_hint("Ẹ jọ̀wọ́, ṣé o fẹ́ tẹ̀síwájú?")
hint.language      # "yo"
hint.confidence    # "high", "medium" or "low"
hint.basis         # "contains dotted e or s, used in Yoruba and not in Igbo"
hint.alternatives  # other candidates it considered
hint.is_usable     # whether the confidence clears the bar
```

Yoruba, Igbo and Hausa share an alphabet, so the detection works on the
diacritics that only one of them uses: `ẹ` and `ọ` for Yoruba, `ụ` and `ị` for
Igbo, `ɓ` and `ɗ` for Hausa. A string with none of those is undetectable, and
the hint says so instead of guessing.

**Never write a detected language into `localization_hints.language`.** That
field is the producer declaring what language the text is in. A detection is a
subscriber's guess about somebody else's text, and recording a guess in the
field reserved for a declaration means every downstream consumer treats the
guess as fact. Use it to pick a voice, to choose a speech rate, or to ask the
user; do not use it to rewrite the event.

---

## 3. Fallback chains, which RFC 4647 already specified

A subscriber that wants `yo-NG` and a producer that offers `yo` should agree.
A subscriber that wants `yo-NG` and a producer that offers only `en` should get
`en` rather than nothing.

```python
from aaep_ext_african_languages import resolve_chain, chain_from_event

chain = resolve_chain(
    preferred=["yo-NG", "en-GB"],
    available=["yo", "en", "ha"],
)
chain.chain   # ("yo", "en"), in the order to try them
chain.first   # "yo"
chain.notes   # one line per step saying what was tried and why it resolved
```

The matching is RFC 4647 lookup: progressively truncate the preferred tag at
each hyphen until something matches, so `yo-NG-x-private` tries `yo-NG-x`,
`yo-NG`, then `yo`. This is the same algorithm `Accept-Language` uses, and
implementing anything else means a subscriber that disagrees with every browser
on the same machine.

`select_summary` goes through a chain rather than comparing tags exactly, which
is what makes a `yo-NG` preference reach a Yoruba translation table keyed on
`yo`.

---

## 4. Speech rate, which is a language fact

The extension recommends 110 to 150 words per minute for Yoruba and Igbo and
130 to 170 for Hausa:

```python
from aaep_ext_african_languages import recommended_pace

recommended_pace("yo")   # {"min": 110, "max": 150, "default": 130}
```

Tone perception takes processing time that a syllable-timed language does not
demand. In Yoruba, `é`, `è` and `e` are three different words, and an engine
running at a rate tuned for English runs them together.

A producer emitting text in one of these languages SHOULD use the
recommendation as its `pace_wpm`, per
[§3.4.5](../spec/03-event-envelope.md). See
[the speech hints guide](SPEECH_HINTS.md) for what a subscriber then does with
it, including the cases where it correctly does nothing.

---

## 5. Claiming the multilingual dimension

The conformance suite has an optional **multilingual** dimension, separate from
Levels 1 to 3. A level says the implementation is conforming; a dimension says
it does something extra, and the two are reported separately so neither can be
mistaken for the other.

There is no flag to turn it on. A producer run computes both dimensions from
the events it saw and reports them next to the level:

```bash
aaep-conformance producer --endpoint http://localhost:8080 --level 1
```

The checks, `DIM-ML-001` to `DIM-ML-005`, look for a declared language on every
event carrying text, a direction that matches the language, usable fallback
information, tone marks that survived the trip, and a pace recommendation where
the language has one.

A dimension can come back **not applicable**, which is not a failure. A
producer that only ever emits English is not failing the multilingual
dimension; there is nothing to claim. The report says so in those words rather
than printing a zero that reads like one.

Computing a dimension cannot cost you the run either. If the dimension checks
raise, the core report still comes back: a level is a conformance claim and a
dimension is a label, and a label must not be able to take a claim away.

---

## 6. What this extension does not do

It does not translate. The tables are hand-written by people who speak the
languages, and nothing in this repository machine-translates anything into a
language whose output nobody present can check. A wrong translation announced
confidently to somebody who cannot see the screen is worse than English they
did not ask for.

It does not cover any language past Yoruba, Hausa, Igbo, Arabic and Hebrew, and
of those five, only the first three have translation tables. The direction and
detection work covers more because direction and detection are mechanical;
translation is not.

If you want another language in it, the thing that is needed is a native
speaker, not a pull request from somebody with a dictionary. See
[`guides/translations/README.md`](translations/README.md).

---

## Where this fits

- [Chapter 11](../spec/11-internationalization.md): what the core protocol requires
- [Chapter 7](../spec/07-extensions.md): how extensions are namespaced and negotiated
- [Extensions guide](EXTENSIONS_GUIDE.md): writing your own
- [The extension itself](../examples/extensions/multilingual-african-languages/)
- [Speech hints](SPEECH_HINTS.md): `pace_wpm` and `cognitive_load`
