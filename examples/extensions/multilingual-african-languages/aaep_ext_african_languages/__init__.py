# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Multilingual African Languages Extension for AAEP.

Provides idiomatic translations of AAEP event summaries into Yoruba, Hausa,
and Igbo, plus helper functions for locale-aware speech rates, tone-mark
handling, and pluralization.

1.1.0 adds three things the translations needed and did not have: text
direction handling, so a producer interpolating a value into a sentence does
not have the Unicode Bidirectional Algorithm reorder it; language detection
hints, for text whose language nobody declared; and fallback chains that
honour BCP 47 subtag truncation, so a subscriber asking for yo-NG gets Yoruba
rather than English.

No Arabic or Hebrew translations of AAEP summaries ship here. Translating the
protocol's text is work for a native speaker and inventing it would be worse
than not having it. What ships is the direction machinery such a translation
needs, which is also what a producer interpolating Arabic or Hebrew text of
its own needs today.

Public API:

    from aaep_ext_african_languages import (
        translate_summary,          # Get a translated summary for one event
        select_summary,             # Pick the best language with fallback
        recommended_pace,           # Recommended pace_wpm range per language
        preserve_tone_marks,        # Verify Unicode diacritics intact
        pluralize,                  # Language-specific plural rules
        SUPPORTED_LANGUAGES,        # ('yo', 'ha', 'ig')
        # Added in 1.1.0
        text_direction_for_language,  # ltr, rtl or auto for a BCP 47 tag
        isolate,                      # Keep an interpolated value in place
        detect_language_hint,         # Guess a language, with a confidence
        resolve_chain,                # Work out what to try, in order
    )

See README.md for usage examples and the canonical translation table.
"""

from __future__ import annotations

__version__ = "1.1.0"
__author__ = "Abdulrafiu Izuafa"
__email__ = "Abdulrafiu@izusoft.tech"
__license__ = "MIT"
__aaep_spec_version__ = "1.1.0"
__extension_id__ = "aaep-ext-african-languages"


from aaep_ext_african_languages.translations import (
    SUPPORTED_LANGUAGES,
    interpolate,
    load_translations,
    select_summary,
    translate_summary,
)
from aaep_ext_african_languages.locale_data import (
    PACE_WPM,
    pluralize,
    preserve_tone_marks,
    recommended_pace,
    script_for_language,
)
from aaep_ext_african_languages.direction import (
    BIDI_CONTROLS,
    Direction,
    direction_of_text,
    has_bidi_controls,
    is_mixed_direction,
    isolate,
    localization_hints_for,
    strip_bidi_controls,
    text_direction_for_language,
)
from aaep_ext_african_languages.detection import (
    LanguageHint,
    detect_language_hint,
    most_likely_language,
    script_of,
)
from aaep_ext_african_languages.fallback import (
    FallbackChain,
    chain_from_event,
    extensions_of,
    normalise_tag,
    resolve_chain,
    truncations,
)


__all__ = [
    "__version__",
    "__author__",
    "__email__",
    "__license__",
    "__aaep_spec_version__",
    "__extension_id__",
    # Translations API
    "SUPPORTED_LANGUAGES",
    "translate_summary",
    "select_summary",
    "interpolate",
    "load_translations",
    # Locale data API
    "PACE_WPM",
    "recommended_pace",
    "preserve_tone_marks",
    "pluralize",
    "script_for_language",
    # Text direction, added in 1.1.0. Yoruba, Hausa and Igbo are all written
    # left to right, so the text_direction field has existed since 1.0.0 and
    # never been exercised. Arabic and Hebrew are the reason to.
    "Direction",
    "BIDI_CONTROLS",
    "text_direction_for_language",
    "direction_of_text",
    "isolate",
    "strip_bidi_controls",
    "has_bidi_controls",
    "is_mixed_direction",
    "localization_hints_for",
    # Language detection hints, added in 1.1.0. A hint, not a declaration:
    # see the note on LanguageHint.is_usable.
    "LanguageHint",
    "detect_language_hint",
    "most_likely_language",
    "script_of",
    # Fallback chains, added in 1.1.0.
    "FallbackChain",
    "resolve_chain",
    "chain_from_event",
    "normalise_tag",
    "truncations",
    "extensions_of",
]
