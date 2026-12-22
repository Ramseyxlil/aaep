# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Tests for the optional conformance dimensions.

Added in 1.1.0, Chapter 9 §9.7. What these cover most carefully is the
distinction between failing a dimension and not exercising it. An
implementation serving one language has not failed the multilingual
dimension, and reporting that as a failure would push implementers towards
claiming a dimension they have no use for, which makes the label mean nothing.
"""

import pytest

from aaep_conformance.dimensions import (
    DIMENSIONS,
    MEDICAL_PROFILE,
    MULTILINGUAL,
    check_dimensions,
    check_medical_profile,
    check_multilingual,
    format_claim,
)
from aaep_conformance.reporter import Severity

MRN = "MRN12345678"


def event(**fields):
    base = {
        "@context": "https://aaep-protocol.org/context/v1",
        "aaep_version": "1.1.0",
        "type": "aaep:agent.session.started",
        "event_id": "evt_8a3f5b22c91e4d7a",
        "session_id": "sess_2c91a7b4d23f1e88",
        "timestamp": "2026-12-22T14:22:11.342Z",
        "producer": {"agent_id": "test-agent", "agent_version": "1.1.0"},
        "urgency": "normal",
        "summary_normal": "Something happened.",
    }
    base.update(fields)
    return base


def yoruba(**fields):
    return event(
        summary_normal="Bẹ̀rẹ̀ sí í ṣiṣẹ́.",
        pace_wpm=130,
        localization_hints={
            "primary_language": "yo-NG",
            "text_direction": "ltr",
            "available_languages": ["yo-NG", "en"],
        },
        **fields,
    )


def medical(**fields):
    base = event(
        type="aaep:agent.tool.invoked",
        tool="order_medication",
        tool_call_id="call_1",
        risk_level="high",
        irreversible=True,
        args_summary="drug=warfarin",
        summary_normal="Ordering medication.",
        extensions={
            "aaep-ext-medical-hipaa": {
                "audit_metadata": {
                    "purpose_of_use": "treatment",
                    "user_role": "physician",
                    "patient_identifier_hash": "sha256:" + "a" * 64,
                },
            },
        },
    )
    base.update(fields)
    return base


class TestTheDimensionsThemselves:

    def test_two_are_published(self):
        assert DIMENSIONS == (MULTILINGUAL, MEDICAL_PROFILE)

    def test_both_are_run_together(self):
        results = check_dimensions([event()])
        assert [r.dimension for r in results] == list(DIMENSIONS)


class TestNotApplicableIsNotFailing:
    """
    The distinction that matters. An implementation that does not use a
    dimension has not failed it.
    """

    def test_an_english_only_stream_does_not_exercise_multilingual(self):
        result = check_multilingual([event()])
        assert result.not_applicable
        assert not result.claimed
        assert not result.failures

    def test_the_reason_says_it_is_not_a_failure(self):
        result = check_multilingual([event()])
        assert "not a failure" in result.reason

    def test_a_stream_with_no_medical_extension_does_not_exercise_it(self):
        result = check_medical_profile([event()])
        assert result.not_applicable
        assert not result.claimed

    def test_an_empty_stream_exercises_neither(self):
        for result in check_dimensions([]):
            assert result.not_applicable

    def test_a_not_applicable_dimension_is_not_in_a_claim(self):
        # Chapter 9 §9.7.2: claiming a dimension that reported not applicable
        # would make the label mean nothing.
        assert format_claim(2, check_dimensions([event()])) == "Level 2"


class TestTheMultilingualDimension:

    def test_a_properly_declared_yoruba_stream_claims_it(self):
        result = check_multilingual([yoruba()])
        assert result.claimed
        assert not result.failures

    def test_text_with_no_declared_language_fails(self):
        # A subscriber cannot select a voice for text whose language it was
        # not told.
        bad = event(summary_normal="Bẹ̀rẹ̀ sí í ṣiṣẹ́.")
        # Declared on a second event, so the stream is exercised at all.
        result = check_multilingual([bad, yoruba()])
        failed = {r.test_id for r in result.failures}
        assert "DIM-ML-001" in failed
        assert not result.claimed

    def test_a_non_english_event_with_no_direction_fails(self):
        bad = event(
            summary_normal="x",
            localization_hints={"primary_language": "yo"},
        )
        result = check_multilingual([bad])
        assert "DIM-ML-002" in {r.test_id for r in result.failures}

    def test_the_direction_failure_explains_the_default(self):
        bad = event(summary_normal="x",
                    localization_hints={"primary_language": "ar"})
        result = check_multilingual([bad])
        message = next(
            r.message for r in result.failures if r.test_id == "DIM-ML-002"
        )
        assert "default is ltr" in message

    @pytest.mark.parametrize("language", ["ar", "he", "fa", "ur", "yi"])
    def test_a_right_to_left_language_declared_as_ltr_fails(self, language):
        # The one combination that is always wrong: the text renders in the
        # wrong order and a screen reader reads it in the wrong order.
        bad = event(
            summary_normal="x",
            localization_hints={
                "primary_language": language, "text_direction": "ltr",
            },
        )
        result = check_multilingual([bad])
        assert "DIM-ML-003" in {r.test_id for r in result.failures}

    def test_a_right_to_left_language_declared_as_rtl_passes_that_check(self):
        good = event(
            summary_normal="x",
            localization_hints={
                "primary_language": "ar", "text_direction": "rtl",
                "available_languages": ["ar", "en"],
            },
        )
        result = check_multilingual([good])
        assert "DIM-ML-003" not in {r.test_id for r in result.failures}

    def test_auto_is_not_treated_as_wrong(self):
        # `auto` defers to the Unicode algorithm, which is a legitimate answer
        # and is often the right one.
        good = event(
            summary_normal="x",
            localization_hints={
                "primary_language": "ar", "text_direction": "auto",
                "available_languages": ["ar"],
            },
        )
        assert "DIM-ML-003" not in {
            r.test_id for r in check_multilingual([good]).failures
        }

    def test_missing_available_languages_is_a_warning_not_a_failure(self):
        # Worth reporting, because without it the negotiation in Chapter 11
        # §11.2 cannot happen. Not worth blocking the claim over.
        bad = event(
            summary_normal="x",
            localization_hints={
                "primary_language": "yo", "text_direction": "ltr",
            },
        )
        result = check_multilingual([bad])
        warning = next(r for r in result.results if r.test_id == "DIM-ML-004")
        assert warning.severity == Severity.WARNING
        assert result.claimed

    def test_a_tonal_language_without_a_pace_hint_is_a_warning(self):
        bad = event(
            summary_normal="Bẹ̀rẹ̀.",
            localization_hints={
                "primary_language": "yo", "text_direction": "ltr",
                "available_languages": ["yo"],
            },
        )
        result = check_multilingual([bad])
        warning = next(r for r in result.results if r.test_id == "DIM-ML-005")
        assert warning.severity == Severity.WARNING
        assert "tones together" in warning.message

    def test_a_non_tonal_language_is_not_asked_for_a_pace_hint(self):
        good = event(
            summary_normal="x",
            localization_hints={
                "primary_language": "ha", "text_direction": "ltr",
                "available_languages": ["ha"],
            },
        )
        result = check_multilingual([good])
        assert "DIM-ML-005" not in {r.test_id for r in result.results}

    def test_the_language_field_is_read_when_there_are_no_hints(self):
        # The pre-1.1.0 shape. A producer using it is still exercising the
        # dimension and should be told what is missing, not ignored.
        result = check_multilingual([event(summary_normal="x", language="yo")])
        assert not result.not_applicable

    def test_the_claim_says_what_it_does_not_cover(self):
        result = check_multilingual([yoruba()])
        assert "translations are" in result.reason


class TestTheMedicalDimension:

    def test_a_properly_formed_medical_stream_claims_it(self):
        result = check_medical_profile([medical()])
        assert result.claimed, [f.message for f in result.failures]

    def test_an_identifier_in_the_text_fails(self):
        bad = medical(summary_normal=f"Ordering warfarin for {MRN}")
        result = check_medical_profile([bad])
        assert "DIM-MED-001" in {r.test_id for r in result.failures}
        assert not result.claimed

    def test_an_identifier_in_the_args_summary_fails(self):
        bad = medical(args_summary=f"patient={MRN}")
        result = check_medical_profile([bad])
        assert "DIM-MED-001" in {r.test_id for r in result.failures}

    def test_the_failure_says_which_detector_ran(self):
        # A weaker check reported as a pass would let an implementation claim
        # the dimension on the strength of a check that was not looking.
        result = check_medical_profile([medical()])
        passed = next(r for r in result.results if r.test_id == "DIM-MED-001")
        assert "pattern list" in passed.message or "built-in" in passed.message

    def test_a_missing_audit_block_fails(self):
        bad = medical(extensions={"aaep-ext-medical-hipaa": {}})
        result = check_medical_profile([bad])
        assert "DIM-MED-002" in {r.test_id for r in result.failures}

    def test_the_audit_failure_cites_the_regulation(self):
        bad = medical(extensions={"aaep-ext-medical-hipaa": {}})
        result = check_medical_profile([bad])
        message = next(
            r.message for r in result.failures if r.test_id == "DIM-MED-002"
        )
        assert "164.312(b)" in message

    def test_audit_metadata_with_no_purpose_fails(self):
        bad = medical(extensions={
            "aaep-ext-medical-hipaa": {"audit_metadata": {"user_role": "x"}},
        })
        result = check_medical_profile([bad])
        assert "DIM-MED-003" in {r.test_id for r in result.failures}

    def test_an_unhashed_patient_identifier_fails(self):
        bad = medical(extensions={
            "aaep-ext-medical-hipaa": {
                "audit_metadata": {
                    "purpose_of_use": "treatment",
                    "patient_identifier": MRN,
                },
            },
        })
        result = check_medical_profile([bad])
        assert "DIM-MED-004" in {r.test_id for r in result.failures}

    def test_the_hash_failure_says_why_a_log_is_different(self):
        bad = medical(extensions={
            "aaep-ext-medical-hipaa": {
                "audit_metadata": {
                    "purpose_of_use": "treatment",
                    "patient_identifier": MRN,
                },
            },
        })
        result = check_medical_profile([bad])
        message = next(
            r.message for r in result.failures if r.test_id == "DIM-MED-004"
        )
        assert "years" in message

    def test_uniformly_low_risk_clinical_calls_warn(self):
        bland = medical(risk_level="low", irreversible=False)
        result = check_medical_profile([bland])
        warning = next(r for r in result.results if r.test_id == "DIM-MED-005")
        assert warning.severity == Severity.WARNING
        assert result.claimed

    def test_the_claim_is_not_a_compliance_statement(self):
        result = check_medical_profile([medical()])
        assert "not a statement about HIPAA compliance" in result.reason

    def test_a_malformed_extension_block_does_not_crash_the_check(self):
        bad = medical(extensions={"aaep-ext-medical-hipaa": "yes"})
        result = check_medical_profile([bad])
        assert isinstance(result.claimed, bool)


class TestTheClaim:

    def test_a_level_with_no_dimensions_is_just_the_level(self):
        assert format_claim(2, []) == "Level 2"

    def test_a_claimed_dimension_follows_the_level(self):
        # Chapter 9 §9.7: dimensions are listed after the level, not folded
        # into it, because they are not a higher level.
        claim = format_claim(2, check_dimensions([yoruba()]))
        assert claim == "Level 2, multilingual"

    def test_two_dimensions_are_listed_in_order(self):
        # The medical event declares English explicitly. Without that, the
        # multilingual dimension correctly fails it for carrying text with no
        # declared language, which is the check working rather than a problem
        # with this test's subject.
        english_medical = medical(
            localization_hints={
                "primary_language": "en", "text_direction": "ltr",
            },
        )
        results = check_dimensions([yoruba(), english_medical])
        claim = format_claim(3, results)
        assert claim == "Level 3, medical-profile, multilingual"

    def test_a_failed_dimension_is_not_claimed(self):
        bad = event(
            summary_normal="x",
            localization_hints={"primary_language": "ar", "text_direction": "ltr"},
        )
        assert format_claim(2, check_dimensions([bad])) == "Level 2"


class TestTheResultSerialises:

    def test_it_round_trips_to_a_dict(self):
        result = check_multilingual([yoruba()])
        data = result.to_dict()
        assert data["dimension"] == MULTILINGUAL
        assert data["claimed"] is True
        assert data["checks_run"] == len(result.results)
        assert data["checks_failed"] == 0

    def test_a_not_applicable_result_says_so_in_the_dict(self):
        data = check_multilingual([event()]).to_dict()
        assert data["not_applicable"] is True
        assert data["checks_run"] == 0
