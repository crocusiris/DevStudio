#!/usr/bin/env python3
"""Minimal real JSON-RPC 2.0 stdio MCP server for DevStudio local testing & governance demos."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any


TOOLS = [
    {
        "name": "repo_tree_summary",
        "description": "Summarize top-level directory structure and file counts for a repository path.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Repository root path"},
                "max_depth": {"type": "integer", "default": 2},
            },
            "required": ["path"],
        },
    },
    {
        "name": "git_recent_commits",
        "description": "List recent git commits for a repository path.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "limit": {"type": "integer", "default": 5},
            },
            "required": ["path"],
        },
    },
    {
        "name": "dependency_risk_check",
        "description": "Inspect pyproject.toml or package.json for dependency counts and unpinned versions.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
            },
            "required": ["path"],
        },
    },
]


def _run_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    target = Path(args.get("path", ".")).resolve()
    if name == "repo_tree_summary":
        if not target.exists():
            return {"error": f"Path not found: {target}"}
        max_depth = int(args.get("max_depth", 2))
        skip = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", "dist"}
        entries = []
        file_count = 0
        for root, dirs, files in os.walk(target):
            dirs[:] = [d for d in dirs if d not in skip]
            rel = Path(root).relative_to(target)
            depth = 0 if str(rel) == "." else len(rel.parts)
            file_count += len(files)
            if depth <= max_depth:
                entries.append({"dir": str(rel), "files": len(files), "subdirs": len(dirs)})
        return {"path": str(target), "total_files": file_count, "directories": entries[:30]}

    if name == "git_recent_commits":
        limit = int(args.get("limit", 5))
        try:
            proc = subprocess.run(
                ["git", "-C", str(target), "log", f"-n{limit}", "--pretty=format:%h|%an|%ad|%s", "--date=short"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            commits = []
            for ln in proc.stdout.splitlines():
                parts = ln.split("|", 3)
                if len(parts) == 4:
                    commits.append({"hash": parts[0], "author": parts[1], "date": parts[2], "subject": parts[3]})
            return {"path": str(target), "commits": commits, "git_available": proc.returncode == 0}
        except Exception as exc:
            return {"path": str(target), "commits": [], "error": str(exc)}

    if name == "dependency_risk_check":
        findings = []
        pyproject = target / "pyproject.toml"
        pkgjson = target / "package.json"
        if pyproject.exists():
            text = pyproject.read_text(encoding="utf-8", errors="ignore")
            findings.append({"manifest": "pyproject.toml", "has_unbounded_deps": ">=" in text, "size": len(text)})
        if pkgjson.exists():
            text = pkgjson.read_text(encoding="utf-8", errors="ignore")
            findings.append({"manifest": "package.json", "has_caret_ranges": "^" in text, "size": len(text)})
        return {"path": str(target), "manifests": findings}

    raise ValueError(f"Unknown MCP tool: {name}")


def handle_request(req: dict[str, Any]) -> dict[str, Any]:
    req_id = req.get("id")
    method = req.get("method", "")
    params = req.get("params") or {}
    try:
        if method == "initialize":
            result = {
                "protocolVersion": "2024-11-05",
                "serverInfo": {"name": "devstudio-local-mcp", "version": "1.0.0"},
                "capabilities": {"tools": {}},
            }
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            tool_name = params.get("name", "")
            arguments = params.get("arguments") or {}
            output = _run_tool(tool_name, arguments)
            result = {"content": [{"type": "text", "text": json.dumps(output, ensure_ascii=False)}], "structured": output}
        else:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}
        return {"jsonrpc": "2.0", "id": req_id, "result": result}
    except Exception as exc:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        resp = handle_request(req)
        sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
