#!/usr/bin/env python3
"""Quick CLI verification script for DevStudio stdio MCP server."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.persistence.db import init_db
from app.providers.mcp import McpService


def main() -> None:
    db = init_db(ROOT / "data" / "mcp_test.db")
    svc = McpService(db=db)
    servers = svc.list_servers()
    print(f"Registered MCP servers: {[s['name'] for s in servers]}")
    srv = servers[0]
    tools = svc.discover_tools(srv["id"], auto_approve=True)
    print(f"Discovered tools: {[t['tool_name'] for t in tools]}")
    res = svc.invoke_tool(srv["id"], "repo_tree_summary", {"path": str(ROOT), "max_depth": 1})
    print("Tool output:", json.dumps(res["result"].get("structured", {}), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
