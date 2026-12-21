# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Risk classification tests for the medical/HIPAA extension.

An unmatched clinical tool is treated as high risk and irreversible. In a
clinical setting an unclassified tool is as likely to be an order that cannot
be recalled as a lookup that can, so the default must not assume the latter.
"""

from __future__ import annotations

from aaep_ext_medical_hipaa.risk_classification import classify_medical_risk


class TestUnclassifiedToolsFailClosed:

    def test_unmatched_tool_is_high_risk_and_irreversible(self):
        assessment = classify_medical_risk("administer_unknown_protocol", table={})

        assert assessment.risk_level == "high"
        assert assessment.irreversible is True
        assert assessment.requires_confirmation is True

    def test_unmatched_tool_rationale_says_it_was_not_matched(self):
        assessment = classify_medical_risk("administer_unknown_protocol", table={})
        assert "irreversible" in assessment.rationale

    def test_opt_out_is_explicit(self):
        assessment = classify_medical_risk(
            "administer_unknown_protocol", table={}, default_irreversible=False
        )
        assert assessment.risk_level == "high"
        assert assessment.irreversible is False

    def test_matched_tool_uses_the_table(self):
        table = {
            "read_patient_chart": {
                "risk_level": "low",
                "irreversible": False,
                "rationale": "Read only",
            }
        }
        assessment = classify_medical_risk("read_patient_chart", table=table)

        assert assessment.risk_level == "low"
        assert assessment.irreversible is False
        assert assessment.requires_confirmation is False

    def test_prefix_match_uses_the_table(self):
        table = {
            "prescribe_medication": {
                "risk_level": "high",
                "irreversible": True,
                "rationale": "Dispensed on submission",
            }
        }
        assessment = classify_medical_risk("prescribe_medication_v2", table=table)

        assert assessment.risk_level == "high"
        assert assessment.irreversible is True
        assert assessment.matched_category == "prescribe_medication"
