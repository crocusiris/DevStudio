from __future__ import annotations

ALLOWED_PERMISSIONS = ("safe", "project-read", "llm", "workflow-write", "network", "filesystem")

_RISK_WEIGHTS = {
    "safe": 1,
    "project-read": 2,
    "llm": 2,
    "workflow-write": 3,
    "network": 3,
    "filesystem": 4,
}
_RISK_LEVELS = {1: "low", 2: "medium", 3: "high", 4: "critical"}


def compute_risk_level(permissions: list[str]) -> str:
    weight = max((_RISK_WEIGHTS.get(permission, 3) for permission in permissions), default=1)
    return _RISK_LEVELS[weight]


def validate_permissions(permissions: list[str]) -> tuple[bool, list[str]]:
    if not isinstance(permissions, list):
        return False, ["permissions must be a list"]
    errors = [
        f"Unsupported permission '{permission}'. Allowed permissions: {', '.join(ALLOWED_PERMISSIONS)}"
        for permission in permissions
        if not isinstance(permission, str) or permission not in ALLOWED_PERMISSIONS
    ]
    return not errors, errors
