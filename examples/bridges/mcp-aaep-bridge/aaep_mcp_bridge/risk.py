# Copyright (c) 2026 Abdulrafiu Izuafa and AAEP contributors
# SPDX-License-Identifier: MIT
"""
risk.py: risk classification for MCP tools.

Decides whether a given MCP tool invocation requires an
`agent.awaiting.confirmation` event before proceeding. The default heuristic
matches python-minimal's classify_risk, including its fail-closed treatment of
tools that match nothing. User overrides via RiskConfig let operators tune the
policy without modifying code.

An MCP server advertises its own tool list, so the bridge routinely sees tool
names it was never configured for. Those are unclassified, and unclassified
tools are treated as high risk and irreversible so the confirmation protocol
applies to them.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal


logger = logging.getLogger(__name__)


# Tool name substrings that imply high-risk irreversible action.
# Matches python-minimal's classify_risk heuristic for consistency.
_HIGH_RISK_PATTERNS = (
    "send_", "delete_", "transfer_", "write_",
    "execute_", "publish_", "make_payment", "purchase",
    "create_", "remove_", "drop_",  # MCP-flavored variations
)


RiskLevel = Literal["low", "medium", "high"]

# What an unclassified MCP tool is treated as. See the module docstring.
UNCLASSIFIED_RISK_LEVEL: RiskLevel = "high"
UNCLASSIFIED_IRREVERSIBLE = True


@dataclass(frozen=True)
class RiskAssessment:
    """Outcome of risk classification for one tool."""

    risk_level: RiskLevel
    irreversible: bool

    @property
    def requires_confirmation(self) -> bool:
        """True if this assessment requires an awaiting.confirmation event."""
        return self.irreversible or self.risk_level == "high"


@dataclass
class RiskConfig:
    """User-configurable risk policy. Empty config falls back to heuristics."""

    tool_overrides: dict[str, RiskAssessment] = field(default_factory=dict)
    default: RiskAssessment | None = None
    allow_unclassified: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RiskConfig":
        """
        Build a RiskConfig from parsed JSON.

        An override entry that omits risk_level or irreversible is an entry
        whose author named a tool without saying what it does, so the missing
        field fills in from the fail-closed value rather than from "low" and
        False. The same applies to the `default` block.

        Set `"allow_unclassified": true` in the config to restore the old
        permissive behaviour for tools that match nothing.
        """
        overrides_raw = data.get("tool_overrides", {})
        overrides = {
            name: RiskAssessment(
                risk_level=v.get("risk_level", UNCLASSIFIED_RISK_LEVEL),
                irreversible=bool(v.get("irreversible", UNCLASSIFIED_IRREVERSIBLE)),
            )
            for name, v in overrides_raw.items()
        }
        default_raw = data.get("default")
        default = None
        if isinstance(default_raw, dict):
            default = RiskAssessment(
                risk_level=default_raw.get("risk_level", UNCLASSIFIED_RISK_LEVEL),
                irreversible=bool(
                    default_raw.get("irreversible", UNCLASSIFIED_IRREVERSIBLE)
                ),
            )
        return cls(
            tool_overrides=overrides,
            default=default,
            allow_unclassified=bool(data.get("allow_unclassified", False)),
        )

    @classmethod
    def from_file(cls, path: str | Path) -> "RiskConfig":
        """Load risk config from a JSON file. Raises FileNotFoundError if missing."""
        text = Path(path).read_text(encoding="utf-8")
        return cls.from_dict(json.loads(text))

    def classify(self, tool_name: str) -> RiskAssessment:
        """Determine risk for one tool, with override precedence."""
        # 1. Explicit override wins
        if tool_name in self.tool_overrides:
            return self.tool_overrides[tool_name]
        # 2. Default if set
        if self.default is not None:
            # But still apply heuristic for known-dangerous names
            if _matches_high_risk(tool_name):
                return RiskAssessment(risk_level="high", irreversible=True)
            return self.default
        # 3. Pure heuristic, then fail closed
        if _matches_high_risk(tool_name):
            return RiskAssessment(risk_level="high", irreversible=True)
        if self.allow_unclassified:
            logger.warning(
                "MCP tool %r has no risk classification and allow_unclassified is "
                "set, so it is being treated as low risk and reversible. The AAEP "
                "confirmation safeguard will not apply to this call.",
                tool_name,
            )
            return RiskAssessment(risk_level="low", irreversible=False)
        logger.warning(
            "MCP tool %r has no risk classification, so it is being treated as high "
            "risk and irreversible and will require confirmation. Add a "
            "tool_overrides entry to give it an accurate risk level.",
            tool_name,
        )
        return RiskAssessment(
            risk_level=UNCLASSIFIED_RISK_LEVEL,
            irreversible=UNCLASSIFIED_IRREVERSIBLE,
        )


def _matches_high_risk(tool_name: str) -> bool:
    lower = tool_name.lower()
    return any(p in lower for p in _HIGH_RISK_PATTERNS)
