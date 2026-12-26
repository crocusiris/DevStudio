from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.graphs.workflow_compiler import WorkflowCompilerService
from app.harness.runtime import HarnessRuntime
from app.persistence.db import Database
from app.providers.llm import LLMProvider
from app.skills.registry import SkillRegistry


def _node(node_id: str, node_type: str = "condition", **extra: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "label": node_id, "config": {}, **extra}


def _valid_definition() -> dict[str, Any]:
    return {
        "nodes": [_node("start", "start"), _node("end", "end")],
        "edges": [{"id": "e1", "source": "start", "target": "end"}],
    }


@pytest.fixture
def compiler(tmp_path: Path) -> WorkflowCompilerService:
    db = Database(tmp_path / "workflow.db")
    llm = LLMProvider(db)
    return WorkflowCompilerService(db=db, harness=HarnessRuntime(db), llm_provider=llm)


@pytest.mark.parametrize(
    ("mutation", "expected_error"),
    [
        (lambda definition: definition.update(nodes=[]), "at least one node"),
        (lambda definition: definition["nodes"].pop(0), "exactly one 'start'"),
        (
            lambda definition: definition["nodes"].append(_node("end", "end")),
            "Duplicate node id 'end'",
        ),
        (
            lambda definition: definition["edges"].append(
                {"id": "bad-source", "source": "missing", "target": "end"}
            ),
            "unknown source node 'missing'",
        ),
        (
            lambda definition: definition["edges"].append(
                {"id": "bad-target", "source": "start", "target": "missing"}
            ),
            "unknown target node 'missing'",
        ),
        (
            lambda definition: definition["nodes"].insert(1, _node("skill", "skill")),
            "missing config.skill_code",
        ),
        (
            lambda definition: definition["nodes"].insert(1, _node("mcp", "mcp_tool")),
            "requires config.server_id and config.tool_name",
        ),
        (
            lambda definition: (
                definition["nodes"].insert(1, _node("middle")),
                definition["edges"].extend(
                    [
                        {"id": "e2", "source": "middle", "target": "start"},
                        {"id": "e3", "source": "start", "target": "middle"},
                    ]
                ),
            ),
            "contains a cycle",
        ),
    ],
)
def test_validation_rejects_invalid_definitions(
    compiler: WorkflowCompilerService,
    mutation: Any,
    expected_error: str,
) -> None:
    definition = _valid_definition()
    mutation(definition)

    validation = compiler.validate_definition(definition)

    assert validation["valid"] is False
    assert any(expected_error in error for error in validation["errors"])


def test_compile_preview_exposes_layers_parallelism_routers_and_template_warnings(
    compiler: WorkflowCompilerService,
) -> None:
    definition = {
        "nodes": [
            _node("start", "start"),
            _node("fork", "parallel"),
            _node(
                "lookup",
                "rag_query",
                input_mapping={"query": "{{nonexistent_node.x}}"},
                config={"collection": "default", "query": "{{nonexistent_node.x}}"},
            ),
            _node("gate"),
            _node("left", "end"),
            _node("right", "end"),
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "fork"},
            {"id": "e2", "source": "fork", "target": "lookup"},
            {"id": "e3", "source": "fork", "target": "gate"},
            {"id": "e4", "source": "lookup", "target": "gate"},
            {"id": "e5", "source": "gate", "target": "left", "condition": "{{nonexistent_node.x}} > 2"},
            {"id": "e6", "source": "gate", "target": "right", "condition": "else"},
        ],
    }

    validation = compiler.validate_definition(definition)
    preview = validation["compile_preview"]

    assert validation["valid"] is True
    assert preview["topological_layers"] == [["start"], ["fork"], ["lookup"], ["gate"], ["left", "right"]]
    assert preview["parallel_groups"] == [{"source": "fork", "targets": ["lookup", "gate"]}]
    assert preview["conditional_routers"] == [
        {
            "node_id": "gate",
            "branches": [
                {"edge_id": "e5", "target": "left", "condition": "{{nonexistent_node.x}} > 2"},
                {"edge_id": "e6", "target": "right", "condition": "else"},
            ],
        }
    ]
    assert len(preview["template_warnings"]) == 3
    assert all("nonexistent_node" in warning for warning in preview["template_warnings"])
    assert set(preview["template_warnings"]) == {
        "Node 'lookup' input_mapping.query references unknown node 'nonexistent_node'.",
        "Node 'lookup' config.query references unknown node 'nonexistent_node'.",
        "Edge 'e5' condition references unknown node 'nonexistent_node'.",
    }


@pytest.mark.parametrize(
    ("expression", "inputs", "expected_edge", "unexpected_node"),
    [
        (
            "{{inputs.score}} >= 8 and {{inputs.label}} contains urgent",
            {"score": 9, "label": "urgent security fix"},
            "take-high",
            "low",
        ),
        (
            "{{inputs.score}} < 3 or {{inputs.label}} contains critical",
            {"score": 8, "label": "critical fix"},
            "take-high",
            "low",
        ),
        (
            "{{inputs.score}} >= 8 and {{inputs.label}} contains urgent",
            {"score": 7.5, "label": "urgent security fix"},
            "take-default",
            "high",
        ),
        (
            "{{inputs.score}} > 10 or {{inputs.label}} contains blocker",
            {"score": 4, "label": "routine"},
            "take-default",
            "high",
        ),
    ],
)
def test_compound_conditions_and_else_fallback_take_only_executed_branch(
    compiler: WorkflowCompilerService,
    expression: str,
    inputs: dict[str, Any],
    expected_edge: str,
    unexpected_node: str,
) -> None:
    definition = {
        "nodes": [
            _node("start", "start"),
            _node("route", config={"expression": expression}),
            _node("high", "end"),
            _node("low", "end"),
        ],
        "edges": [
            {"id": "enter", "source": "start", "target": "route"},
            {"id": "take-high", "source": "route", "target": "high", "condition": expression},
            {"id": "take-default", "source": "route", "target": "low", "condition": "else"},
        ],
    }
    workflow = compiler.create_workflow("Conditional routing", "Compound expressions", definition)

    run = compiler.execute_workflow(workflow["id"], inputs=inputs)

    assert run["status"] == "completed"
    assert run["taken_edges"] == ["enter", expected_edge]
    assert unexpected_node not in run["node_statuses"]
    assert unexpected_node not in run["outputs"]


def test_dot_path_output_mapping_feeds_downstream_input_and_io_traces(
    compiler: WorkflowCompilerService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def review(**_: Any) -> dict[str, Any]:
        return {"summary": {"risk_score": 7, "level": "high"}, "findings": ["credential"]}

    monkeypatch.setattr(compiler.reviewer, "review", review)
    definition = {
        "nodes": [
            _node("start", "start"),
            _node(
                "review",
                "agent",
                config={"agent_type": "pr_reviewer"},
                input_mapping={"diff_text": "{{inputs.diff}}", "repo_path": "{{inputs.repo}}"},
                output_mapping={"risk_num": "summary.risk_score"},
            ),
            _node(
                "consume",
                "agent",
                config={"agent_type": "coach", "prompt": "Assess remapped risk {{review.risk_num}}"},
                input_mapping={"risk_from_previous": "{{review.risk_num}}"},
            ),
            _node("end", "end"),
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "review"},
            {"id": "e2", "source": "review", "target": "consume"},
            {"id": "e3", "source": "consume", "target": "end"},
        ],
    }
    workflow = compiler.create_workflow("Mapped risk", "Multi-hop mapping", definition)

    run = compiler.execute_workflow(workflow["id"], inputs={"diff": "+token = 'x'", "repo": "."})

    assert run["status"] == "completed"
    assert run["outputs"]["review"]["risk_num"] == 7
    assert run["io_traces"]["review"] == {
        "resolved_inputs": {"diff_text": "+token = 'x'", "repo_path": "."},
        "output_mapping": {"risk_num": "summary.risk_score"},
        "output_keys": ["findings", "risk_num", "summary"],
        "raw_output_keys": ["findings", "summary"],
    }
    assert run["io_traces"]["consume"]["resolved_inputs"] == {"risk_from_previous": 7}
    assert run["outputs"]["consume"]["content"]
    assert run["taken_edges"] == ["e1", "e2", "e3"]


def test_parallel_fan_out_branches_join_with_complete_outputs_and_edges(
    compiler: WorkflowCompilerService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(compiler.analyzer, "analyze", lambda **_: {"summary": {"risk_score": 0.1}})
    monkeypatch.setattr(compiler.reviewer, "review", lambda **_: {"risk_score": 0.2, "findings": []})
    definition = {
        "nodes": [
            _node("start", "start"),
            _node("fork", "parallel"),
            _node("analysis", "agent", config={"agent_type": "project_analyzer"}),
            _node("review", "agent", config={"agent_type": "code_reviewer"}),
            _node("join", "end"),
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "fork"},
            {"id": "e2", "source": "fork", "target": "analysis"},
            {"id": "e3", "source": "fork", "target": "review"},
            {"id": "e4", "source": "analysis", "target": "join"},
            {"id": "e5", "source": "review", "target": "join"},
        ],
    }
    workflow = compiler.create_workflow("Parallel join", "Fan-out and fan-in", definition)

    run = compiler.execute_workflow(workflow["id"], repo_path=".")

    assert run["status"] == "completed"
    assert set(run["node_statuses"]) == {"start", "fork", "analysis", "review", "join"}
    assert all(status == "completed" for status in run["node_statuses"].values())
    assert run["outputs"]["analysis"]["summary"]["risk_score"] == 0.1
    assert run["outputs"]["review"]["risk_score"] == 0.2
    assert set(run["outputs"]["join"]["summary_keys"]) == {"start", "fork", "analysis", "review"}
    assert set(run["taken_edges"]) == {"e1", "e2", "e3", "e4", "e5"}


def test_workflow_skill_requires_workflow_runner_approval(tmp_path: Path) -> None:
    db = Database(tmp_path / "skill-workflow.db")
    llm = LLMProvider(db)
    registry = SkillRegistry(db=db, llm_provider=llm)
    compiler = WorkflowCompilerService(db=db, harness=HarnessRuntime(db), llm_provider=llm, skill_registry=registry)
    registry.register_skill(
        {
            "skill_code": "workflow_prompt_skill",
            "name": "Workflow Prompt Skill",
            "description": "Checks strict workflow approval identity",
            "version": "1.0.0",
            "execution_type": "prompt",
            "permissions": ["safe", "llm"],
            "input_schema": {"type": "object", "properties": {"text": {"type": "string"}}},
            "output_schema": {
                "type": "object",
                "required": ["result", "mode"],
                "properties": {"result": {"type": "string"}, "mode": {"type": "string"}},
            },
            "prompt_instructions": "Return a concise review.",
        }
    )
    registry.approvals.set_approval("workflow_prompt_skill", "skill_console", "approved")
    definition = {
        "nodes": [
            _node("start", "start"),
            _node("skill", "skill", config={"skill_code": "workflow_prompt_skill"}),
            _node("end", "end"),
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "skill"},
            {"id": "e2", "source": "skill", "target": "end"},
        ],
    }
    workflow = compiler.create_workflow("Skill approval", "Strict actor", definition)

    failed = compiler.execute_workflow(workflow["id"], inputs={"text": "review"})
    assert failed["status"] == "failed"
    assert failed["task"]["status"] == "failed"
    assert "workflow_runner" in failed["outputs"]["error"]

    registry.approvals.set_approval("workflow_prompt_skill", "workflow_runner", "approved")
    succeeded = compiler.execute_workflow(workflow["id"], inputs={"text": "review"})
    assert succeeded["status"] == "completed"
    assert succeeded["outputs"]["skill"]["status"] == "success"
    assert succeeded["outputs"]["skill"]["output"]["mode"] == "prompt"


@pytest.mark.parametrize("decision", ["rejected", "approved"])
def test_visual_human_approval_rejection_and_resume(
    compiler: WorkflowCompilerService,
    decision: str,
) -> None:
    definition = {
        "nodes": [
            _node("start", "start"),
            _node("approval", "human_approval", config={"reason": "Lead sign-off"}),
            _node("downstream", config={"expression": "true"}),
            _node("end", "end"),
        ],
        "edges": [
            {"id": "e1", "source": "start", "target": "approval"},
            {"id": "e2", "source": "approval", "target": "downstream"},
            {"id": "e3", "source": "downstream", "target": "end"},
        ],
    }
    workflow = compiler.create_workflow(f"Approval {decision}", "Human gate", definition)
    waiting = compiler.execute_workflow(workflow["id"])
    assert waiting["status"] == "waiting_approval"
    assert waiting["task"]["status"] == "waiting_approval"

    resumed = compiler.resume_workflow_run(waiting["task_id"], decision=decision, reviewer="lead")

    expected_status = "rejected" if decision == "rejected" else "completed"
    assert resumed["status"] == expected_status
    assert resumed["task"]["status"] == expected_status
    if decision == "rejected":
        assert "downstream" not in resumed["node_statuses"]
        assert resumed["task"]["artifacts"] == []
    else:
        assert resumed["node_statuses"]["downstream"] == "completed"
        assert resumed["node_statuses"]["end"] == "completed"
        assert resumed["outputs"]["approval"]["approved"] is True


@pytest.mark.parametrize("change", ["update", "delete", "missing_snapshot"])
def test_waiting_runs_pin_the_original_graph(compiler: WorkflowCompilerService, change: str) -> None:
    definition = {
        "nodes": [_node("start", "start"), _node("gate", "human_approval"), _node("end", "end")],
        "edges": [{"id": "a", "source": "start", "target": "gate"},
                  {"id": "b", "source": "gate", "target": "end"}],
    }
    workflow = compiler.create_workflow("Original", "", definition)
    run = compiler.execute_workflow(workflow["id"])
    assert run["workflow_version"] == 1
    if change == "delete":
        assert compiler.delete_workflow(workflow["id"])
    elif change == "update":
        compiler.update_workflow(workflow["id"], "Updated", "", {"nodes": [], "edges": []})
    else:
        compiler.db.execute("UPDATE workflow_runs SET definition_json = NULL WHERE id = ?", (run["id"],))
        with pytest.raises(ValueError, match="snapshot"):
            compiler.resume_workflow_run(run["task_id"], "approved")
        assert compiler.get_run(run["id"])["task"]["approvals"][0]["status"] == "pending"
        assert compiler.resume_workflow_run(run["task_id"], "rejected")["status"] == "rejected"
        return
    saved = compiler.resume_workflow_run(run["task_id"], "approved")
    assert saved["status"] == saved["task"]["status"] == "completed"
    assert saved["outputs"]["gate"]["approved"] is True
    assert len(saved["task"]["artifacts"]) == 1
