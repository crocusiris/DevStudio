from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class PolicyDecision:
    allowed: bool = True
    requires_approval: bool = False
    reasons: list[str] = field(default_factory=list)
    risk_level: str = "low"

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "requires_approval": self.requires_approval,
            "reasons": self.reasons,
            "risk_level": self.risk_level,
        }


class PolicyEngine:
    """Evaluates runtime governance rules for multi-agent workflows, PR risk gates, and node actions."""

    def evaluate_gate(
        self,
        workflow_type: str,
        require_approval_flag: bool,
        findings: list[dict[str, Any]] | None = None,
        risk_score: float = 0.0,
    ) -> PolicyDecision:
        reasons: list[str] = []
        requires_approval = False
        risk_level = "low"

        high_findings = [
            f for f in (findings or []) if str(f.get("severity", "")).lower() in {"high", "critical"}
        ]
        if high_findings:
            risk_level = "high"
            reasons.append(f"Detected {len(high_findings)} high/critical risk finding(s).")
        elif risk_score >= 0.7:
            risk_level = "high"
            reasons.append(f"Aggregate risk score ({risk_score:.2f}) exceeded 0.70 threshold.")
        elif risk_score >= 0.4:
            risk_level = "medium"

        if require_approval_flag:
            requires_approval = True
            reasons.append("Explicit human approval gate enabled for this run.")
        elif workflow_type == "pr_review" and any(
            str(f.get("severity", "")).lower() == "critical" for f in (findings or [])
        ):
            requires_approval = True
            reasons.append("Critical PR change risk automatically triggers human approval gate.")

        return PolicyDecision(
            allowed=True,
            requires_approval=requires_approval,
            reasons=reasons,
            risk_level=risk_level,
        )
