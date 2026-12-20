#!/usr/bin/env python3
"""Example external code skill: detect common SQL/secret anti-patterns in a diff snippet."""

from __future__ import annotations

import json
import os
import re
import sys


def main() -> None:
    raw = os.environ.get("DEVSTUDIO_SKILL_INPUT") or sys.stdin.read() or "{}"
    payload = json.loads(raw)
    text = str(payload.get("diff", ""))

    alerts: list[dict[str, str]] = []
    if re.search(r"SELECT\s+.*\{.*\}|f['\"]SELECT", text, re.IGNORECASE):
        alerts.append({"rule": "SQL_INTERPOLATION", "severity": "high"})
    if re.search(r"(api_key|secret|password)\s*=\s*['\"][^'\"]{8,}['\"]", text, re.IGNORECASE):
        alerts.append({"rule": "HARDCODED_SECRET", "severity": "critical"})

    result = {
        "alert_count": len(alerts),
        "passed": len(alerts) == 0,
        "alerts": alerts,
    }
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
