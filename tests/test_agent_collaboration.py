"""Exercise the real graph, checkpoints and wire adapters without an external service."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.agents.collaboration import baseline_plan
from app.config import Settings
from app.graphs.multi_agent_graph import MultiAgentOrchestrator
from app.harness.runtime import HarnessRuntime
from app.persistence.db import Database
from app.providers.llm import LLMProvider


@pytest.fixture
def graph(tmp_path: Path) -> MultiAgentOrchestrator:
    db = Database(tmp_path / "collaboration.db")
    llm = LLMProvider(db)
    llm.settings = Settings(_env_file=None)
    llm.settings.openai_api_key = llm.settings.anthropic_api_key = "test-only"
    llm.settings.openai_base_url = llm.settings.anthropic_base_url = "https://provider.invalid/v1"
    (tmp_path / "orders.py").write_text("def checkout(): return True\n")
    return MultiAgentOrchestrator(HarnessRuntime(db), llm)


DIFF = "+++ b/orders.py\n+def checkout(): return False\n"
CRITICAL = "+++ b/settings.py\n+api_key = 'placeholder_demo_only'\n"


def run(graph, tmp_path, workflow="pr_review", diff=DIFF, **kwargs):
    return graph.start_task(workflow, "学习订单模块", str(tmp_path), input_payload={"diff_text": diff}, **kwargs)


def wire(monkeypatch, graph, responses: dict[str, list[str]]) -> list[tuple[str, str]]:
    prompts = []
    for role in responses:
        protocol = "anthropic" if role in {"supervisor", "rag"} else "openai"
        graph.llm.update_agent_config(role, f"{protocol}:{role}", [])

    def reply(client, url, headers, json):
        role = json["model"]
        prompts.append((role, json["messages"][-1]["content"]))
        text = responses[role].pop(0)
        if url.endswith("/messages"):
            payload = {"content": [{"type": "text", "text": text}]}
        else:
            payload = {"choices": [{"message": {"content": text}}]}
        return httpx.Response(200, request=httpx.Request("POST", url), json=payload)

    monkeypatch.setattr(httpx.Client, "post", reply)
    return prompts


def messages(task: dict[str, Any]):
    return [ev["payload"] for ev in task["events"] if ev["event_type"] == "agent_message"]


@pytest.mark.parametrize("workflow,workers", [
    ("pr_review", ["rag_agent", "reviewer", "analyzer"]),
    ("onboarding", ["rag_agent", "analyzer", "onboarding"]),
    ("architecture_governance", ["rag_agent", "analyzer"]),
])
def test_model_assignments_handoffs_and_report(graph, tmp_path, monkeypatch, workflow, workers):
    plan = {"rationale": "PLAN_MARK", "assignments": [{"role": w, "goal": f"GOAL_{w}"} for w in workers]}
    codes = [{"rag_agent": "rag", "onboarding": "coach"}.get(w, w) for w in workers]
    prompts = wire(monkeypatch, graph, {
        "planner": ["```json\n" + json.dumps(plan) + "\n```"],
        **{code: [f"OPINION_{code}"] for code in codes},
        "supervisor": ['{"action":"finish","summary":"SUPERVISOR_MARK"}'],
        "reporter": ["REPORT_MARK"],
    })
    task = run(graph, tmp_path, workflow)
    assert task["status"] == "completed", task["error"]
    assert [p[0] for p in prompts] == ["planner", *codes, "supervisor", "reporter"]
    log = messages(task)
    assert log == task["state"]["messages"]
    assert all(m["source"] == "model" and m["trace_id"] for m in log)
    assert all(f"GOAL_{role}" in prompts[i + 1][1] for i, role in enumerate(workers))
    for i, message in enumerate(log):
        assert message["summary"] in task["artifacts"][0]["content"]
        for recipient, (_, prompt) in zip(log[i+1:], prompts[i+1:], strict=True):
            assert recipient["role"] in message["recipients"]
            assert message["summary"] in prompt


def test_supervisor_selects_tool_and_reassigns_to_resolve_disagreement(graph, tmp_path, monkeypatch):
    prompts = wire(monkeypatch, graph, {
        "reviewer": ['{"summary":"FIRST_REVIEW","request_approval":false}', "FIXED_REVIEW"],
        "supervisor": ['{"action":"revise","summary":"MISSING_TEST","target":"reviewer",'
                       '"question":"RECHECK_CHECKOUT","tool":"change_impact","query":"orders.py"}',
                       '{"action":"finish","summary":"ENOUGH_EVIDENCE"}'],
        "reporter": ["REPORT"],
    })
    task = run(graph, tmp_path)
    assert task["status"] == "completed", task["error"]
    assert [p[0] for p in prompts] == ["reviewer", "supervisor", "reviewer", "supervisor", "reporter"]
    assert "FIRST_REVIEW" in prompts[1][1]
    assert "RECHECK_CHECKOUT" in prompts[2][1] and "未发现配套测试改动 orders.py" in prompts[2][1]
    assert "FIXED_REVIEW" in prompts[3][1] and "ENOUGH_EVIDENCE" in prompts[4][1]
    assert task["state"]["review"]["llm_review"] == "FIRST_REVIEW"
    assert task["state"]["tool_results"][-1]["query"] == "orders.py"
    assert "FIXED_REVIEW" in task["artifacts"][0]["content"]
    assert [(m["kind"], m["round"]) for m in messages(task)[-4:]] == [
        ("challenge", 1), ("opinion", 2), ("decision", 2), ("report", 2),
    ]


def test_unresolved_challenge_stops_and_waits_for_human(graph, tmp_path, monkeypatch):
    repeat = '{"action":"revise","target":"analyzer","question":"核实路径","summary":"证据不足"}'
    wire(monkeypatch, graph, {"supervisor": [repeat, repeat]})
    task = run(graph, tmp_path)
    assert task["status"] == "waiting_approval" and not task["artifacts"]
    assert task["state"]["supervision"]["action"] == "escalate"
    assert len([m for m in messages(task) if m["kind"] == "challenge"]) == 1
    assert "仍有分歧" in task["approvals"][0]["reason"]
    result = graph.resume_after_approval(task["id"], "approved", approval_id=task["approvals"][0]["id"])
    assert result["status"] == "completed"
    assert messages(result)[:-1] == messages(task)


@pytest.mark.parametrize("diff,request_approval,force", [(CRITICAL, False, False), (DIFF, True, False), (DIFF, False, True)])
def test_finish_cannot_override_mandatory_approval(graph, tmp_path, monkeypatch, diff, request_approval, force):
    wire(monkeypatch, graph, {
        "supervisor": ['{"action":"finish","summary":"done"}'],
        "reviewer": [json.dumps({"summary": "MODEL_RISK", "request_approval": request_approval})],
    })
    task = run(graph, tmp_path, diff=diff, require_approval=force)
    assert task["status"] == "waiting_approval" and not task["artifacts"]
    if request_approval:
        assert "MODEL_RISK" in task["approvals"][0]["reason"]
    assert graph.resume_after_approval(task["id"], "rejected")["status"] == "rejected"


@pytest.mark.parametrize("broken", ["unknown", "missing", "duplicate", "wrong_order", "unsupported_tool", "extra_key"])
def test_invalid_plan_uses_checked_defaults(graph, tmp_path, monkeypatch, broken):
    plan = baseline_plan("pr_review", {}).model_dump()
    jobs = plan["assignments"]
    if broken == "unknown":
        jobs[0]["role"] = "reporter"
    elif broken == "missing":
        jobs.pop(1)
    elif broken == "duplicate":
        jobs[0] = jobs[2]
    elif broken == "wrong_order":
        jobs[0]["tool"] = "change_impact"
    elif broken == "unsupported_tool":
        jobs[0]["tool"] = "shell"
    else:
        jobs[0]["actor"] = "other"
    wire(monkeypatch, graph, {"planner": [json.dumps(plan)], "supervisor": ["not JSON"]})
    task = run(graph, tmp_path)
    assert task["status"] == "completed"
    assert task["state"]["plan"]["source"] == task["state"]["supervision"]["source"] == "fallback"
    assert [m["role"] for m in messages(task)] == ["planner", "analyzer", "reviewer", "rag_agent", "supervisor", "reporter"]
    assert [r["tool"] for r in task["state"]["tool_results"]] == ["change_impact"]


def test_challenge_retry_preserves_round_and_cannot_skip_approval(graph, tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise RuntimeError("revision interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(graph, "_respond_to_challenge", fail)
        task = run(graph, tmp_path, diff=CRITICAL)
    assert task["status"] == "failed" and task["pending_node"] == "reviewer"
    with pytest.raises(ValueError):
        graph.retry_task(task["id"], "reporter")
    resumed = graph.retry_task(task["id"])
    assert resumed["status"] == "waiting_approval"
    assert messages(resumed)[-2]["round"] == 2
    assert sum(m["kind"] == "challenge" for m in messages(resumed)) == 1
    done = graph.resume_after_approval(task["id"], "approved")
    assert done["status"] == "completed"
    retry = graph.retry_task(task["id"], "reviewer")
    assert retry["status"] == "waiting_approval"
    assert retry["state"].get("approval_status") is None
    assert len(retry["approvals"]) == 2
    retained = [e["payload"]["retained_records"] for e in retry["events"] if e["event_type"] == "node_retried"]
    assert retained == [len(messages(task)) + len(task["state"]["tool_results"]), 2]
    assert [
        m["summary"] for m in retry["state"]["messages"]
    ] == [m["summary"] for m in resumed["state"]["messages"]]


def test_report_failure_after_approval_retains_human_decision(graph, tmp_path, monkeypatch):
    task = run(graph, tmp_path, require_approval=True)
    with monkeypatch.context() as patch:
        patch.setattr(graph.reporter, "build_report", lambda *a, **k: 1 / 0)
        failed = graph.resume_after_approval(task["id"], "approved", reviewer="tester")
    assert failed["status"] == "failed" and not failed["artifacts"]
    retried = graph.retry_task(task["id"])
    assert retried["status"] == "completed"
    assert retried["state"]["approval_reviewer"] == "tester"
    assert len([m for m in messages(retried) if m["kind"] == "report"]) == 1


def test_handoff_commit_wins_over_late_worker_error(graph, tmp_path, monkeypatch):
    save = graph.harness.record_node_completion

    def interrupted(*args, **kwargs):
        result = save(*args, **kwargs)
        if args[1] == "supervisor":
            raise RuntimeError("after committing the challenge")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(graph.harness, "record_node_completion", interrupted)
        task = run(graph, tmp_path, diff=CRITICAL)
    assert task["status"] == "failed" and task["pending_node"] == "reviewer"
    approve = graph.harness.request_approval

    def after_approval(*args, **kwargs):
        approve(*args, **kwargs)
        raise RuntimeError("after committing approval request")

    with monkeypatch.context() as patch:
        patch.setattr(graph.harness, "request_approval", after_approval)
        waiting = graph.retry_task(task["id"])
    assert waiting["status"] == "waiting_approval"
    assert messages(waiting)[-2]["role"] == "reviewer" and messages(waiting)[-2]["round"] == 2
    assert graph.resume_after_approval(task["id"], "approved")["status"] == "completed"


def test_model_output_can_escalate_a_clean_review_and_preserves_rule_verdict(graph, tmp_path, monkeypatch):
    wire(monkeypatch, graph, {"reviewer": ['{"summary":"需补充接口兼容性证据","request_approval":true}']})
    task = run(graph, tmp_path, diff="+++ b/notes.md\n+Change the API version.")
    assert task["status"] == "waiting_approval"
    assert task["state"]["review"]["rule_verdict"] == "APPROVE"
    assert task["state"]["review"]["verdict"] == "BLOCK_REQUIRES_APPROVAL"
    assert "接口兼容性" in task["approvals"][0]["reason"]


def test_detected_literal_stays_out_of_model_and_handoffs(graph, tmp_path, monkeypatch):
    prompts = wire(monkeypatch, graph, {"reviewer": ["review", "revision"]})
    task = run(graph, tmp_path, diff=CRITICAL)
    assert task["status"] == "waiting_approval"
    assert "[redacted]" in prompts[0][1]
    assert "placeholder_demo_only" not in str(prompts) + str(messages(task))


def test_fallback_during_dispute_requires_confirmation(graph, tmp_path, monkeypatch):
    # The provider runs out of responses after the initial challenge.
    wire(monkeypatch, graph, {
        "supervisor": ['{"action":"revise","target":"reviewer","summary":"证据不完整","question":"是否影响调用方？"}'],
        "reviewer": ["initial", "second"],
    })
    task = run(graph, tmp_path)
    assert task["status"] == "waiting_approval"
    assert messages(task)[-1]["source"] == "fallback"
    assert task["state"]["supervision"]["action"] == "escalate"
