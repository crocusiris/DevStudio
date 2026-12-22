from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.agents.code_reviewer import CodeReviewer
from app.agents.orchestrator_nodes import ReporterAgent
from app.agents.project_analyzer import ProjectAnalyzer
from app.providers.llm import LLMProvider


@pytest.fixture
def llm() -> Mock:
    provider = Mock(spec=LLMProvider)
    provider.complete.return_value = {"content": "Local summary", "trace_id": "test"}
    return provider


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=Reviewer", "-c", "user.email=reviewer@example.test", *args],
        cwd=repo,
        capture_output=True,
        check=True,
    )


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name, raising=False)
    _git(tmp_path, "init", "-b", "main")
    (tmp_path / "README.md").write_text("Baseline\n", encoding="utf-8")
    _git(tmp_path, "add", "README.md")
    _git(tmp_path, "commit", "-m", "Baseline")
    return tmp_path


@pytest.mark.parametrize("dirty", [False, True], ids=["clean", "staged-and-unstaged"])
@pytest.mark.parametrize("base, verdict", [("main", "NO_CHANGES"), ("missing-base", "UNAVAILABLE")])
def test_branch_comparison_never_substitutes_local_edits(
    repo: Path, llm: Mock, dirty: bool, base: str, verdict: str
) -> None:
    if dirty:
        readme = repo / "README.md"
        readme.write_text("Staged\n", encoding="utf-8")
        _git(repo, "add", "README.md")
        readme.write_text("Unstaged\n", encoding="utf-8")

    review = CodeReviewer(llm).review(repo, base_branch=base, target_branch="HEAD")

    assert review["verdict"] == verdict
    assert review["diff_source"] == "git_diff"
    assert bool(review.get("diff_error")) == (verdict == "UNAVAILABLE")
    assert review["changed_files"] == []
    assert review["added_line_count"] == review["removed_line_count"] == 0


def test_missing_repository_is_a_git_error(tmp_path: Path, llm: Mock) -> None:
    review = CodeReviewer(llm).review(tmp_path / "absent")
    assert review["verdict"] == "UNAVAILABLE"
    assert review["diff_source"] == "git_diff"
    assert review["diff_error"]


@pytest.mark.parametrize("diff", ["Please review this", "+orphan line\n", "--- a/x.md\n+++ b/x.md\n"])
def test_malformed_provided_diff_is_not_a_clean_review(repo: Path, llm: Mock, diff: str) -> None:
    review = CodeReviewer(llm).review(repo, diff_text=diff)
    assert review["verdict"] == "UNAVAILABLE"
    assert review["diff_source"] == "provided_diff"
    assert review["diff_error"]


def test_real_branch_diff_reviews_only_committed_changes(repo: Path, llm: Mock) -> None:
    _git(repo, "switch", "-c", "feature")
    (repo / "README.md").write_text("Feature\n", encoding="utf-8")
    _git(repo, "commit", "-am", "Update readme")
    (repo / "README.md").write_text("Unrelated\nlocal\nwork\n", encoding="utf-8")

    review = CodeReviewer(llm).review(repo, base_branch="main", target_branch="feature")
    assert review["verdict"] == "APPROVE"
    assert review["diff_source"] == "git_diff"
    assert not review.get("diff_error")
    assert review["changed_files"] == ["README.md"]
    assert review["added_line_count"] == review["removed_line_count"] == 1


@pytest.mark.parametrize(
    "diff, added, removed",
    [
        ("--- a/note.md\n+++ b/note.md\n@@ -1 +1 @@\n-old\n+new\n", 1, 1),
        ("--- a/note.md\n+++ /dev/null\n@@ -1 +0,0 @@\n-old\n", 0, 1),
        ("+++ b/note.md\n+new\n", 1, 0),  # Compact format used by existing workflow clients.
    ],
    ids=["modified", "deleted", "compact"],
)
def test_provided_diff_preserves_path_and_counts(
    tmp_path: Path, llm: Mock, diff: str, added: int, removed: int
) -> None:
    review = CodeReviewer(llm).review(tmp_path, diff_text=diff)
    assert review["diff_source"] == "provided_diff"
    assert not review.get("diff_error")
    assert review["verdict"] == "APPROVE"
    assert review["changed_files"] == ["note.md"]
    assert review["added_line_count"] == added
    assert review["removed_line_count"] == removed


def test_only_explicit_noncompliance_triggers_standard_drift(tmp_path: Path, llm: Mock) -> None:
    (tmp_path / "docs").mkdir()
    standards = ["Require docs", "Require tests", "每次发布需双人复核"]
    analysis = ProjectAnalyzer(llm).analyze(tmp_path, team_standards=standards)

    checks = {check["standard"]: check for check in analysis["standard_checks"]}
    assert checks[standards[0]]["compliant"] is True
    assert checks[standards[1]]["compliant"] is False
    assert checks[standards[2]]["compliant"] is None
    drift = [f for f in analysis["findings"] if f["category"] == "standard_drift"]
    assert len(drift) == 1
    assert standards[1] in drift[0]["title"]


@pytest.mark.parametrize("verdict", ["NO_CHANGES", "UNAVAILABLE", None], ids=["empty", "error", "missing-verdict"])
def test_report_does_not_claim_success_without_a_review(llm: Mock, verdict: str | None) -> None:
    review = {"diff_source": "git_diff", "findings": [], "test_gaps": []}
    if verdict:
        review["verdict"] = verdict
    if verdict == "UNAVAILABLE":
        review["diff_error"] = "Could not compare missing-base...HEAD"

    markdown = ReporterAgent(llm).build_report({"workflow_type": "pr_review", "review": review})["markdown"]
    assert "APPROVE" not in markdown
    assert (verdict or "UNAVAILABLE") in markdown
    assert "未发现高风险静态规则违规" not in markdown
    assert "已具备对应测试覆盖" not in markdown
    if verdict == "UNAVAILABLE":
        assert review["diff_error"] in markdown


def test_governance_report_identifies_unevaluated_standard(llm: Mock) -> None:
    standard = "每次发布需双人复核"
    analysis = {"standard_checks": [{"standard": standard, "compliant": None, "notes": "No matching rule"}]}
    report = ReporterAgent(llm).build_report({"workflow_type": "architecture_governance", "analysis": analysis})
    assert standard in report["markdown"]
    assert "未评估" in report["markdown"]
