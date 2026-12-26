from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.agents.code_reviewer import CodeReviewer
from app.agents.learning_coach import LearningCoach
from app.agents.memory_agent import MemoryService
from app.agents.project_analyzer import ProjectAnalyzer
from app.persistence.db import Database
from app.providers.llm import LLMProvider
from app.providers.rag import RagService


def test_memory_lifecycle_conflict_scope_and_90_day_decay(tmp_path: Path) -> None:
    db = Database(tmp_path / "mem.db")
    llm = LLMProvider(db=db)
    rag = RagService(db=db, llm_provider=llm)
    mem = MemoryService(db=db, llm_provider=llm, rag_service=rag)

    # 1. Extract candidates (1 stable rule + 1 preference)
    text = (
        "Architecture decision: All database mutations must go through parameterized queries.\n"
        "I prefer concise markdown bullet lists for PR summaries."
    )
    candidates = mem.extract_candidates(text=text, scope_type="project", scope_id="proj-alpha")
    assert len(candidates) == 2

    rule_cand = next(c for c in candidates if c["category"] in {"stable_rule", "architecture_decision"})
    pref_cand = next(c for c in candidates if c["category"] in {"preference", "convention"})

    # 2. Confirm both candidates
    rule_confirmed = mem.review_candidate(rule_cand["id"], action="confirm", reviewer="alice")["memory"]
    pref_confirmed = mem.review_candidate(pref_cand["id"], action="confirm", reviewer="alice")["memory"]
    assert rule_confirmed["lifecycle_policy"] == "permanent"
    assert rule_confirmed["review_due_at"] is None
    assert pref_confirmed["lifecycle_policy"] == "review_90d"
    assert pref_confirmed["review_due_at"] is not None

    # 3. Scope isolation: proj-beta must NOT see proj-alpha's memories
    assert len(mem.retrieve_active_memories("project", "proj-alpha", query="markdown")) == 2
    assert len(mem.retrieve_active_memories("project", "proj-beta", query="markdown")) == 0

    # 4. Conflict detection & superseding
    conflict_cands = mem.extract_candidates(
        text="I prefer detailed tables instead of concise markdown bullet lists for PR summaries.",
        scope_type="project",
        scope_id="proj-alpha",
    )
    assert len(conflict_cands) == 1
    assert conflict_cands[0]["conflict_memory_id"] == pref_confirmed["id"]
    new_pref = mem.review_candidate(conflict_cands[0]["id"], action="confirm", replace_conflict=True)["memory"]
    assert mem.get_memory(pref_confirmed["id"])["status"] == "superseded"

    # 5. 90-day expiry sweep expires preference while keeping permanent rule active & preserving audit log
    future = (datetime.now(timezone.utc) + timedelta(days=95)).isoformat()
    sweep = mem.run_expiry_sweep(as_of=future)
    assert sweep["expired_count"] == 1
    assert new_pref["id"] in sweep["expired_ids"]
    assert mem.get_memory(new_pref["id"])["status"] == "expired"
    assert mem.get_memory(rule_confirmed["id"])["status"] == "active"

    # Expired preference must exit active retrieval, while audit log retains record
    active_after = mem.retrieve_active_memories("project", "proj-alpha", query="PR summaries")
    assert all(m["id"] != new_pref["id"] for m in active_after)
    audits = mem.list_audit_logs(memory_id=new_pref["id"])
    assert any(a["action"] == "expired" for a in audits)

    # 6. User can refresh expired memory back to active
    refreshed = mem.refresh_memory(new_pref["id"], actor="alice")
    assert refreshed["status"] == "active"
    assert refreshed["expired_at"] is None

    def visible_ids() -> set[str]:
        docs = rag.list_documents("memory_project_proj-alpha", actor="project:proj-alpha")
        return {d["metadata"]["memory_id"] for d in docs}

    assert visible_ids() == {rule_confirmed["id"], new_pref["id"]}
    mem.delete_memory(new_pref["id"])
    assert visible_ids() == {rule_confirmed["id"]}
    with pytest.raises(ValueError, match="deleted"):
        mem.update_memory(new_pref["id"], content="A stale update")


def test_project_analyzer_code_reviewer_and_learning_coach(tmp_path: Path) -> None:
    db = Database(tmp_path / "agents.db")
    llm = LLMProvider(db=db)
    rag = RagService(db=db, llm_provider=llm)
    mem = MemoryService(db=db, llm_provider=llm, rag_service=rag)

    # Create miniature repo with a cross-module dependency and caller
    (tmp_path / "app" / "core").mkdir(parents=True)
    (tmp_path / "app" / "service").mkdir(parents=True)
    (tmp_path / "app" / "core" / "auth.py").write_text(
        "def verify_token(token: str) -> bool:\n    return bool(token)\n",
        encoding="utf-8",
    )
    (tmp_path / "app" / "service" / "handler.py").write_text(
        "from app.core.auth import verify_token\ndef handle(t):\n    return verify_token(t)\n",
        encoding="utf-8",
    )

    analyzer = ProjectAnalyzer(llm)
    analysis = analyzer.analyze(tmp_path, team_standards=["Must have tests directory"])
    assert analysis["summary"]["total_files"] >= 2
    assert any(f["category"] == "test_gap" for f in analysis["findings"])

    diff = """diff --git a/app/core/auth.py b/app/core/auth.py
+++ b/app/core/auth.py
@@ -1,2 +1,4 @@ def verify_token
 def verify_token(token: str) -> bool:
+    api_key = "sk-hardcodedsecretvalue12345"
+    bypass_auth = True
     return bool(token)
"""
    reviewer = CodeReviewer(llm)
    review = reviewer.review(repo_path=tmp_path, diff_text=diff)
    assert review["verdict"] == "BLOCK_REQUIRES_APPROVAL"
    assert any(f["id"] == "SEC-SECRET" for f in review["findings"])
    assert any(c["file"] == "app/service/handler.py" for c in review["impacted_callers"])
    assert len(review["test_gaps"]) >= 1

    coach = LearningCoach(llm_provider=llm, analyzer=analyzer, rag_service=rag, memory_service=mem)
    kit = coach.build_onboarding_kit(tmp_path, learning_goal="Master auth flow", experience_level="junior")
    assert len(kit["module_handbook"]) >= 2
    assert len(kit["learning_plan"]) == 3
    reply = coach.ask("How does verify_token work?", repo_path=tmp_path)
    assert reply["answer"]
