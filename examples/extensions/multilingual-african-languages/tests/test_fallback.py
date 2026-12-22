# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for fallback chains.

Added in 1.1.0. The case that mattered: a subscriber asking for `yo-NG` used
to match nothing, because the preference was compared to the translation keys
exactly and those are `yo`. The user got English because they had been
specific about their country.
"""

import pytest

from aaep_ext_african_languages.fallback import (
    FallbackChain,
    chain_from_event,
    extensions_of,
    normalise_tag,
    resolve_chain,
    truncations,
)


class TestNormalising:

    @pytest.mark.parametrize("given,expected", [
        ("yo", "yo"),
        ("YO", "yo"),
        ("yo-NG", "yo-NG"),
        ("yo-ng", "yo-NG"),
        ("YO-NG", "yo-NG"),
        ("yo_NG", "yo-NG"),
        ("yo-latn-ng", "yo-Latn-NG"),
        ("es-419", "es-419"),
        ("", ""),
    ])
    def test_tags_are_canonicalised(self, given, expected):
        assert normalise_tag(given) == expected

    def test_three_ways_of_writing_one_tag_agree(self):
        assert normalise_tag("yo_NG") == normalise_tag("YO-ng") == "yo-NG"


class TestTruncation:
    """RFC 4647 §3.4, the lookup fallback."""

    def test_a_tag_yields_itself_first(self):
        assert truncations("yo")[0] == "yo"

    def test_subtags_drop_from_the_right(self):
        assert truncations("yo-Latn-NG") == ["yo-Latn-NG", "yo-Latn", "yo"]

    def test_a_private_use_sequence_is_dropped_whole(self):
        # Dropping one subtag at a time would leave "yo-x", which is not a
        # well-formed tag.
        assert truncations("yo-x-private") == ["yo-x-private", "yo"]

    def test_an_empty_tag_yields_nothing(self):
        assert truncations("") == []


class TestFiltering:
    """RFC 4647 §3.3.1, the other direction."""

    def test_a_language_matches_its_regional_variants(self):
        assert extensions_of("yo", ["yo-NG", "en"]) == ["yo-NG"]

    def test_matches_are_on_subtag_boundaries(self):
        # A prefix match on the raw string would return "heb" for "he".
        assert extensions_of("he", ["heb", "he-IL"]) == ["he-IL"]
        assert extensions_of("yo", ["yoruba-x", "yo-NG"]) == ["yo-NG"]

    def test_the_least_specific_match_comes_first(self):
        assert extensions_of("yo", ["yo-Latn-NG", "yo-NG"]) == ["yo-NG", "yo-Latn-NG"]

    def test_the_tag_itself_is_not_an_extension_of_itself(self):
        assert "yo" not in extensions_of("yo", ["yo", "yo-NG"])


class TestResolvingAChain:

    def test_an_exact_match_is_used(self):
        chain = resolve_chain(["yo"], ["yo", "en"])
        assert list(chain) == ["yo"]

    def test_the_regional_variant_is_preferred_over_the_bare_language(self):
        chain = resolve_chain(["yo-NG"], ["yo-NG", "yo", "en"])
        assert chain.first == "yo-NG"

    def test_a_regional_request_falls_back_to_the_language(self):
        # The case that was broken. A subscriber being specific about their
        # country should not cost them their language.
        chain = resolve_chain(["yo-NG"], ["yo", "en"])
        assert chain.first == "yo"

    def test_a_language_request_accepts_a_regional_variant(self):
        chain = resolve_chain(["yo"], ["yo-NG", "en"])
        assert chain.first == "yo-NG"

    def test_preferences_are_tried_in_order(self):
        chain = resolve_chain(["ha", "yo"], ["yo", "ha", "en"])
        assert list(chain) == ["ha", "yo"]

    def test_an_unavailable_preference_is_skipped_not_fatal(self):
        chain = resolve_chain(["de", "yo"], ["yo", "en"])
        assert chain.first == "yo"

    def test_the_final_fallback_is_appended(self):
        chain = resolve_chain(["de"], ["yo", "en"], final_fallback="en")
        assert list(chain) == ["en"]

    def test_the_final_fallback_is_not_duplicated(self):
        chain = resolve_chain(["en"], ["yo", "en"], final_fallback="en")
        assert list(chain) == ["en"]

    def test_the_final_fallback_matches_a_regional_variant(self):
        chain = resolve_chain(["de"], ["yo-NG", "en-NG"], final_fallback="en")
        assert list(chain) == ["en-NG"]

    def test_every_entry_is_something_the_producer_has(self):
        # A chain containing something the producer cannot produce ends in
        # silence at the moment it is used.
        available = ["yo", "en"]
        chain = resolve_chain(["yo-NG", "de", "ha"], available, final_fallback="en")
        for language in chain:
            assert language in available

    def test_nothing_available_gives_an_empty_chain(self):
        chain = resolve_chain(["yo"], [])
        assert list(chain) == []
        assert "declared no languages" in " ".join(chain.notes)

    def test_nothing_matching_gives_an_empty_chain(self):
        chain = resolve_chain(["de"], ["yo"])
        assert list(chain) == []

    def test_no_preference_at_all_still_uses_the_final_fallback(self):
        chain = resolve_chain([], ["yo", "en"], final_fallback="en")
        assert list(chain) == ["en"]

    def test_an_empty_preference_entry_is_ignored(self):
        chain = resolve_chain(["", "yo"], ["yo"])
        assert list(chain) == ["yo"]

    def test_duplicate_preferences_appear_once(self):
        chain = resolve_chain(["yo", "yo"], ["yo", "en"])
        assert list(chain) == ["yo"]


class TestTheNotes:
    """
    An implementer debugging "why am I hearing English" needs something to
    read. These check that the reason is recorded, not just the result.
    """

    def test_a_truncation_is_explained(self):
        chain = resolve_chain(["yo-NG"], ["yo"])
        assert any("without the regional subtag" in n for n in chain.notes)

    def test_a_filtered_match_is_explained(self):
        chain = resolve_chain(["yo"], ["yo-NG"])
        assert any("regional variant" in n for n in chain.notes)

    def test_an_unavailable_language_is_named(self):
        chain = resolve_chain(["de"], ["yo"])
        assert any("de is not available" in n for n in chain.notes)

    def test_the_final_fallback_is_announced(self):
        chain = resolve_chain(["de"], ["en"], final_fallback="en")
        assert any("final fallback" in n for n in chain.notes)

    def test_an_empty_chain_says_why(self):
        chain = resolve_chain(["de"], ["yo"])
        assert any("no language to use" in n for n in chain.notes)


class TestTheChainItself:

    def test_it_iterates(self):
        assert list(resolve_chain(["yo"], ["yo", "en"])) == ["yo"]

    def test_it_has_a_length(self):
        assert len(resolve_chain(["yo", "ha"], ["yo", "ha"])) == 2

    def test_it_supports_membership(self):
        chain = resolve_chain(["yo"], ["yo", "en"])
        assert "yo" in chain
        assert "de" not in chain

    def test_first_is_none_for_an_empty_chain(self):
        assert FallbackChain(()).first is None


class TestChainFromAnEvent:

    @staticmethod
    def _event(**hints):
        return {
            "type": "aaep:agent.session.started",
            "localization_hints": hints,
        }

    def test_the_producers_available_languages_are_used(self):
        event = self._event(
            primary_language="yo-NG",
            available_languages=["yo-NG", "en-NG"],
        )
        chain = chain_from_event(event, ["yo"])
        assert chain.first == "yo-NG"

    def test_with_no_available_list_the_primary_language_is_all_there_is(self):
        event = self._event(primary_language="yo-NG")
        chain = chain_from_event(event, ["yo"])
        assert list(chain) == ["yo-NG"]

    def test_the_producers_chain_is_used_when_the_subscriber_says_nothing(self):
        event = self._event(
            primary_language="yo-NG",
            available_languages=["yo-NG", "en-NG"],
            fallback_chain=["en-NG", "yo-NG"],
        )
        assert chain_from_event(event, []).first == "en-NG"

    def test_the_subscribers_preference_beats_the_producers_chain(self):
        # The user's preference is the user's. A producer does not get to
        # override it by shipping a chain.
        event = self._event(
            primary_language="yo-NG",
            available_languages=["yo-NG", "en-NG"],
            fallback_chain=["en-NG", "yo-NG"],
        )
        assert chain_from_event(event, ["yo"]).first == "yo-NG"

    def test_an_event_with_no_hints_falls_back_to_the_language_field(self):
        event = {"type": "aaep:agent.session.started", "language": "yo"}
        assert chain_from_event(event, ["yo"]).first == "yo"

    def test_an_event_with_nothing_at_all_gives_an_empty_chain(self):
        assert list(chain_from_event({"type": "x"}, ["yo"])) == []

    def test_hints_that_are_not_an_object_are_ignored_not_fatal(self):
        event = {"type": "x", "localization_hints": "yo", "language": "yo"}
        assert chain_from_event(event, ["yo"]).first == "yo"

    def test_a_non_string_in_available_languages_is_ignored(self):
        event = self._event(
            primary_language="yo",
            available_languages=["yo", 42, None],
        )
        assert list(chain_from_event(event, ["yo"])) == ["yo"]
