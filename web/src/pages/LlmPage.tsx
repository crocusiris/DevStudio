import React, { useEffect, useState } from "react";
import { GitCommitVertical, Plus } from "lucide-react";
import { ModelRouting } from "../components/ModelRouting";
import { api } from "../api/client";
import type { LlmAgentConfig, LlmPrompt, LlmProviders, LlmTrace } from "../types/api";

export const LlmPage: React.FC = () => {
  const [summary, setSummary] = useState<Record<string, any> | null>(null);
  const [configs, setConfigs] = useState<LlmAgentConfig[]>([]);
  const [prompts, setPrompts] = useState<LlmPrompt[]>([]);
  const [traces, setTraces] = useState<LlmTrace[]>([]);
  const [providers, setProviders] = useState<LlmProviders | null>(null);
  const [tab, setTab] = useState("模型路由");

  // Prompt version form
  const [promptCode, setPromptCode] = useState("reviewer_default");
  const [promptAgent, setPromptAgent] = useState("reviewer");
  const [sysPrompt, setSysPrompt] = useState("You are DevStudio Reviewer v2. Always prioritize security & test gaps.");
  const [promptNotes, setPromptNotes] = useState("增强测试缺口检测");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const reload = async () => {
    const [sum, cfgs, prms, trcs, connections] = await Promise.all([
      api.getLlmSummary(),
      api.listLlmConfigs(),
      api.listLlmPrompts(),
      api.listLlmTraces(),
      api.getLlmProviders(),
    ]);
    setSummary(sum);
    setConfigs(cfgs);
    setPrompts(prms);
    setTraces(trcs);
    setProviders(connections);
  };

  useEffect(() => {
    reload().catch((e) => setErr(e.message));
  }, []);

  const handleCreatePrompt = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    try {
      const created = await api.createLlmPrompt({
        prompt_code: promptCode,
        agent_code: promptAgent,
        system_prompt: sysPrompt,
        notes: promptNotes,
      });
      setMsg(`已发布 ${created.prompt_code} v${created.version} 并自动设为激活版本。`);
      await reload();
    } catch (e: any) {
      setErr(e.message);
    }
  };

  return (
    <div className="space-y-5">
      <div className="flex gap-5 border-b border-zinc-200 pb-2" role="group" aria-label="模型管理">
        {["模型路由", "提示词版本", "调用记录"].map(label =>
          <button key={label} className="mode-tab" aria-pressed={tab === label} onClick={() => { setTab(label); setMsg(null); }}>{label}</button>
        )}
      </div>
      {tab === "模型路由" && providers && <ModelRouting providers={providers} configs={configs}
        onSaved={saved => setConfigs(list => list.map(item => item.agent_code === saved.agent_code ? saved : item))}/>}
      {err && <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{err}</div>}
      {msg && <div role="status" className="rounded-xl border border-brand-200 bg-brand-50 px-4 py-2.5 text-xs text-brand-800">{msg}</div>}

      {tab === "提示词版本" && (
        <div className="surface-card space-y-4 p-5">
          <div className="flex items-center gap-2">
            <GitCommitVertical className="h-4 w-4 text-brand-500" />
            <h2 className="text-sm font-semibold text-zinc-900">提示词版本管理</h2>
          </div>

          <form onSubmit={handleCreatePrompt} className="space-y-2.5">
            <div className="grid grid-cols-2 gap-2.5">
              <input value={promptCode} onChange={(e) => setPromptCode(e.target.value)} className="input-field font-mono text-xs" aria-label="提示词标识" placeholder="prompt_code" required />
              <input value={promptAgent} onChange={(e) => setPromptAgent(e.target.value)} className="input-field font-mono text-xs" aria-label="Agent 标识" placeholder="agent_code" required />
            </div>
            <textarea aria-label="系统提示词" rows={4} required value={sysPrompt} onChange={(e) => setSysPrompt(e.target.value)} className="input-field text-xs" />
            <div className="flex gap-2">
              <input value={promptNotes} onChange={(e) => setPromptNotes(e.target.value)} className="input-field text-xs" aria-label="变更备注" placeholder="变更备注" />
              <button type="submit" className="btn-secondary shrink-0 text-xs">
                <Plus className="h-3.5 w-3.5" /> 发布新版本
              </button>
            </div>
          </form>

          <div tabIndex={0} role="region" aria-label="提示词版本" className="max-h-96 overflow-y-auto divide-y divide-zinc-100 border-t border-zinc-100 pt-2">
            {prompts.map((p) => (
              <div key={p.id} className="flex items-center justify-between gap-2 py-2 text-xs">
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="font-mono font-semibold text-zinc-900">{p.prompt_code}</span>
                    <span className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[10px]">v{p.version}</span>
                    {p.is_active && (
                      <span className="rounded-full bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 text-[10px] text-emerald-700">
                        使用中
                      </span>
                    )}
                  </div>
                  <p className="truncate text-[11px] text-zinc-500">{p.system_prompt}</p>
                </div>
                {!p.is_active && (
                  <button
                    type="button"
                    onClick={async () => {
                      try {
                        await api.activateLlmPrompt(p.prompt_code, p.version);
                        setMsg(`已启用 ${p.prompt_code} v${p.version}。`);
                        setErr(null);
                        await reload();
                      } catch (error) {
                        setErr(error instanceof Error ? error.message : "启用失败");
                      }
                    }}
                    className="btn-secondary !px-2 !py-1 text-[11px] shrink-0"
                  >
                    启用
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
      {tab === "调用记录" && <>
      <p className="text-xs text-zinc-500">统计最近 500 次调用，包含本地分析。Token 和费用为本地估算。</p>
      {/* KPI Cards */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        {[
          { label: "调用次数", value: summary?.total_calls ?? 0 },
          { label: "成功率", value: `${((summary?.success_rate ?? 1) * 100).toFixed(1)}%` },
          { label: "回退率", value: `${((summary?.fallback_rate ?? 0) * 100).toFixed(1)}%` },
          { label: "预估 Token", value: (summary?.total_tokens ?? 0).toLocaleString() },
          { label: "预估费用 (USD)", value: `$${Number(summary?.total_cost_usd ?? 0).toFixed(5)}` },
        ].map((k) => (
          <div key={k.label} className="surface-card p-4">
            <div className="text-xs text-zinc-500">{k.label}</div>
            <div className="mt-1 font-mono text-xl font-semibold text-zinc-950">{k.value}</div>
          </div>
        ))}
      </div>


      <div className="surface-card overflow-hidden">
        <div className="border-b border-zinc-100 px-5 py-3.5">
          <h3 className="text-sm font-semibold text-zinc-900">最近调用（{traces.length} 条）</h3>
        </div>
        {!traces.length ? <p className="p-5 text-sm text-zinc-500">暂无记录。运行任务后可查看模型和回退原因。</p> : <div tabIndex={0} role="region" aria-label="调用明细" className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-zinc-50/80 text-zinc-500 border-b border-zinc-100">
              <tr>
                <th className="px-4 py-2.5">Agent</th>
                <th className="px-4 py-2.5">Prompt</th>
                <th className="px-4 py-2.5">实际模型</th>
                <th className="px-4 py-2.5">A/B</th>
                <th className="px-4 py-2.5">状态</th>
                <th className="px-4 py-2.5">Token (入/出)</th>
                <th className="px-4 py-2.5">预估费用</th>
                <th className="px-4 py-2.5">耗时</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100 font-mono">
              {traces.map((t) => (
                <tr key={t.id} className="hover:bg-zinc-50/60">
                  <td className="px-4 py-2 font-medium text-zinc-900">{t.agent_code}</td>
                  <td className="px-4 py-2 text-zinc-600">
                    {t.prompt_code} v{t.prompt_version}
                  </td>
                  <td className="px-4 py-2 text-zinc-800">{t.model}</td>
                  <td className="px-4 py-2">{t.ab_variant}</td>
                  <td className="px-4 py-2">
                    {t.status === "error" || t.fallback_used ?
                      <details className="min-w-14">
                        <summary className="cursor-pointer text-amber-800">{t.status === "error" ? "失败" : "回退"}</summary>
                        <span className="block min-w-36 break-all py-1">{t.requested_model} · {t.error}</span>
                      </details> : <span className="text-emerald-700">成功</span>}
                  </td>
                  <td className="px-4 py-2">
                    {t.input_tokens}/{t.output_tokens}
                  </td>
                  <td className="px-4 py-2">${t.cost_usd.toFixed(5)}</td>
                  <td className="px-4 py-2">{t.latency_ms}ms</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>}
      </div>
      </>}
    </div>
  );
};
