from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from app.persistence import pgvector_store
from app.persistence.pgvector_store import PgVectorStore


class FakeCursor:
    def __init__(self) -> None:
        self.sql = ""
        self.params: tuple[Any, ...] = ()
        self.description: list[Any] = []

    def __enter__(self) -> FakeCursor:
        return self

    def __exit__(self, *args: Any) -> None:
        pass

    def execute(self, sql: str, params: tuple[Any, ...]) -> None:
        self.sql = sql
        self.params = params

    def fetchall(self) -> list[tuple[Any, ...]]:
        return []


class FakeConnection:
    def __init__(self, cursor: FakeCursor) -> None:
        self.fake_cursor = cursor

    def __enter__(self) -> FakeConnection:
        return self

    def __exit__(self, *args: Any) -> None:
        pass

    def cursor(self) -> FakeCursor:
        return self.fake_cursor


def capture_search(
    monkeypatch: pytest.MonkeyPatch,
    query: str,
    require_lexical_match: bool = True,
) -> FakeCursor:
    cursor = FakeCursor()
    connection = FakeConnection(cursor)
    monkeypatch.setattr(
        pgvector_store,
        "psycopg",
        SimpleNamespace(connect=lambda *args, **kwargs: connection),
    )
    store = PgVectorStore("postgresql://unused", require_lexical_match=require_lexical_match)
    store.hybrid_search("collection", query, [0.0] * 128)
    return cursor


def test_local_hash_requires_lexical_match_and_supports_chinese(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cursor = capture_search(monkeypatch, "purple otter 部署")

    assert "WHERE lexical_score > 0" in cursor.sql
    assert "websearch_to_tsquery('english', %s)" in cursor.sql
    assert cursor.sql.index("WHERE lexical_score > 0") < cursor.sql.index("FROM ranked")
    assert cursor.params[3] == "purple otter 部署"
    assert cursor.params[6] == ["%部署%"]


def test_dense_embeddings_keep_semantic_only_recall(monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = capture_search(monkeypatch, "purple otter", require_lexical_match=False)

    assert "WHERE lexical_score > 0" not in cursor.sql
    assert "websearch_to_tsquery('simple', %s)" in cursor.sql
    assert cursor.params[3] == "purple otter"
    assert cursor.params[6] == []


def test_local_questions_allow_partial_terms_without_widening_quoted_searches(monkeypatch):
    cursor = capture_search(monkeypatch, "How does AccessGate check permissions 支付规范")
    assert cursor.params[6] == ["%支付规范%", "%支付%", "%付规%", "%规范%"]
    assert cursor.params[7] == "how OR does OR accessgate OR check OR permissions"
    assert "accessgate" not in cursor.sql
    for query in ("purple otter", '"purple otter deployment procedure"', "purple otter deployment -procedure"):
        assert capture_search(monkeypatch, query).params[7] == 5
    patterns, partial = pgvector_store._lexical_candidates("支付审批" * 80 + " ".join(f"word{i}" for i in range(120)))
    assert len(patterns) <= 32
    assert len(partial.split(" OR ")) == 32
