from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx

from app.config import get_settings
from app.persistence.db import Database, from_json, get_db, new_id, to_json, utc_now_iso


class McpService:
    """MCP Server management, real stdio/HTTP tool discovery, approval governance, invocation & logging."""

    def __init__(self, db: Database | None = None) -> None:
        self.db = db or get_db()
        self.settings = get_settings()
        self._seed_default_server()

    def _seed_default_server(self) -> None:
        existing = self.db.fetchone("SELECT * FROM mcp_servers WHERE name = ?", ("devstudio-local-mcp",))
        script_path = str(self.settings.resource_root / "scripts" / "mcp_demo_server.py")
        now = utc_now_iso()
        description = "Built-in DevStudio local stdio MCP server (repo summary, git commits, dependency check)"
        if existing:
            args = from_json(existing["args_json"], [])
            managed = existing["description"] in {
                description, "Repository tools supplied by the DevStudio local MCP demo server",
            }
            if (managed and existing["transport"] == "stdio" and len(args) == 1
                    and str(args[0]).replace("\\", "/").endswith("/scripts/mcp_demo_server.py")
                    and (args != [script_path] or not Path(existing["command"]).is_file())):
                self.db.execute(
                    "UPDATE mcp_servers SET command = ?, args_json = ?, updated_at = ? WHERE id = ?",
                    (sys.executable, to_json([script_path]), now, existing["id"]),
                )
            return
        sid = new_id("mcp")
        self.db.execute(
            """
            INSERT INTO mcp_servers
                (id, name, transport, command, args_json, url, env_json, enabled, description, created_at, updated_at)
            VALUES (?, ?, 'stdio', ?, ?, '', '{}', 1, ?, ?, ?)
            """,
            (
                sid,
                "devstudio-local-mcp",
                sys.executable,
                to_json([script_path]),
                description,
                now,
                now,
            ),
        )
        # Seed known tools lazily or via discovery if script exists
        if Path(script_path).exists():
            try:
                self.discover_tools(sid, auto_approve=True)
            except Exception:
                pass

    def register_server(
        self,
        name: str,
        transport: str = "stdio",
        command: str = "",
        args: list[str] | None = None,
        url: str = "",
        env: dict[str, str] | None = None,
        description: str = "",
        enabled: bool = True,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        existing = self.db.fetchone("SELECT id FROM mcp_servers WHERE name = ?", (name,))
        if existing:
            sid = existing["id"]
            self.db.execute(
                """
                UPDATE mcp_servers
                SET transport = ?, command = ?, args_json = ?, url = ?, env_json = ?,
                    enabled = ?, description = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    transport,
                    command,
                    to_json(args or []),
                    url,
                    to_json(env or {}),
                    1 if enabled else 0,
                    description,
                    now,
                    sid,
                ),
            )
            return self.get_server(sid) or {}

        sid = new_id("mcp")
        self.db.execute(
            """
            INSERT INTO mcp_servers
                (id, name, transport, command, args_json, url, env_json, enabled, description, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sid,
                name,
                transport,
                command,
                to_json(args or []),
                url,
                to_json(env or {}),
                1 if enabled else 0,
                description,
                now,
                now,
            ),
        )
        return self.get_server(sid) or {}

    def get_server(self, server_id_or_name: str) -> dict[str, Any] | None:
        row = self.db.fetchone(
            "SELECT * FROM mcp_servers WHERE id = ? OR name = ?",
            (server_id_or_name, server_id_or_name),
        )
        if not row:
            return None
        return self._format_server(row)

    def _format_server(self, row: dict[str, Any]) -> dict[str, Any]:
        tools = self.list_tools(server_id=row["id"])
        return {
            "id": row["id"],
            "name": row["name"],
            "transport": row["transport"],
            "command": row["command"],
            "args": from_json(row["args_json"], []),
            "url": row["url"],
            "env": from_json(row["env_json"], {}),
            "enabled": bool(row["enabled"]),
            "description": row["description"],
            "tool_count": len(tools),
            "tools": tools,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def list_servers(self) -> list[dict[str, Any]]:
        rows = self.db.fetchall("SELECT * FROM mcp_servers ORDER BY created_at DESC")
        return [self._format_server(r) for r in rows]

    def toggle_server(self, server_id: str, enabled: bool) -> dict[str, Any]:
        srv = self.get_server(server_id)
        if not srv:
            raise ValueError(f"MCP server '{server_id}' not found")
        self.db.execute(
            "UPDATE mcp_servers SET enabled = ?, updated_at = ? WHERE id = ?",
            (1 if enabled else 0, utc_now_iso(), srv["id"]),
        )
        return self.get_server(srv["id"]) or {}

    def delete_server(self, server_id: str) -> bool:
        srv = self.get_server(server_id)
        if not srv:
            return False
        self.db.execute("DELETE FROM mcp_servers WHERE id = ?", (srv["id"],))
        return True

    # ---------- JSON-RPC Transport ----------
    def _stdio_rpc(self, server: dict[str, Any], messages: list[dict[str, Any]], timeout: float = 10.0) -> list[dict[str, Any]]:
        cmd = [server["command"], *server["args"]]
        env = os.environ.copy()
        env.update(server.get("env") or {})
        stdin_payload = "\n".join(json.dumps(m) for m in messages) + "\n"
        proc = subprocess.run(
            cmd,
            input=stdin_payload,
            capture_output=True,
            text=True,
            env=env,
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0 and not proc.stdout.strip():
            raise RuntimeError(f"MCP stdio server failed (rc={proc.returncode}): {proc.stderr.strip()}")
        responses = []
        for ln in proc.stdout.splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                responses.append(json.loads(ln))
            except json.JSONDecodeError:
                continue
        return responses

    def _http_rpc(self, server: dict[str, Any], message: dict[str, Any], timeout: float = 10.0) -> dict[str, Any]:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(server["url"], json=message)
            resp.raise_for_status()
            return resp.json()

    # ---------- Tool Discovery & Governance ----------
    def discover_tools(self, server_id: str, auto_approve: bool = False) -> list[dict[str, Any]]:
        server = self.get_server(server_id)
        if not server:
            raise ValueError(f"MCP server '{server_id}' not found")

        if server["transport"] == "stdio":
            responses = self._stdio_rpc(
                server,
                [
                    {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                ],
            )
            list_resp = next((r for r in responses if r.get("id") == 2), None)
            if not list_resp or "error" in list_resp:
                raise RuntimeError(f"MCP tools/list failed: {list_resp}")
            discovered = list_resp.get("result", {}).get("tools", [])
        elif server["transport"] == "http":
            resp = self._http_rpc(server, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
            if not isinstance(resp, dict) or "error" in resp or resp.get("id") != 2:
                raise RuntimeError("MCP tools/list failed or returned a mismatched response")
            result = resp.get("result")
            if not isinstance(result, dict) or not isinstance(result.get("tools"), list):
                raise RuntimeError("Invalid MCP tools/list result")
            discovered = result["tools"]
        else:
            discovered = []

        now = utc_now_iso()
        for tool in discovered:
            tname = tool["name"]
            existing = self.db.fetchone(
                "SELECT id, approval_status FROM mcp_tools WHERE server_id = ? AND tool_name = ?",
                (server["id"], tname),
            )
            schema = tool.get("inputSchema") or tool.get("input_schema") or {}
            desc = tool.get("description", "")
            if existing:
                self.db.execute(
                    "UPDATE mcp_tools SET description = ?, input_schema_json = ?, updated_at = ? WHERE id = ?",
                    (desc, to_json(schema), now, existing["id"]),
                )
            else:
                self.db.execute(
                    """
                    INSERT INTO mcp_tools
                        (id, server_id, tool_name, description, input_schema_json, enabled, approval_status, approved_by, updated_at)
                    VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)
                    """,
                    (
                        new_id("mct"),
                        server["id"],
                        tname,
                        desc,
                        to_json(schema),
                        "approved" if auto_approve else "pending",
                        "system" if auto_approve else "",
                        now,
                    ),
                )
        return self.list_tools(server_id=server["id"])

    def list_tools(self, server_id: str | None = None) -> list[dict[str, Any]]:
        if server_id:
            rows = self.db.fetchall(
                "SELECT * FROM mcp_tools WHERE server_id = ? ORDER BY tool_name",
                (server_id,),
            )
        else:
            rows = self.db.fetchall("SELECT * FROM mcp_tools ORDER BY server_id, tool_name")
        return [
            {
                "id": r["id"],
                "server_id": r["server_id"],
                "tool_name": r["tool_name"],
                "description": r["description"],
                "input_schema": from_json(r["input_schema_json"], {}),
                "enabled": bool(r["enabled"]),
                "approval_status": r["approval_status"],
                "approved_by": r["approved_by"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def approve_tool(self, tool_id: str, approval_status: str, approved_by: str = "admin") -> dict[str, Any]:
        row = self.db.fetchone("SELECT * FROM mcp_tools WHERE id = ?", (tool_id,))
        if not row:
            raise ValueError(f"MCP tool '{tool_id}' not found")
        self.db.execute(
            "UPDATE mcp_tools SET approval_status = ?, approved_by = ?, updated_at = ? WHERE id = ?",
            (approval_status, approved_by, utc_now_iso(), tool_id),
        )
        updated = self.db.fetchone("SELECT * FROM mcp_tools WHERE id = ?", (tool_id,))
        assert updated is not None
        return {
            "id": updated["id"],
            "server_id": updated["server_id"],
            "tool_name": updated["tool_name"],
            "description": updated["description"],
            "input_schema": from_json(updated["input_schema_json"], {}),
            "enabled": bool(updated["enabled"]),
            "approval_status": updated["approval_status"],
            "approved_by": updated["approved_by"],
            "updated_at": updated["updated_at"],
        }

    def toggle_tool(self, tool_id: str, enabled: bool) -> dict[str, Any]:
        row = self.db.fetchone("SELECT * FROM mcp_tools WHERE id = ?", (tool_id,))
        if not row:
            raise ValueError(f"MCP tool '{tool_id}' not found")
        self.db.execute(
            "UPDATE mcp_tools SET enabled = ?, updated_at = ? WHERE id = ?",
            (1 if enabled else 0, utc_now_iso(), tool_id),
        )
        return self.approve_tool(tool_id, row["approval_status"], row["approved_by"])

    def invoke_tool(
        self,
        server_id_or_name: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        agent_code: str = "mcp_console",
    ) -> dict[str, Any]:
        server = self.get_server(server_id_or_name)
        if not server:
            raise ValueError(f"MCP server '{server_id_or_name}' not found")
        if not server["enabled"]:
            raise PermissionError(f"MCP server '{server['name']}' is disabled")

        tool_row = self.db.fetchone(
            "SELECT * FROM mcp_tools WHERE server_id = ? AND tool_name = ?",
            (server["id"], tool_name),
        )
        if not tool_row:
            raise ValueError(f"MCP tool '{tool_name}' not found on server '{server['name']}'")
        if not tool_row["enabled"]:
            raise PermissionError(f"MCP tool '{tool_name}' is disabled")
        if tool_row["approval_status"] != "approved":
            raise PermissionError(
                f"MCP tool '{tool_name}' requires approval (current status: {tool_row['approval_status']})"
            )

        args = arguments or {}
        t0 = time.perf_counter()
        status = "success"
        result_data: dict[str, Any] = {}
        error_msg: str | None = None
        try:
            if server["transport"] == "stdio":
                responses = self._stdio_rpc(
                    server,
                    [
                        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                        {
                            "jsonrpc": "2.0",
                            "id": 2,
                            "method": "tools/call",
                            "params": {"name": tool_name, "arguments": args},
                        },
                    ],
                )
                call_resp = next((r for r in responses if r.get("id") == 2), None)
                if not call_resp:
                    raise RuntimeError("No response from MCP server")
                if "error" in call_resp:
                    raise RuntimeError(str(call_resp["error"]))
                result_data = call_resp.get("result", {})
            elif server["transport"] == "http":
                call_resp = self._http_rpc(
                    server,
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {"name": tool_name, "arguments": args},
                    },
                )
                if "error" in call_resp:
                    raise RuntimeError(str(call_resp["error"]))
                result_data = call_resp.get("result", {})
            else:
                raise RuntimeError(f"Unsupported transport: {server['transport']}")
        except Exception as exc:
            status = "error"
            error_msg = str(exc)

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        log_id = new_id("mlg")
        self.db.execute(
            """
            INSERT INTO mcp_logs
                (id, server_id, tool_name, agent_code, status, args_json, result_json, error, latency_ms, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                log_id,
                server["id"],
                tool_name,
                agent_code,
                status,
                to_json(args),
                to_json(result_data),
                error_msg,
                latency_ms,
                utc_now_iso(),
            ),
        )
        if status == "error":
            raise RuntimeError(f"MCP tool invocation failed: {error_msg}")
        return {
            "log_id": log_id,
            "server_id": server["id"],
            "server_name": server["name"],
            "tool_name": tool_name,
            "status": status,
            "latency_ms": latency_ms,
            "result": result_data,
        }

    def list_logs(self, server_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        if server_id:
            rows = self.db.fetchall(
                "SELECT * FROM mcp_logs WHERE server_id = ? ORDER BY created_at DESC LIMIT ?",
                (server_id, limit),
            )
        else:
            rows = self.db.fetchall(
                "SELECT * FROM mcp_logs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
        return [
            {
                "id": r["id"],
                "server_id": r["server_id"],
                "tool_name": r["tool_name"],
                "agent_code": r["agent_code"],
                "status": r["status"],
                "arguments": from_json(r["args_json"], {}),
                "result": from_json(r["result_json"], {}),
                "error": r["error"],
                "latency_ms": float(r["latency_ms"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]
