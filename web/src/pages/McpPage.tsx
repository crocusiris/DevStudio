import React, { useEffect, useState } from "react";
import { CheckCircle2, Play, Plug, Plus, RefreshCw, ShieldAlert, Trash2 } from "lucide-react";
import { api } from "../api/client";
import type { McpServer } from "../types/api";

export const McpPage: React.FC = () => {
  const [servers, setServers] = useState<McpServer[]>([]);
  const [logs, setLogs] = useState<Array<Record<string, any>>>([]);
  const [selectedServerId, setSelectedServerId] = useState<string>("");
  const [invokeToolName, setInvokeToolName] = useState<string>("");
  const [invokeArgs, setInvokeArgs] = useState<string>('{"path": "/home/Projects/DevStudio", "max_depth": 1}');
  const [invokeResult, setInvokeResult] = useState<Record<string, any> | null>(null);

  // Add server form
  const [name, setName] = useState("");
  const [transport, setTransport] = useState<"stdio" | "http">("stdio");
  const [command, setCommand] = useState("python3");
  const [argsText, setArgsText] = useState("scripts/mcp_demo_server.py");
  const [url, setUrl] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const reload = async () => {
    const [srvs, lgs] = await Promise.all([api.listMcpServers(), api.listMcpLogs()]);
    setServers(srvs);
    setLogs(lgs);
    if (!selectedServerId && srvs.length > 0) {
      setSelectedServerId(srvs[0].id);
      if (srvs[0].tools.length > 0) setInvokeToolName(srvs[0].tools[0].tool_name);
    }
  };

  useEffect(() => {
    reload().catch((e) => setErr(e.message));
  }, []);

  const handleAddServer = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    setErr(null);
    try {
      await api.createMcpServer({
        name: name.trim(),
        transport,
        command: transport === "stdio" ? command : "",
        args: transport === "stdio" ? argsText.split(/\s+/).filter(Boolean) : [],
        url: transport === "http" ? url : "",
      });
      setName("");
      await reload();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleDiscover = async (id: string) => {
    setBusy(true);
    setErr(null);
    try {
      await api.discoverMcpTools(id);
      await reload();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleInvoke = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedServerId || !invokeToolName) return;
    setBusy(true);
    setErr(null);
    setInvokeResult(null);
    try {
      const parsed = JSON.parse(invokeArgs || "{}");
      const res = await api.invokeMcpTool(selectedServerId, invokeToolName, parsed);
      setInvokeResult(res);
      await reload();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const activeServer = servers.find((s) => s.id === selectedServerId) || servers[0];

  return (
    <div className="space-y-5">
      {err && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{err}</div>}

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        {/* Server list & registration */}
        <div className="space-y-4 xl:col-span-5">
          <div className="surface-card p-5 space-y-3">
            <div className="flex items-center gap-2">
              <Plug className="h-4 w-4 text-brand-500" />
              <h2 className="text-sm font-semibold text-zinc-900">已配置 MCP Servers（{servers.length}）</h2>
            </div>
            <div className="space-y-2.5">
              {servers.map((s) => (
                <div
                  key={s.id}
                  onClick={() => {
                    setSelectedServerId(s.id);
                    if (s.tools.length > 0) setInvokeToolName(s.tools[0].tool_name);
                  }}
                  className={`rounded-xl border p-3.5 cursor-pointer transition-colors ${
                    activeServer?.id === s.id
                      ? "border-brand-300 bg-brand-50/40"
                      : "border-zinc-200/80 bg-white hover:bg-zinc-50"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-semibold text-zinc-900">{s.name}</span>
                        <span className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[10px] text-zinc-600">
                          {s.transport}
                        </span>
                      </div>
                      <p className="mt-0.5 text-xs text-zinc-500">{s.description || s.command || s.url}</p>
                    </div>
                    <div className="flex items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
                      <button
                        type="button"
                        onClick={() => handleDiscover(s.id)}
                        disabled={busy}
                        className="btn-secondary !px-2 !py-1 text-xs"
                        title="发现工具"
                      >
                        <RefreshCw className="h-3.5 w-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={async () => {
                          await api.toggleMcpServer(s.id, !s.enabled);
                          await reload();
                        }}
                        className={`rounded-lg px-2 py-1 text-xs font-medium border ${
                          s.enabled
                            ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                            : "bg-zinc-100 text-zinc-500 border-zinc-200"
                        }`}
                      >
                        {s.enabled ? "已启用" : "已停用"}
                      </button>
                      {s.name !== "devstudio-local-mcp" && (
                        <button
                          type="button"
                          onClick={async () => {
                            await api.deleteMcpServer(s.id);
                            await reload();
                          }}
                          className="btn-ghost !p-1 text-rose-500"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <form onSubmit={handleAddServer} className="surface-card p-5 space-y-3">
            <div className="flex items-center gap-2">
              <Plus className="h-4 w-4 text-brand-500" />
              <h3 className="text-sm font-semibold text-zinc-900">注册新 MCP Server</h3>
            </div>
            <div className="grid grid-cols-2 gap-2.5">
              <input value={name} onChange={(e) => setName(e.target.value)} className="input-field text-xs" placeholder="Server 名称" />
              <select aria-label="MCP 传输方式" value={transport} onChange={(e) => setTransport(e.target.value as any)} className="input-field text-xs">
                <option value="stdio">stdio</option>
                <option value="http">http</option>
              </select>
            </div>
            {transport === "stdio" ? (
              <div className="grid grid-cols-2 gap-2.5">
                <input value={command} onChange={(e) => setCommand(e.target.value)} className="input-field font-mono text-xs" placeholder="command" />
                <input value={argsText} onChange={(e) => setArgsText(e.target.value)} className="input-field font-mono text-xs" placeholder="args" />
              </div>
            ) : (
              <input value={url} onChange={(e) => setUrl(e.target.value)} className="input-field font-mono text-xs" placeholder="http://localhost:9000/rpc" />
            )}
            <button type="submit" disabled={busy} className="btn-secondary w-full text-xs">
              保存 Server 配置
            </button>
          </form>
        </div>

        {/* Tools Governance & Test Invocation */}
        <div className="space-y-4 xl:col-span-7">
          <div className="surface-card p-5 space-y-3">
            <h2 className="text-sm font-semibold text-zinc-900">
              工具审批与启停 — {activeServer?.name ?? "未选择"}
            </h2>
            <div className="space-y-2">
              {(activeServer?.tools || []).map((t) => (
                <div key={t.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-zinc-200/80 p-3">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs font-semibold text-zinc-900">{t.tool_name}</span>
                      {t.approval_status === "approved" ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 border border-emerald-200 px-2 py-0.5 text-[10px] text-emerald-700">
                          <CheckCircle2 className="h-3 w-3" /> approved
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 border border-amber-200 px-2 py-0.5 text-[10px] text-amber-700">
                          <ShieldAlert className="h-3 w-3" /> {t.approval_status}
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-zinc-500 mt-0.5">{t.description}</p>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={async () => {
                        await api.approveMcpTool(t.id, t.approval_status === "approved" ? "pending" : "approved");
                        await reload();
                      }}
                      className="btn-secondary !px-2.5 !py-1 text-xs"
                    >
                      {t.approval_status === "approved" ? "撤销审批" : "批准工具"}
                    </button>
                    <button
                      type="button"
                      onClick={() => setInvokeToolName(t.tool_name)}
                      className="btn-ghost !px-2 !py-1 text-xs text-brand-600"
                    >
                      测试
                    </button>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <form onSubmit={handleInvoke} className="surface-card p-5 space-y-3">
            <div className="flex items-center gap-2">
              <Play className="h-4 w-4 text-brand-500" />
              <h3 className="text-sm font-semibold text-zinc-900">测试调用（受审批策略约束）</h3>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
              <select aria-label="测试调用工具"
                value={invokeToolName}
                onChange={(e) => setInvokeToolName(e.target.value)}
                className="input-field font-mono text-xs"
              >
                {(activeServer?.tools || []).map((t) => (
                  <option key={t.id} value={t.tool_name}>
                    {t.tool_name}
                  </option>
                ))}
              </select>
              <input
                value={invokeArgs}
                onChange={(e) => setInvokeArgs(e.target.value)}
                className="input-field font-mono text-xs sm:col-span-2"
                placeholder='{"path": "."}'
              />
            </div>
            <button type="submit" disabled={busy} className="btn-primary text-xs">
              执行 MCP 工具调用
            </button>
            {invokeResult && (
              <pre className="rounded-xl bg-zinc-950 p-3.5 text-xs font-mono text-zinc-100 overflow-x-auto max-h-56">
                {JSON.stringify(invokeResult, null, 2)}
              </pre>
            )}
          </form>

          <div className="surface-card p-5 space-y-2.5">
            <h3 className="text-sm font-semibold text-zinc-900">调用追踪日志（最近 {logs.length} 条）</h3>
            <div className="max-h-48 overflow-y-auto space-y-1.5 font-mono text-xs">
              {logs.map((l) => (
                <div key={l.id} className="flex items-center justify-between rounded-lg bg-zinc-50 px-3 py-1.5">
                  <span>
                    <span className={l.status === "success" ? "text-emerald-600" : "text-rose-600"}>{l.status}</span> ·{" "}
                    {l.tool_name} ({l.latency_ms}ms)
                  </span>
                  <span className="text-zinc-400">{String(l.created_at).slice(11, 19)}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
