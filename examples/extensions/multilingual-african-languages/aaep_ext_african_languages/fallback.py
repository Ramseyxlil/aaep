# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Working out which language to use, in order, when the first choice is absent.

A subscriber says what it would like. A producer says what it has. Neither is
a single language, and the answer is not an intersection: it is an ordered
list, because the point of a fallback chain is to say what to try next when
the attempt fails for a reason nobody predicted. A chain that has resolved to
one language is a chain that cannot fall back.

Three things make this more than a list intersection.

**Subtag truncation.** A subscriber asking for `yo-NG` should get `yo` if that
is what exists, because the regional variant is a refinement and not a
different language. BCP 47 calls this the lookup fallback and RFC 4647 §3.4
specifies it: drop subtags from the right until something matches. A naive
exact match fails here, and the user gets English instead of their own
language because they were specific about their country.

**Macrolanguages.** Not handled, and said so rather than quietly wrong. `yo`,
`ha` and `ig` are individual languages, so the case does not arise here; a
chain involving `zh` or `ms` would need it, and this returns the chain
unmodified rather than pretending.

**The last resort has to exist.** A chain ending in a language the producer
cannot produce is a chain that ends in silence. Every chain this builds ends
in something the producer declared, and `resolve_chain` will not return a
chain whose last entry is not available.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class FallbackChain:
    """
    An ordered list of languages to try, and how it was arrived at.

    `chain` is what to use. `notes` says what happened, so an implementer
    debugging "why am I hearing English" has something to read.
    """

    chain: tuple[str, ...]
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def first(self) -> str | None:
        """The language to try first, or None for an empty chain."""
        return self.chain[0] if self.chain else None

    def __iter__(self):
        return iter(self.chain)

    def __len__(self) -> int:
        return len(self.chain)

    def __contains__(self, language: str) -> bool:
        return language in self.chain


def normalise_tag(tag: str) -> str:
    """
    A BCP 47 tag in canonical case, with underscores turned into hyphens.

    `yo_NG`, `YO-ng` and `yo-NG` are the same tag written three ways, and a
    subscriber that sent the first should not be treated as having asked for a
    language nobody has.
    """
    if not tag:
        return ""
    parts = tag.replace("_", "-").split("-")
    out = [parts[0].lower()]
    for part in parts[1:]:
        if len(part) == 4 and part.isalpha():
            out.append(part.title())      # script: Latn
        elif len(part) == 2 and part.isalpha():
            out.append(part.upper())      # region: NG
        elif len(part) == 3 and part.isdigit():
            out.append(part)              # region: 419
        else:
            out.append(part.lower())
    return "-".join(out)


def truncations(tag: str) -> list[str]:
    """
    A tag and every shorter form of it, longest first.

    RFC 4647 §3.4's lookup fallback: `yo-Latn-NG` yields `yo-Latn-NG`,
    `yo-Latn`, `yo`. A single-character subtag marks a private-use or
    extension sequence and takes the subtag after it with it, so dropping one
    at a time would produce a tag that is not well formed.
    """
    normalised = normalise_tag(tag)
    if not normalised:
        return []
    parts = normalised.split("-")
    out = [normalised]
    while len(parts) > 1:
        parts = parts[:-1]
        # Never leave a dangling single-character subtag.
        while len(parts) > 1 and len(parts[-1]) == 1:
            parts = parts[:-1]
        candidate = "-".join(parts)
        if candidate and candidate not in out:
            out.append(candidate)
    return out


def extensions_of(tag: str, available: list[str]) -> list[str]:
    """
    Available tags that are more specific forms of `tag`, shortest first.

    The other direction from `truncations`, and RFC 4647 calls it basic
    filtering (§3.3.1): a subscriber asking for `yo` should accept `yo-NG`,
    because `yo-NG` is Yoruba. Without this, a producer that declares its
    languages with regions and a subscriber that asks for them without regions
    agree on nothing, and the user hears English for no reason either side
    could have predicted.

    Matched on subtag boundaries, so `yo` does not match `yoruba-x` and `he`
    does not match `heb`. A prefix match on the raw string would.
    """
    canonical = normalise_tag(tag)
    if not canonical:
        return []
    prefix = canonical + "-"
    matches = [
        normalise_tag(candidate) for candidate in available
        if normalise_tag(candidate).startswith(prefix)
    ]
    return sorted(set(matches), key=lambda value: (len(value), value))


def resolve_chain(
    preferred: list[str],
    available: list[str],
    *,
    final_fallback: str | None = None,
) -> FallbackChain:
    """
    Build the chain to try, from what a subscriber wants and a producer has.

    `preferred` is in the subscriber's order of preference, most wanted first.
    `available` is what the producer can actually produce. `final_fallback` is
    appended last if it is available and not already in the chain; a producer
    that has English and nothing else in common with the subscriber is better
    than silence.

    The result contains only languages in `available`, so every entry is one
    the producer can honour. A chain containing something the producer cannot
    produce is a chain that ends in silence at the moment it is used.
    """
    available_normalised = {normalise_tag(tag): tag for tag in available if tag}
    chain: list[str] = []
    notes: list[str] = []

    if not available_normalised:
        return FallbackChain((), ("the producer declared no languages",))

    for wanted in preferred:
        if not wanted:
            continue
        canonical = normalise_tag(wanted)
        matched = False

        # Lookup first: the tag itself, then shorter forms of it. More
        # specific is better, and a subscriber that asked for yo-NG prefers
        # yo-NG to yo.
        for candidate in truncations(wanted):
            if candidate in available_normalised and candidate not in chain:
                chain.append(candidate)
                matched = True
                if candidate != canonical:
                    notes.append(
                        f"{canonical} is not available; using {candidate}, "
                        "which is the same language without the regional "
                        "subtag"
                    )
                break
            if candidate in chain:
                matched = True
                break

        # Then filtering: a more specific form of what was asked for. A
        # subscriber asking for yo should accept yo-NG.
        if not matched:
            for candidate in extensions_of(canonical, list(available_normalised)):
                if candidate not in chain:
                    chain.append(candidate)
                    matched = True
                    notes.append(
                        f"{canonical} is not available on its own; using "
                        f"{candidate}, which is a regional variant of it"
                    )
                    break

        if not matched:
            # A subscriber asking for a language nobody has is a subscriber
            # whose user hears something else, and the reason should be
            # findable rather than inferred.
            notes.append(f"{canonical} is not available from this producer")

    if final_fallback:
        canonical = normalise_tag(final_fallback)
        options = [
            *truncations(canonical),
            *extensions_of(canonical, list(available_normalised)),
        ]
        for candidate in options:
            if candidate in available_normalised:
                if candidate not in chain:
                    chain.append(candidate)
                    notes.append(f"{candidate} appended as the final fallback")
                break

    if not chain:
        notes.append(
            "nothing the subscriber asked for is available and no final "
            "fallback matched, so there is no language to use"
        )

    return FallbackChain(tuple(chain), tuple(notes))


def chain_from_event(
    event: dict,
    preferred: list[str],
    *,
    final_fallback: str | None = "en",
) -> FallbackChain:
    """
    Build a chain from an event's own localization hints.

    A producer that sets `available_languages` has said what it can produce,
    which is better evidence than anything a subscriber can infer. A producer
    that sets `fallback_chain` has gone further and said what order to try
    them in, and that order is honoured ahead of the subscriber's preference
    only where the subscriber expressed none: the user's preference is the
    user's, and a producer does not get to override it.

    With no hints at all, the event's own `primary_language` is the one thing
    known to exist.
    """
    hints = event.get("localization_hints")
    if not isinstance(hints, dict):
        hints = {}

    available = hints.get("available_languages")
    if not isinstance(available, list) or not available:
        primary = hints.get("primary_language") or event.get("language")
        available = [primary] if isinstance(primary, str) and primary else []

    producer_chain = hints.get("fallback_chain")
    if not preferred and isinstance(producer_chain, list) and producer_chain:
        return resolve_chain(
            [t for t in producer_chain if isinstance(t, str)],
            [t for t in available if isinstance(t, str)],
            final_fallback=final_fallback,
        )

    return resolve_chain(
        list(preferred),
        [t for t in available if isinstance(t, str)],
        final_fallback=final_fallback,
    )
