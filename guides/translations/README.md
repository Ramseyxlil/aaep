# Translating the AAEP guides

**Status: nothing is translated yet.** This directory is where translations
will live, and this file is how to contribute one.

---

## Why this matters more than it usually does

AAEP exists so that somebody using a screen reader can tell what an AI agent is
doing. A guide only in English means the people who can build that are the
people who read English. Yoruba, Hausa and Igbo together are first languages
for well over a hundred million people, and the protocol's own multilingual
extension uses them as its worked example. Shipping that extension while the
guide explaining it is English-only is a gap worth closing.

---

## What we are asking for

The [Quickstart](../QUICKSTART.md) first, in any of:

| Language | Code | Issue |
|---|---|---|
| Yoruba | `yo` | [#51](https://github.com/Ramseyxlil/aaep/issues/51) |
| Hausa | `ha` | [#52](https://github.com/Ramseyxlil/aaep/issues/52) |
| Igbo | `ig` | [#53](https://github.com/Ramseyxlil/aaep/issues/53) |
| Spanish | `es` | [#54](https://github.com/Ramseyxlil/aaep/issues/54) |
| Portuguese | `pt` | [#55](https://github.com/Ramseyxlil/aaep/issues/55) |
| French | `fr` | [#56](https://github.com/Ramseyxlil/aaep/issues/56) |

One open issue per language carries the `translation` and `help wanted`
labels. Comment on the one you want before starting, so two people do not
translate the same document twice.

Other languages are welcome. Open an issue and say which one.

---

## No machine translation

**Do not submit machine-translated text, and do not post-edit it.** A pull
request that turns out to be machine translated will be closed, with thanks
and without hard feelings, but it will be closed.

This is not purism. Three specific things go wrong:

1. **Tone marks.** In Yoruba and Igbo a tone mark is part of the word, not
   decoration. `ọkọ` is a husband and `ọkọ̀` is a vehicle. Machine translation
   drops and misplaces them, and the result reads as a different word to
   somebody listening through a screen reader, which is precisely the audience
   this protocol serves.
2. **Technical vocabulary.** There is often no settled Yoruba or Hausa term
   for "event envelope" or "reply token". Choosing one is a judgment call about
   what a developer in that language will recognise, and it has to be made
   consistently across a whole document. A translation engine makes a
   different choice every paragraph.
3. **Confidence.** A machine translation reads fluently whether or not it is
   correct, so a reviewer who does not speak the language cannot tell. The
   maintainer does not speak all six of these languages and cannot review a
   translation on the text alone, which is why the next section exists.

---

## Native-speaker review is required

Every translation needs **two people**: a translator and a reviewer, both
fluent, and ideally at least one who uses assistive technology in that
language.

The reviewer is not a formality. The maintainer reads English and Yoruba and
cannot assess the rest, so a single-author translation in Hausa, Igbo,
Spanish, Portuguese or French would be merged on trust alone. Two names on it
is what makes it reviewable.

If you can translate but cannot find a reviewer, open the pull request anyway
and say so. It will stay open, marked as awaiting review, rather than being
merged or closed. Somebody will turn up. It is better for a good translation
to wait than for an unreviewed one to ship.

If you can review but not translate, say so on the language's issue. A
reviewer waiting is what persuades a translator to start.

---

## How to contribute one

1. Comment on the issue for your language so nobody duplicates your work.
2. Copy `guides/QUICKSTART.md` to `guides/translations/<code>/QUICKSTART.md`,
   using the language code from the table above.
3. Translate the prose. Leave these alone:
   - code blocks, including comments inside them
   - file paths, command names, flags and URLs
   - field names from the protocol (`summary_normal`, `reply_token`,
     `aaep:agent.awaiting.confirmation`, and the rest)
   - the `aaep:` prefix and every event type
4. Where a technical term has no settled translation, keep the English term
   and gloss it in the local language on first use. A developer searching for
   `reply_token` needs to find it.
5. Add yourself and your reviewer to the header, as below.
6. Open a pull request titled `Translate the Quickstart into <Language>`.

### Header

Start the file with:

```markdown
<!--
Translation of guides/QUICKSTART.md
Translated by: <name>
Reviewed by: <name>
Source revision: <the commit SHA of QUICKSTART.md you translated>
-->
```

The source revision is how the next person can tell what changed in the
English since, without diffing two languages by eye.

---

## Keeping a translation current

The English guides change. A translation that silently falls behind is worse
than none, because somebody follows it and the commands no longer work.

- Translations are not blocking. An English change does not wait for six
  translations to catch up.
- When the English Quickstart changes materially, an issue is opened against
  each existing translation naming the sections affected.
- A translation more than two minor versions behind gets a note at the top
  saying so, pointing at the English, rather than being deleted.

Updating a translation is a smaller job than starting one, and a translator who
has moved on is under no obligation. Say so and somebody else can pick it up.

---

## Credit

Translators and reviewers are credited by name in the file header and in the
release notes for the version the translation lands in. If you would rather not
be named, say so and you will not be.

---

## Questions

Open a [Discussion](https://github.com/Ramseyxlil/aaep/discussions) or comment
on your language's issue. Questions about terminology are worth asking in
public: the next translator into that language will hit the same ones.
