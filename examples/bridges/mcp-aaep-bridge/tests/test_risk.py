# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
Risk classification tests for the MCP bridge.

An MCP server advertises its own tool list, so the bridge routinely sees tool
names it was never configured for. Those are unclassified, and the bridge must
not report them as low risk and reversible.
"""

from __future__ import annotations

import logging

from aaep_mcp_bridge.risk import (
    UNCLASSIFIED_IRREVERSIBLE,
    UNCLASSIFIED_RISK_LEVEL,
    RiskAssessment,
    RiskConfig,
)


class TestUnclassifiedToolsFailClosed:

    def test_unconfigured_tool_requires_confirmation(self, caplog):
        with caplog.at_level(logging.WARNING):
            assessment = RiskConfig().classify("frobnicate_widget")

        assert assessment.risk_level == UNCLASSIFIED_RISK_LEVEL == "high"
        assert assessment.irreversible is UNCLASSIFIED_IRREVERSIBLE is True
        assert assessment.requires_confirmation is True
        assert any("no risk classification" in r.message for r in caplog.records)

    def test_override_missing_both_fields_fails_closed(self):
        """Naming a tool without saying what it does is not a safety claim."""
        config = RiskConfig.from_dict({"tool_overrides": {"frobnicate_widget": {}}})
        assessment = config.classify("frobnicate_widget")

        assert assessment.risk_level == "high"
        assert assessment.irreversible is True
        assert assessment.requires_confirmation is True

    def test_override_missing_irreversible_fails_closed(self):
        config = RiskConfig.from_dict(
            {"tool_overrides": {"frobnicate_widget": {"risk_level": "medium"}}}
        )
        assessment = config.classify("frobnicate_widget")

        assert assessment.risk_level == "medium"
        assert assessment.irreversible is True
        assert assessment.requires_confirmation is True

    def test_default_block_missing_fields_fails_closed(self):
        config = RiskConfig.from_dict({"default": {}})
        assessment = config.classify("frobnicate_widget")

        assert assessment.risk_level == "high"
        assert assessment.irreversible is True

    def test_opt_out_restores_permissive_default(self, caplog):
        config = RiskConfig.from_dict({"allow_unclassified": True})
        with caplog.at_level(logging.WARNING):
            assessment = config.classify("frobnicate_widget")

        assert assessment.risk_level == "low"
        assert assessment.irreversible is False
        assert assessment.requires_confirmation is False
        assert any("allow_unclassified" in r.message for r in caplog.records)

    def test_explicit_low_override_is_respected(self):
        """An integrator who does classify a tool as safe is believed."""
        config = RiskConfig.from_dict(
            {
                "tool_overrides": {
                    "read_resource": {"risk_level": "low", "irreversible": False}
                }
            }
        )
        assessment = config.classify("read_resource")

        assert assessment.risk_level == "low"
        assert assessment.irreversible is False
        assert assessment.requires_confirmation is False


class TestHeuristicStillApplies:

    def test_known_dangerous_name_is_high_risk(self):
        assessment = RiskConfig().classify("delete_user_record")
        assert assessment.risk_level == "high"
        assert assessment.irreversible is True

    def test_heuristic_beats_a_permissive_default_block(self):
        """A configured default must not downgrade a known-dangerous name."""
        config = RiskConfig.from_dict(
            {"default": {"risk_level": "low", "irreversible": False}}
        )
        assessment = config.classify("delete_user_record")
        assert assessment.risk_level == "high"
        assert assessment.irreversible is True

    def test_requires_confirmation_tracks_both_fields(self):
        assert RiskAssessment("low", True).requires_confirmation is True
        assert RiskAssessment("high", False).requires_confirmation is True
        assert RiskAssessment("low", False).requires_confirmation is False
