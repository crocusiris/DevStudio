"""Bounded, read-only lookups over task evidence and its authorized RAG collection."""
from __future__ import annotations

import re
from typing import Any


TOOL_DESCRIPTIONS: dict[str, str] = {
    "dependency_trace": "查看已扫描的模块依赖方向和循环路径。query 可填模块名，留空查看概览。",
    "change_impact": "核对本次变更、符号引用和测试缺口。query 可填文件名或符号，留空查看概览。",
    "knowledge_search": "在任务指定的知识库中查证规范。query 填任务相关关键词，留空使用学习目标或标题。",
}

_MAX_QUERY = 120
_MAX_HITS = 3
_MAX_EVIDENCE = 8


def _short(text: str, limit: int = 160) -> str:
    line = " ".join(text.split())
    return line if len(line) <= limit else line[: limit - 1] + "…"


def _dependencies(analysis: dict[str, Any], query: str) -> tuple[str, list[str]]:
    graph = analysis.get("dependency_graph") or {}
    key = query.casefold()
    paths = [
        path for path in graph.get("cycles") or []
        if path and any(key in module.casefold() for module in path)
    ]
    evidence = ["循环依赖 " + " → ".join(path) for path in paths[:2]]
    incoming, outgoing = [], []
    for edge in graph.get("edges") or []:
        source, target = edge["source"], edge["target"]
        if key in source.casefold():
            outgoing.append(f"{source} → {target}")
        elif key in target.casefold():
            incoming.append(f"{source} → {target}")
    evidence.extend(incoming[:3])
    evidence.extend(outgoing[:3] if incoming else outgoing[:6])
    if not evidence:
        return "当前分析中没有匹配的依赖关系。", []
    return f"找到 {len(incoming) + len(outgoing)} 条依赖关系、{len(paths)} 条循环路径。", evidence


def _impact(review: dict[str, Any], query: str) -> tuple[str, list[str]]:
    if not review or review.get("verdict") == "UNAVAILABLE":
        return "尚无可用的变更审查结果。", []
    key = query.casefold()
    files = [path for path in review.get("changed_files") or [] if key in path.casefold()]
    symbols = [s for s in review.get("changed_symbols") or [] if key in s.casefold()]
    gaps = [g["file"] for g in review.get("test_gaps") or [] if key in g["file"].casefold()]
    callers = []
    for caller in review.get("impacted_callers") or []:
        path = caller["file"]
        refs = [s for s in caller.get("referenced_symbols") or [] if key in path.casefold() or key in s.casefold()]
        if refs:
            callers.append(f"{path} 引用 {', '.join(refs[:5])}")
    # The review records referenced symbols per caller, but not a source file per symbol.
    evidence = [f"变更文件 {path}" for path in files[:2]]
    if symbols:
        evidence.append("变更符号 " + ", ".join(symbols[:6]))
    evidence.extend(callers[:3])
    evidence.extend(f"未发现配套测试改动 {path}" for path in gaps[:2])
    if not evidence:
        return "本次审查中没有匹配的变更或引用。", []
    return (
        f"匹配 {len(files)} 个变更文件、{len(symbols)} 个符号、{len(callers)} 个引用文件、{len(gaps)} 个测试缺口。",
        evidence,
    )


def _terms(text: str) -> set[str]:
    # Keep identifier words and overlapping Chinese bigrams for short, unsegmented queries.
    words = set(re.findall(r"[a-z0-9]{2,}", text.casefold()))
    words.update(re.findall(r"(?=([\u3400-\u9fff]{2}))", text))
    return words - {"app", "src", "py", "ts", "tsx", "js", "md", "the", "of", "and", "to", "in", "for"}


def _related(state: dict[str, Any], query: str) -> bool:
    payload = state.get("input_payload") or {}
    review = state.get("review") or {}
    # Ground the query in task inputs and observed names, never a model's own free-form answer.
    topics = [
        state.get("title"), state.get("workflow_type"), (state.get("rag_result") or {}).get("query"),
        *(payload.get("team_standards") or []), *(payload.get("focus_areas") or []),
        *(review.get("changed_files") or []), *(review.get("changed_symbols") or []),
    ]
    if state.get("workflow_type") == "onboarding":
        topics.append(payload.get("learning_goal"))
    topics.extend(m["module"] for m in (state.get("analysis") or {}).get("modules") or [])
    terms = _terms(query)
    return bool(terms) and any(isinstance(topic, str) and terms.intersection(_terms(topic)) for topic in topics)


def _knowledge(state: dict[str, Any], query: str, rag: Any | None) -> tuple[str, list[str]]:
    if not query or not _related(state, query):
        return "请提供与本次任务相关的检索词。", []
    actor, collection = state.get("actor"), state.get("collection")
    if not all(isinstance(value, str) and value.strip() for value in (actor, collection)):
        return "任务缺少执行者或知识库范围，已跳过检索。", []
    if rag is None:
        return "当前任务未连接知识库。", []
    # Do not forward tool-supplied identities, collection overrides or candidate text to a reranker.
    result = rag.search(actor=actor, collection=collection, query=query, top_k=_MAX_HITS, use_rerank=False) or {}
    evidence = []
    for hit in (result.get("results") or [])[:_MAX_HITS]:
        source, content = hit.get("source_path"), hit.get("content")
        if source and content and source.strip() and content.strip():
            evidence.append(f"{_short(source, 64)} · {_short(content, 92)}")
    if not evidence:
        return "未检索到可引用的项目知识。", []
    return f"检索到 {len(evidence)} 条可引用的项目知识。", evidence


def execute_tool(name: str, state: dict[str, Any], query: str, rag: Any | None) -> dict[str, Any]:
    """Run one allowlisted lookup. No query is ever evaluated as a path or command."""
    if not isinstance(name, str) or name not in TOOL_DESCRIPTIONS:
        raise ValueError("不支持的证据工具")
    if name == "knowledge_search" and isinstance(query, str) and not query.strip():
        query = state.get("title") or ""
        if state.get("workflow_type") == "onboarding":
            goal = (state.get("input_payload") or {}).get("learning_goal")
            if isinstance(goal, str) and goal.strip():
                query = goal
        query = query[:_MAX_QUERY]
    if (
        not isinstance(query, str) or len(query) > _MAX_QUERY
        or not re.fullmatch(r"[\w ./+#，、。？?,()-]*", query)
        or ".." in query or re.search(r"(?:^|\s)/", query)
    ):
        return {"tool": name, "summary": "请仅提供简短的检索词或名称。", "evidence": [], "query": ""}
    query = query.strip()
    if name == "dependency_trace":
        summary, evidence = _dependencies(state.get("analysis") or {}, query)
    elif name == "change_impact":
        summary, evidence = _impact(state.get("review") or {}, query)
    else:
        summary, evidence = _knowledge(state, query, rag)
    return {
        "tool": name,
        "query": query,
        "summary": summary,
        "evidence": [_short(item) for item in evidence[:_MAX_EVIDENCE]],
    }
