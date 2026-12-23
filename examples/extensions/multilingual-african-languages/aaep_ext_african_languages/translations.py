# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
translations.py: Translation lookup and interpolation for AAEP events.

Loads JSON translation files from the translations/ directory and provides
functions to look up event summaries by language with format-string
interpolation of structured event fields.
"""

from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from typing import Any, Literal

logger = logging.getLogger("aaep_ext_african_languages.translations")


SUPPORTED_LANGUAGES = ("yo", "ha", "ig")
SummaryLevel = Literal["summary_terse", "summary_normal", "summary_detailed"]


# === Translation loading ===

@lru_cache(maxsize=8)
def load_translations(language: str) -> dict[str, Any]:
    """
    Load the translation table for a language.

    Looks first in the installed package's `translations/` directory, then
    falls back to a sibling `translations/` directory (development checkout).

    Raises FileNotFoundError if the language file doesn't exist.
    """
    if language not in SUPPORTED_LANGUAGES:
        raise ValueError(
            f"Unsupported language: {language!r}. "
            f"Supported: {SUPPORTED_LANGUAGES}"
        )

    # Try package resource first (works after pip install)
    try:
        resource = files("aaep_ext_african_languages").joinpath(
            "..", "translations", f"{language}.json"
        )
        if resource.is_file():
            return json.loads(resource.read_text(encoding="utf-8"))
    except (FileNotFoundError, AttributeError, ModuleNotFoundError):
        # One of several ways to find the translations, tried in order. A
        # miss here is expected and the next one runs.
        pass

    # Fallback: walk up to find translations/ in development checkout
    here = Path(__file__).resolve().parent
    candidates = [
        here.parent / "translations" / f"{language}.json",
        here.parent.parent / "translations" / f"{language}.json",
    ]
    for path in candidates:
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))

    raise FileNotFoundError(
        f"Translation file not found for language: {language}. "
        f"Looked in: {candidates}"
    )


# === Translation lookup ===

def translate_summary(
    event_type: str,
    *,
    language: str,
    level: SummaryLevel = "summary_normal",
    event_fields: dict[str, Any] | None = None,
) -> str:
    """
    Look up the translated summary for an event type in the given language.

    Format-string placeholders ({tool}, {action}, {consequence}, etc.) are
    interpolated from event_fields if provided.

    Returns an empty string if the event type is not translated (e.g.,
    streaming events which have no canonical summary).

    Raises ValueError if the language is unsupported.
    """
    translations = load_translations(language)
    events = translations.get("events", {})
    event_entry = events.get(event_type)
    if event_entry is None:
        logger.debug(
            "No translation for %s in %s; returning empty",
            event_type, language,
        )
        return ""

    template = event_entry.get(level, "")
    if not template:
        # Fall back through levels if requested level is empty
        for fallback in ("summary_normal", "summary_terse", "summary_detailed"):
            template = event_entry.get(fallback, "")
            if template:
                break

    if event_fields:
        return interpolate(template, event_fields)
    return template


def select_summary(
    event: dict[str, Any],
    *,
    preferred_languages: list[str],
    level: SummaryLevel = "summary_normal",
) -> str:
    """
    Pick the best available summary for an event given a subscriber's
    preferred languages.

    Selection, in order:

      1. The event's own text, if the event is already in a language the
         subscriber asked for. A producer's own wording beats a translation of
         it: the producer knows what it is doing and the translation table
         does not.
      2. A translation, for each language in the resolved fallback chain, in
         order.
      3. Whatever the event provided.

    The chain is resolved rather than the preference list being walked
    directly, which is what changed in 1.1.0. A subscriber asking for `yo-NG`
    used to match nothing, because the preference was compared to the language
    exactly and the translations are keyed on `yo`; the user got English
    because they had been specific about their country. The chain applies BCP
    47's lookup and filtering rules, so `yo-NG` finds `yo` and `yo` finds
    `yo-NG`.

    Returns the chosen summary string, with interpolation applied.
    """
    from aaep_ext_african_languages.fallback import normalise_tag, resolve_chain

    existing_summary = event.get(level, "") or event.get("summary_normal", "")

    hints = event.get("localization_hints")
    hints = hints if isinstance(hints, dict) else {}
    event_language = (
        hints.get("primary_language")
        or event.get("language")
        or "en"
    )

    # Is the event already in something the subscriber asked for? Compared
    # through the chain rather than by equality, so an event in `yo-NG` counts
    # for a subscriber that asked for `yo`.
    if existing_summary:
        own = resolve_chain(list(preferred_languages), [event_language])
        if len(own):
            return existing_summary

    # Then translations, in the order the chain says to try them.
    event_type = event.get("type", "")
    chain = resolve_chain(
        list(preferred_languages),
        list(SUPPORTED_LANGUAGES),
    )
    for lang in chain:
        base = normalise_tag(lang).split("-")[0]
        if base not in SUPPORTED_LANGUAGES:
            continue
        try:
            translated = translate_summary(
                event_type,
                language=base,
                level=level,
                event_fields=event,
            )
            if translated:
                return translated
        except FileNotFoundError:
            continue

    # Whatever the event provided.
    return existing_summary


# === Interpolation ===

_PLACEHOLDER = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


def interpolate(template: str, fields: dict[str, Any]) -> str:
    """
    Replace {placeholder} markers in a template with field values.

    Differs from str.format() in that missing keys are replaced with an
    empty string instead of raising KeyError. This lets translations
    reference optional fields without strict requirements.

    Examples
        >>> interpolate("Calling {tool}", {"tool": "send_email"})
        'Calling send_email'

        >>> interpolate("Calling {tool}", {})  # missing tool
        'Calling '
    """
    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        value = fields.get(key, "")
        return str(value) if value is not None else ""

    return _PLACEHOLDER.sub(_replace, template)
