import React, { useEffect, useState } from "react";
import { AlertTriangle, Brain, Check, Clock, RefreshCw, Sparkles, Trash2, X } from "lucide-react";
import { api } from "../api/client";
import type { MemoryAuditLog, MemoryCandidate, MemoryItem } from "../types/api";

export const MemoryPage: React.FC = () => {
  const [scopeType, setScopeType] = useState<"user" | "project" | "team">("project");
  const [scopeId, setScopeId] = useState("default");
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [extractText, setExtractText] = useState(
    "架构决策：所有数据库写操作必须使用参数化 SQL，禁止字符串拼接。\n我偏好在 PR 风险报告中优先展示高危调用链与测试缺口。"
  );
  const [useLlm, setUseLlm] = useState(false);

  const [candidates, setCandidates] = useState<MemoryCandidate[]>([]);
  const [memories, setMemories] = useState<MemoryItem[]>([]);
  const [audits, setAudits] = useState<MemoryAuditLog[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const reload = async () => {
    const [cands, mems, logs] = await Promise.all([
      api.listMemoryCandidates("pending"),
      api.listMemories({
        scope_type: scopeType,
        scope_id: scopeId || undefined,
        status: statusFilter || undefined,
      }),
      api.listMemoryAudit(),
    ]);
    setCandidates(cands);
    setMemories(mems);
    setAudits(logs);
  };

  useEffect(() => {
    reload().catch((e) => setErr(e.message));
  }, [scopeType, scopeId, statusFilter]);

  const handleExtract = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    setMsg(null);
    try {
      const created = await api.extractMemory({
        text: extractText,
        scope_type: scopeType,
        scope_id: scopeId || "default",
        use_llm: useLlm,
      });
      setMsg(`提取出 ${created.length} 条候选记忆，请人工确认后入库。`);
      await reload();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleReview = async (id: string, action: "confirm" | "reject") => {
    setBusy(true);
    setErr(null);
    try {
      await api.reviewMemoryCandidate(id, { reviewer: "developer", action, replace_conflict: true });
      setMsg(action === "confirm" ? "候选记忆已确认并同步到受控 RAG。" : "已拒绝该候选记忆。");
      await reload();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleExpireSweep = async (simulateDays = 0) => {
    setBusy(true);
    setErr(null);
    try {
      const asOf =
        simulateDays > 0
          ? new Date(Date.now() + simulateDays * 24 * 3600 * 1000).toISOString()
          : undefined;
      const res = await api.expireMemorySweep(asOf);
      setMsg(`过期复核扫描完成：共标记 ${res.expired_count} 条超期偏好为 expired（已退出检索，审计保留）。`);
      await reload();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleRefresh = async (id: string) => {
    await api.refreshMemory(id);
    setMsg("记忆已刷新（重新激活并顺延 90 天复核期）。");
    await reload();
  };

  const handleDelete = async (id: string) => {
    await api.deleteMemory(id);
    setMsg("记忆已软删除并退出检索，审计记录保留。");
    await reload();
  };

  const statusBadge = (status: string) => {
    if (status === "active") return "bg-emerald-50 text-emerald-700 border-emerald-200";
    if (status === "expired") return "bg-amber-50 text-amber-700 border-amber-200";
    if (status === "superseded") return "bg-zinc-100 text-zinc-600 border-zinc-200";
    return "bg-rose-50 text-rose-700 border-rose-200";
  };

  return (
    <div className="space-y-5">
      {err && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{err}</div>}
      {msg && (
        <div className="rounded-xl border border-brand-200 bg-brand-50/70 px-4 py-2.5 text-xs text-brand-800">
          {msg}
        </div>
      )}

      {/* Scope & Lifecycle Controls */}
      <div className="surface-card p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <span className="text-xs font-medium text-zinc-500">权限隔离 Scope:</span>
          <select aria-label="记忆范围类型"
            value={scopeType}
            onChange={(e) => setScopeType(e.target.value as any)}
            className="input-field !w-32 text-xs"
          >
            <option value="project">project</option>
            <option value="team">team</option>
            <option value="user">user</option>
          </select>
          <input aria-label="记忆范围 ID"
            value={scopeId}
            onChange={(e) => setScopeId(e.target.value)}
            className="input-field !w-36 font-mono text-xs"
            placeholder="scope_id"
          />
          <select aria-label="记忆状态"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="input-field !w-32 text-xs"
          >
            <option value="">全部状态</option>
            <option value="active">active</option>
            <option value="expired">expired</option>
            <option value="superseded">superseded</option>
            <option value="deleted">deleted</option>
          </select>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button type="button" onClick={() => handleExpireSweep(0)} disabled={busy} className="btn-secondary text-xs">
            <Clock className="h-3.5 w-3.5" />
            立即执行到期扫描
          </button>
          <button
            type="button"
            onClick={() => handleExpireSweep(95)}
            disabled={busy}
            className="btn-secondary text-xs"
            title="模拟 95 天后检查 90 天衰减策略"
          >
            模拟 +95 天过期复核
          </button>
        </div>
      </div>

      {/* Extraction & Candidate Queue */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        <form onSubmit={handleExtract} className="surface-card p-5 xl:col-span-5 space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-brand-500" />
              <h2 className="text-sm font-semibold text-zinc-900">候选记忆提取</h2>
            </div>
            <label className="inline-flex items-center gap-1.5 text-xs text-zinc-600 cursor-pointer">
              <input
                type="checkbox"
                checked={useLlm}
                onChange={(e) => setUseLlm(e.target.checked)}
                className="rounded border-zinc-300 text-brand-500"
              />
              LLM 辅助提取
            </label>
          </div>
          <p className="text-xs text-zinc-500">
            稳定规则/架构决策永久保留；普通偏好进入 90 天复核期，到期自动标记为 expired 并退出检索。
          </p>
          <textarea
            rows={5}
            value={extractText}
            onChange={(e) => setExtractText(e.target.value)}
            className="input-field text-xs"
            placeholder="粘贴对话片段、代码评审结论或团队规范..."
          />
          <button type="submit" disabled={busy} className="btn-primary w-full">
            提取候选记忆并检测冲突
          </button>
        </form>

        <div className="surface-card p-5 xl:col-span-7 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-zinc-900">待人工确认队列（{candidates.length}）</h2>
          </div>
          {candidates.length === 0 ? (
            <div className="rounded-xl border border-dashed border-zinc-200 py-10 text-center text-xs text-zinc-400">
              暂无待确认的候选记忆
            </div>
          ) : (
            <div className="space-y-2.5 max-h-[290px] overflow-y-auto pr-1">
              {candidates.map((c) => (
                <div key={c.id} className="rounded-xl border border-zinc-200/80 p-3 space-y-2 bg-zinc-50/40">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 text-[11px]">
                      <span className="rounded bg-zinc-900 px-1.5 py-0.5 font-mono text-white">{c.category}</span>
                      <span className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-zinc-600">
                        {c.scope_type}:{c.scope_id}
                      </span>
                      <span className="rounded bg-brand-50 px-1.5 py-0.5 font-mono text-brand-700">
                        质量分 {c.quality_score.toFixed(2)}
                      </span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => handleReview(c.id, "confirm")}
                        className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-emerald-700 pressable"
                      >
                        <Check className="h-3.5 w-3.5" /> 确认入库
                      </button>
                      <button
                        type="button"
                        onClick={() => handleReview(c.id, "reject")}
                        className="inline-flex items-center gap-1 rounded-lg border border-zinc-200 bg-white px-2 py-1 text-xs text-zinc-600 hover:bg-zinc-100 pressable"
                      >
                        <X className="h-3.5 w-3.5" /> 拒绝
                      </button>
                    </div>
                  </div>
                  <p className="text-xs text-zinc-800">{c.content}</p>
                  {c.conflict_memory_id && (
                    <div className="flex items-start gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-800">
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                      <span>检测到冲突（确认将自动替换旧记忆）：{c.conflict_summary}</span>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Memories Table */}
      <div className="surface-card overflow-hidden">
        <div className="flex items-center justify-between border-b border-zinc-100 px-5 py-3.5">
          <div className="flex items-center gap-2">
            <Brain className="h-4 w-4 text-brand-500" />
            <h3 className="text-sm font-semibold text-zinc-900">
              长期记忆库（{scopeType}:{scopeId || "*"} · {memories.length} 条）
            </h3>
          </div>
        </div>
        <div className="divide-y divide-zinc-100">
          {memories.length === 0 ? (
            <div className="py-10 text-center text-xs text-zinc-400">当前 Scope 下暂无记忆记录</div>
          ) : (
            memories.map((m) => (
              <div key={m.id} className="flex flex-wrap items-start justify-between gap-3 px-5 py-3.5 hover:bg-zinc-50/50">
                <div className="space-y-1 flex-1 min-w-[260px]">
                  <div className="flex flex-wrap items-center gap-2 text-[11px]">
                    <span className={`rounded-full border px-2 py-0.5 font-medium ${statusBadge(m.status)}`}>
                      {m.status}
                    </span>
                    <span className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-zinc-700">{m.category}</span>
                    <span className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-zinc-500">
                      {m.lifecycle_policy === "permanent" ? "永久保留" : "90 天复核"}
                    </span>
                    {m.review_due_at && (
                      <span className="text-zinc-400 font-mono">复核日: {m.review_due_at.slice(0, 10)}</span>
                    )}
                  </div>
                  <p className="text-sm text-zinc-800">{m.content}</p>
                </div>
                <div className="flex items-center gap-1.5">
                  {m.status !== "deleted" && (
                    <button
                      type="button"
                      onClick={() => handleRefresh(m.id)}
                      className="btn-secondary !px-2.5 !py-1 text-xs"
                      title="刷新/重新激活"
                    >
                      <RefreshCw className="h-3.5 w-3.5" /> 刷新
                    </button>
                  )}
                  {m.status !== "deleted" && (
                    <button
                      type="button"
                      onClick={() => handleDelete(m.id)}
                      className="btn-ghost !px-2 !py-1 text-xs text-rose-600 hover:bg-rose-50"
                      title="删除（保留审计）"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </div>
              </div>
            ))
          )}
        </div>
      </div>

      {/* Audit Log */}
      <div className="surface-card p-5 space-y-3">
        <h3 className="text-sm font-semibold text-zinc-900">生命周期审计日志（最近 {audits.length} 条）</h3>
        <div className="max-h-52 overflow-y-auto space-y-1.5 font-mono text-xs">
          {audits.map((a) => (
            <div key={a.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-zinc-50 px-3 py-1.5">
              <span>
                <span className="text-brand-600 font-semibold">{a.action}</span> · {a.memory_id} · actor={a.actor}
              </span>
              <span className="text-zinc-400">{a.created_at.slice(0, 19).replace("T", " ")}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
