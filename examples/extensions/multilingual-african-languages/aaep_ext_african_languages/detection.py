# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Guessing what language a string is in, and saying how sure that is.

A producer usually knows: it chose the language and it can declare it. This is
for the case where it does not, which is more common than it sounds. An agent
summarising a document, relaying a tool's output, or quoting a user's own
words is handling text whose language nobody told it.

What this returns is a **hint**, and the word matters. Chapter 11 §11.1 makes
`primary_language` a producer's declaration about its own text, and a guess
dressed as a declaration is worse than no declaration: a subscriber told
`primary_language: "yo"` will select a Yoruba voice, and if the text was
actually Hausa the user hears Hausa read with Yoruba phonology, which is
harder to follow than hearing it read in a neutral voice.

So every result carries a confidence, and `detect_language_hint` is explicit
that a producer should declare what it knows and hint only at what it does
not. A caller that wants one answer and no nuance can use
`most_likely_language`, which returns None rather than a low-confidence guess.

### How it works, and what it cannot do

Script first: Arabic script narrows the field to a handful of languages, and
Hebrew script to fewer. Then, within Latin script, the diacritics. Yoruba
marks tone with acute and grave accents and marks open vowels with a dot
below; Igbo uses the dot below and a different tone pattern; Hausa in Latin
script uses hooked consonants that neither of the others has. Those are
distinguishing, and they are the whole basis of the guess.

What it cannot do is tell Yoruba from Igbo in text that happens to carry no
diacritics, which is common in informal writing and in text that has been
through a system that stripped them. It says so, with a low confidence,
rather than picking one.

It is not a general language identifier and does not try to be. A real one is
a trained model over a few hundred languages; this covers the three this
extension translates, plus enough script detection to recognise when text is
in something else entirely, which is the answer a producer most needs.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

#: Confidence bands. Deliberately words rather than a number: a float invites
#: a caller to compare two guesses that are not comparable, and nothing here
#: computes a probability.
Confidence = str

#: What the guess is based on, so a caller can tell a strong signal from a
#: weak one without reading this file.
Basis = str


@dataclass(frozen=True)
class LanguageHint:
    """
    A guess at a language, with how it was arrived at.

    `language` is a BCP 47 subtag, or None when nothing could be said.
    """

    language: str | None
    confidence: Confidence
    basis: Basis
    #: Other languages the evidence is consistent with, best first. Reading
    #: this is how a caller finds out that "ar" was a script match and the
    #: text could equally be Persian or Urdu.
    alternatives: tuple[str, ...] = ()

    @property
    def is_usable(self) -> bool:
        """
        Whether this is strong enough to act on.

        "high" only. A subscriber selecting a voice on a "medium" guess will
        sometimes read Hausa with Yoruba phonology, which is worse for the
        listener than a neutral voice.
        """
        return self.language is not None and self.confidence == "high"


#: Scripts that narrow the field usefully, with the languages each is
#: consistent with, most common first. These are not language detections:
#: Arabic script is used for Arabic, Persian, Urdu and more, and saying so is
#: the honest answer.
_SCRIPT_LANGUAGES: dict[str, tuple[str, ...]] = {
    "ARABIC": ("ar", "fa", "ur", "ps", "sd", "ckb"),
    "HEBREW": ("he", "yi"),
    "CYRILLIC": ("ru", "uk", "bg", "sr"),
    "GREEK": ("el",),
    "DEVANAGARI": ("hi", "mr", "ne"),
    "ETHIOPIC": ("am", "ti"),
    "HANGUL": ("ko",),
    "THAI": ("th",),
}

#: Characters that distinguish the three languages this extension translates,
#: within Latin script.
#:
#: Yoruba: dot below on e, o and s, plus acute and grave for tone.
#: Igbo: dot below on i, o and u, and no s with a dot.
#: Hausa (Boko): hooked b, d, k and an apostrophe-y, none of which the other
#: two use.
_YORUBA_ONLY = frozenset("ẹọṣẸỌṢ")
_IGBO_ONLY = frozenset("ịụỊỤ")
_HAUSA_ONLY = frozenset("ɓɗƙƁƊƘ")
#: Shared between Yoruba and Igbo, so it narrows to those two and no further.
_YORUBA_OR_IGBO = frozenset("ọỌ")


def script_of(text: str) -> str | None:
    """
    The dominant Unicode script of a string, or None.

    Counts letters only. Digits, spaces and punctuation are shared between
    scripts and would drown the signal in a string like "50,000 ₦".
    """
    counts: dict[str, int] = {}
    for char in text:
        if not char.isalpha():
            continue
        try:
            name = unicodedata.name(char)
        except ValueError:
            continue
        script = name.split(" ")[0]
        counts[script] = counts.get(script, 0) + 1
    if not counts:
        return None
    return max(counts, key=lambda key: counts[key])


def detect_language_hint(text: str) -> LanguageHint:
    """
    Guess what language a string is in.

    Returns a LanguageHint, never raises, and never returns a language it
    cannot justify. Read `confidence` before acting: see the note on
    `LanguageHint.is_usable`.
    """
    if not text or not text.strip():
        return LanguageHint(None, "none", "the string is empty")

    script = script_of(text)
    if script is None:
        return LanguageHint(
            None, "none",
            "the string contains no letters, only digits or punctuation",
        )

    # A non-Latin script is the strongest signal available, and it is still
    # not a language. Arabic script is Arabic, Persian, Urdu and others.
    if script in _SCRIPT_LANGUAGES:
        candidates = _SCRIPT_LANGUAGES[script]
        return LanguageHint(
            candidates[0],
            "medium" if len(candidates) > 1 else "high",
            f"written in {script.title()} script",
            alternatives=candidates[1:],
        )

    if script != "LATIN":
        return LanguageHint(
            None, "none",
            f"written in {script.title()} script, which this extension does "
            "not cover",
        )

    # Latin script. The diacritics are the only evidence there is.
    characters = set(text)

    if characters & _HAUSA_ONLY:
        return LanguageHint(
            "ha", "high",
            "contains hooked consonants used in Hausa Boko orthography and "
            "not in Yoruba or Igbo",
        )

    yoruba_marks = characters & _YORUBA_ONLY
    igbo_marks = characters & _IGBO_ONLY

    if igbo_marks and not (yoruba_marks - _YORUBA_OR_IGBO):
        return LanguageHint(
            "ig", "high",
            "contains dotted i or u, used in Igbo and not in Yoruba",
        )

    if yoruba_marks - _YORUBA_OR_IGBO:
        return LanguageHint(
            "yo", "high",
            "contains dotted e or s, used in Yoruba and not in Igbo",
        )

    if yoruba_marks or igbo_marks:
        return LanguageHint(
            "yo", "medium",
            "contains a dotted o, which Yoruba and Igbo share",
            alternatives=("ig",),
        )

    if _has_tone_accents(text):
        return LanguageHint(
            None, "low",
            "carries tone accents, so it is likely a tonal language written "
            "in Latin script, but nothing here distinguishes which",
            alternatives=("yo", "ig"),
        )

    return LanguageHint(
        None, "low",
        "plain Latin script with no distinguishing diacritics. Yoruba and "
        "Igbo written without their diacritics are not distinguishable from "
        "each other or from English by this method",
        alternatives=("en", "yo", "ig", "ha"),
    )


def most_likely_language(text: str) -> str | None:
    """
    One answer, or None.

    For a caller that wants to act rather than reason. Returns a language only
    when the guess is strong enough to act on; a weaker guess comes back None,
    because selecting the wrong voice is worse for a listener than selecting
    none.
    """
    hint = detect_language_hint(text)
    return hint.language if hint.is_usable else None


def _has_tone_accents(text: str) -> bool:
    """Whether the string carries combining acute or grave accents."""
    decomposed = unicodedata.normalize("NFD", text)
    return any(char in ("́", "̀") for char in decomposed)
