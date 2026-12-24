#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import get_settings
from app.persistence.db import utc_now_iso

DEFAULT_MODEL = "local-heuristic-v1"
TABLE_NAME = "llm_agent_configs"
REQUIRED_COLUMNS = {
    "agent_code",
    "primary_model",
    "fallback_models_json",
    "temperature",
    "max_tokens",
    "ab_enabled",
    "ab_variant_model",
    "ab_traffic_ratio",
    "prompt_code",
    "updated_at",
}


def _open_existing_database(db_path: str | Path) -> tuple[sqlite3.Connection, Path]:
    resolved = Path(db_path).expanduser().resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"SQLite database does not exist: {resolved}")
    connection = sqlite3.connect(resolved.as_uri() + "?mode=rw", timeout=30.0, uri=True)
    connection.row_factory = sqlite3.Row
    return connection, resolved


def _read_configs(connection: sqlite3.Connection) -> list[dict[str, Any]]:
    table = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (TABLE_NAME,),
    ).fetchone()
    if table is None:
        raise ValueError(f"SQLite database has no {TABLE_NAME} table")
    columns = {row[1] for row in connection.execute(f"PRAGMA table_info({TABLE_NAME})")}
    missing = REQUIRED_COLUMNS - columns
    if missing:
        raise ValueError(f"{TABLE_NAME} is missing columns: {', '.join(sorted(missing))}")
    rows = connection.execute(f"SELECT * FROM {TABLE_NAME} ORDER BY agent_code").fetchall()
    return [dict(row) for row in rows]


def _is_initial_config(row: dict[str, Any]) -> bool:
    try:
        fallbacks = json.loads(row["fallback_models_json"])
    except (TypeError, json.JSONDecodeError):
        return False
    return (
        row["primary_model"] == DEFAULT_MODEL
        and fallbacks == [DEFAULT_MODEL]
        and float(row["temperature"]) == 0.2
        and int(row["max_tokens"]) == 2048
        and int(row["ab_enabled"]) == 0
        and row["ab_variant_model"] == ""
        and float(row["ab_traffic_ratio"]) == 0.0
        and row["prompt_code"] == f"{row['agent_code']}_default"
    )


def _validate_applied_changes(
    before: list[dict[str, Any]],
    after: list[dict[str, Any]],
    target_model: str,
    initial_agents: set[str],
) -> None:
    before_by_agent = {row["agent_code"]: row for row in before}
    after_by_agent = {row["agent_code"]: row for row in after}
    if before_by_agent.keys() != after_by_agent.keys():
        raise RuntimeError("Validation failed: agent configuration entries changed")
    for agent_code, old_row in before_by_agent.items():
        new_row = after_by_agent[agent_code]
        if agent_code not in initial_agents:
            if new_row != old_row:
                raise RuntimeError(f"Validation failed: custom configuration changed for {agent_code}")
            continue
        if new_row["primary_model"] != target_model:
            raise RuntimeError(f"Validation failed: default model was not updated for {agent_code}")
        for field in old_row:
            if field not in {"primary_model", "updated_at"} and new_row[field] != old_row[field]:
                raise RuntimeError(f"Validation failed: {field} changed for {agent_code}")


def sync_default_model(
    db_path: str | Path,
    target_model: str,
    apply: bool = False,
) -> dict[str, Any]:
    target_model = target_model.strip()
    if not target_model:
        raise ValueError("settings.llm_default_model must not be empty")

    connection, resolved = _open_existing_database(db_path)
    try:
        if apply:
            connection.execute("BEGIN IMMEDIATE")
        else:
            connection.execute("PRAGMA query_only = ON")
        before = _read_configs(connection)
        initial = [
            row
            for row in before
            if target_model != DEFAULT_MODEL and _is_initial_config(row)
        ]
        initial_agents = {row["agent_code"] for row in initial}

        if apply:
            updated_at = utc_now_iso()
            for row in initial:
                cursor = connection.execute(
                    f"""
                    UPDATE {TABLE_NAME}
                    SET primary_model = ?, updated_at = ?
                    WHERE agent_code = ? AND primary_model = ?
                    """,
                    (target_model, updated_at, row["agent_code"], DEFAULT_MODEL),
                )
                if cursor.rowcount != 1:
                    raise RuntimeError(f"Configuration changed during sync for {row['agent_code']}")
            _validate_applied_changes(before, _read_configs(connection), target_model, initial_agents)
            connection.commit()

        return {
            "db_path": str(resolved),
            "target_model": target_model,
            "dry_run": not apply,
            "matched": len(initial),
            "updated": len(initial) if apply else 0,
            "agents": sorted(initial_agents),
        }
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Replace untouched local-heuristic-v1 primary models with settings.llm_default_model."
    )
    parser.add_argument("--db", type=Path, help="Existing SQLite DB path (default: settings.resolved_db_path)")
    parser.add_argument("--apply", action="store_true", help="Write changes; without this flag only preview them")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = get_settings()
    try:
        result = sync_default_model(
            args.db or settings.resolved_db_path,
            settings.llm_default_model,
            apply=args.apply,
        )
    except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
        parser.exit(2, f"error: {exc}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
