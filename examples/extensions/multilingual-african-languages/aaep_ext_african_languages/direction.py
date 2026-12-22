# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Text direction, and keeping a mixed-direction string readable.

Yoruba, Hausa and Igbo are all written left to right in Latin script, so this
extension has carried a `text_direction` field since 1.0.0 and never exercised
it. Arabic and Hebrew are the reason to.

The problem right-to-left support actually solves is not "render the text
backwards". Browsers and speech engines implement the Unicode Bidirectional
Algorithm (UAX #9) and get a paragraph of Arabic right on their own. What they
cannot get right is a string a producer *built* by interpolating one direction
into another:

    "Transferring {amount} to {recipient}"

with an Arabic recipient name and a Latin-script amount. The algorithm
resolves direction over the whole run, so the amount can end up on the wrong
side of the name, or the trailing full stop can jump to the front of the line.
A screen reader then reads the sentence in an order the producer did not
write, and for a confirmation that means reading the wrong amount or the wrong
recipient.

The fix is isolation: wrap each interpolated value so the algorithm resolves
its direction separately from the sentence around it. That is what `isolate`
does, and it is the one thing in this module that changes what a user hears.

No Arabic or Hebrew translations of AAEP summaries ship here. Translating the
protocol's text is work for a native speaker, and inventing it would be worse
than not having it. What ships is the machinery a translation would need, and
the direction and script handling for text a producer supplies itself.
"""

from __future__ import annotations

import unicodedata
from typing import Literal

#: The three values AAEP's `localization_hints.text_direction` allows.
#: `auto` defers to the Unicode Bidirectional Algorithm.
Direction = Literal["ltr", "rtl", "auto"]

#: Unicode isolate controls, from UAX #9. These are the characters the
#: algorithm itself defines for exactly this purpose, which is why they are
#: used rather than the older embedding controls (RLE, LRE, PDF): an isolate
#: does not affect the direction of the text around it, and an embedding does.
#:
#: Written as codepoints rather than literals on purpose. A literal
#: bidirectional control in source reorders the source, which is the
#: trojan-source hazard, and a reviewer cannot see it.
LRI = chr(0x2066)  #: Left-to-Right Isolate
RLI = chr(0x2067)  #: Right-to-Left Isolate
FSI = chr(0x2068)  #: First Strong Isolate
PDI = chr(0x2069)  #: Pop Directional Isolate

#: Every isolate and embedding control, for stripping.
BIDI_CONTROLS = frozenset({
    chr(0x202A),  # LRE
    chr(0x202B),  # RLE
    chr(0x202C),  # PDF
    chr(0x202D),  # LRO
    chr(0x202E),  # RLO
    LRI, RLI, FSI, PDI,
    chr(0x200E),  # LRM
    chr(0x200F),  # RLM
})

#: Languages whose default script is written right to left, by BCP 47 subtag.
#:
#: Not a complete list of the world's RTL languages, and not meant to be: it
#: covers the two AAEP's internationalization chapter names, plus the others
#: that use the same two scripts, because a producer declaring `fa` or `ur`
#: has the same problem as one declaring `ar` and should not have to discover
#: that this table stops at two.
_RTL_LANGUAGES: frozenset[str] = frozenset({
    "ar",   # Arabic
    "he",   # Hebrew
    "fa",   # Persian
    "ur",   # Urdu
    "ps",   # Pashto
    "sd",   # Sindhi
    "ug",   # Uyghur
    "yi",   # Yiddish
    "dv",   # Dhivehi
    "ckb",  # Central Kurdish
    "arc",  # Aramaic
    "syr",  # Syriac
})

#: Unicode bidirectional categories that are strongly right to left.
_STRONG_RTL_CATEGORIES = frozenset({"R", "AL"})


def text_direction_for_language(language: str) -> Direction:
    """
    The writing direction for a BCP 47 language tag.

    Reads the script subtag when there is one, because that is the thing that
    actually decides: `az-Arab` is right to left and `az-Latn` is not, and the
    language subtag alone cannot tell you which.

    An unrecognised language gets "auto" rather than "ltr". Guessing left to
    right for a language nobody listed is how a right-to-left language ends up
    rendered backwards, and "auto" tells the subscriber to let the Unicode
    algorithm decide, which is right far more often than a guess.
    """
    if not language:
        return "auto"

    parts = language.replace("_", "-").split("-")
    subtag = parts[0].lower()

    # A script subtag is four letters. It wins: it is more specific than the
    # language, and it is there precisely to say which script is meant.
    for part in parts[1:]:
        if len(part) == 4 and part.isalpha():
            script = part.title()
            if script in ("Arab", "Hebr", "Thaa", "Syrc", "Nkoo", "Adlm"):
                return "rtl"
            if script in ("Latn", "Cyrl", "Grek", "Hans", "Hant", "Jpan",
                          "Kore", "Deva", "Ethi"):
                return "ltr"

    if subtag in _RTL_LANGUAGES:
        return "rtl"

    # The three this extension translates, plus the languages its own
    # documentation uses. Imported here rather than at module scope because
    # translations imports this module and the cycle would not resolve.
    from aaep_ext_african_languages.translations import SUPPORTED_LANGUAGES
    if subtag in SUPPORTED_LANGUAGES or subtag in ("en", "fr", "pt", "es"):
        return "ltr"

    return "auto"


def direction_of_text(text: str) -> Direction:
    """
    The direction a string resolves to, from its first strong character.

    This is UAX #9 rule P2 and P3: scan for the first character with a strong
    directional category and take its direction; with none, the paragraph is
    left to right. Digits and punctuation are not strong, which is why a
    string that is only "50,000" comes back "auto" rather than "ltr": it has
    no direction of its own and takes the direction of whatever it is placed
    in. That is exactly the case `isolate` exists for.
    """
    for char in text:
        category = unicodedata.bidirectional(char)
        if category in _STRONG_RTL_CATEGORIES:
            return "rtl"
        if category == "L":
            return "ltr"
    return "auto"


def isolate(text: str, *, direction: Direction = "auto") -> str:
    """
    Wrap a value so the text around it keeps its own direction.

    Use this on anything a producer interpolates into a sentence: an account
    number, a recipient's name, a file path, a tool's output. Without it the
    Unicode algorithm resolves direction across the whole run, and a
    Latin-script amount inside an Arabic sentence, or an Arabic name inside an
    English one, can move to the wrong place or drag the punctuation with it.
    A screen reader then reads the sentence in an order the producer did not
    write. For a confirmation, that means reading the wrong amount or the
    wrong recipient, and the user approving something other than what they
    heard.

    `auto`, the default, uses the First Strong Isolate, which lets the
    algorithm work the value's own direction out. Pass `ltr` or `rtl` when the
    producer knows and the text does not say: a number has no strong direction
    of its own, so an account number that should read left to right inside an
    Arabic sentence needs to be told.

    An empty string comes back empty. Wrapping nothing in controls produces a
    string that is not empty and not visible, which breaks every length check
    and every "is there any text" test downstream.
    """
    if not text:
        return text

    opener = {"ltr": LRI, "rtl": RLI, "auto": FSI}[direction]
    return f"{opener}{text}{PDI}"


def strip_bidi_controls(text: str) -> str:
    """
    Remove every bidirectional control from a string.

    Two uses. Measuring or comparing text that has been through `isolate`,
    where the controls are present and invisible and make a length or an
    equality check wrong. And sanitising text from a producer before it
    reaches a log or a terminal, where a control the producer chose can
    reorder what a reader sees after it.
    """
    return "".join(char for char in text if char not in BIDI_CONTROLS)


def has_bidi_controls(text: str) -> bool:
    """Whether a string carries any bidirectional control character."""
    return any(char in BIDI_CONTROLS for char in text)


def is_mixed_direction(text: str) -> bool:
    """
    Whether a string contains strong characters of both directions.

    A producer building a sentence from pieces should isolate each piece. This
    answers the question a test or a lint wants to ask: did it.
    """
    seen_ltr = False
    seen_rtl = False
    for char in strip_bidi_controls(text):
        category = unicodedata.bidirectional(char)
        if category == "L":
            seen_ltr = True
        elif category in _STRONG_RTL_CATEGORIES:
            seen_rtl = True
        if seen_ltr and seen_rtl:
            return True
    return False


def localization_hints_for(
    language: str,
    *,
    available_languages: list[str] | None = None,
    fallback_chain: list[str] | None = None,
) -> dict[str, object]:
    """
    Build the `localization_hints` object for an event.

    The direction comes from the language rather than being passed in, because
    a producer that has to remember to say "rtl" is a producer that will
    forget. See Chapter 3 §3.3.3 and Chapter 11 §11.4.
    """
    hints: dict[str, object] = {
        "primary_language": language,
        "text_direction": text_direction_for_language(language),
    }
    if available_languages:
        hints["available_languages"] = list(available_languages)
    if fallback_chain:
        hints["fallback_chain"] = list(fallback_chain)
    return hints
