import React, { useEffect, useState } from "react";
import { Cpu, GitCommitVertical, Plus, Save } from "lucide-react";
import { api } from "../api/client";
import type { LlmAgentConfig, LlmPrompt, LlmTrace } from "../types/api";

export const LlmPage: React.FC = () => {
  const [summary, setSummary] = useState<Record<string, any> | null>(null);
  const [configs, setConfigs] = useState<LlmAgentConfig[]>([]);
  const [prompts, setPrompts] = useState<LlmPrompt[]>([]);
  const [traces, setTraces] = useState<LlmTrace[]>([]);
  const [editingAgent, setEditingAgent] = useState<string>("");
  const [primaryModel, setPrimaryModel] = useState("local-heuristic-v1");
  const [fallbacks, setFallbacks] = useState("local-heuristic-v2, local-heuristic-v1");
  const [abEnabled, setAbEnabled] = useState(false);
  const [abModel, setAbModel] = useState("local-heuristic-v2");
  const [abRatio, setAbRatio] = useState(0.3);

  // Prompt version form
  const [promptCode, setPromptCode] = useState("reviewer_default");
  const [promptAgent, setPromptAgent] = useState("reviewer");
  const [sysPrompt, setSysPrompt] = useState("You are DevStudio Reviewer v2. Always prioritize security & test gaps.");
  const [promptNotes, setPromptNotes] = useState("增强测试缺口检测");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const reload = async () => {
    const [sum, cfgs, prms, trcs] = await Promise.all([
      api.getLlmSummary(),
      api.listLlmConfigs(),
      api.listLlmPrompts(),
      api.listLlmTraces(),
    ]);
    setSummary(sum);
    setConfigs(cfgs);
    setPrompts(prms);
    setTraces(trcs);
    if (!editingAgent && cfgs.length > 0) {
      selectConfig(cfgs[0]);
    }
  };

  const selectConfig = (c: LlmAgentConfig) => {
    setEditingAgent(c.agent_code);
    setPrimaryModel(c.primary_model);
    setFallbacks(c.fallback_models.join(", "));
    setAbEnabled(c.ab_enabled);
    setAbModel(c.ab_variant_model || "local-heuristic-v2");
    setAbRatio(c.ab_traffic_ratio);
  };

  useEffect(() => {
    reload().catch((e) => setErr(e.message));
  }, []);

  const handleSaveConfig = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editingAgent) return;
    setErr(null);
    try {
      await api.updateLlmConfig(editingAgent, {
        primary_model: primaryModel,
        fallback_models: fallbacks.split(",").map((s) => s.trim()).filter(Boolean),
        ab_enabled: abEnabled,
        ab_variant_model: abModel,
        ab_traffic_ratio: Number(abRatio),
      });
      setMsg(`已更新 Agent [${editingAgent}] 模型路由与 A/B 配置。`);
      await reload();
    } catch (e: any) {
      setErr(e.message);
    }
  };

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
      {err && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{err}</div>}
      {msg && <div className="rounded-xl border border-brand-200 bg-brand-50 px-4 py-2.5 text-xs text-brand-800">{msg}</div>}

      {/* KPI Cards */}
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        {[
          { label: "总调用次数", value: summary?.total_calls ?? 0 },
          { label: "成功率", value: `${((summary?.success_rate ?? 1) * 100).toFixed(1)}%` },
          { label: "Fallback 触发率", value: `${((summary?.fallback_rate ?? 0) * 100).toFixed(1)}%` },
          { label: "累计 Token", value: (summary?.total_tokens ?? 0).toLocaleString() },
          { label: "累计成本 (USD)", value: `$${Number(summary?.total_cost_usd ?? 0).toFixed(5)}` },
        ].map((k) => (
          <div key={k.label} className="surface-card p-4">
            <div className="text-xs text-zinc-500">{k.label}</div>
            <div className="mt-1 font-mono text-xl font-semibold text-zinc-950">{k.value}</div>
          </div>
        ))}
      </div>

      {/* Per-Agent Routing + Prompt Versioning */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        <div className="surface-card p-5 xl:col-span-6 space-y-4">
          <div className="flex items-center gap-2">
            <Cpu className="h-4 w-4 text-brand-500" />
            <h2 className="text-sm font-semibold text-zinc-900">按 Agent 模型路由、Fallback 与 A/B Test</h2>
          </div>

          <div className="flex flex-wrap gap-1.5">
            {configs.map((c) => (
              <button
                key={c.agent_code}
                type="button"
                onClick={() => selectConfig(c)}
                className={`rounded-lg border px-2.5 py-1 text-xs font-mono pressable ${
                  editingAgent === c.agent_code
                    ? "border-brand-300 bg-brand-50 text-brand-700 font-semibold"
                    : "border-zinc-200 bg-white text-zinc-600 hover:bg-zinc-50"
                }`}
              >
                {c.agent_code}
                {c.ab_enabled ? " · A/B" : ""}
              </button>
            ))}
          </div>

          <form onSubmit={handleSaveConfig} className="space-y-3 border-t border-zinc-100 pt-3">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label htmlFor="primary-model" className="block text-xs text-zinc-600 mb-1">Primary Model</label>
                <input id="primary-model" value={primaryModel} onChange={(e) => setPrimaryModel(e.target.value)} className="input-field font-mono text-xs" />
              </div>
              <div>
                <label htmlFor="fallback-models" className="block text-xs text-zinc-600 mb-1">Fallback Chain（逗号分隔）</label>
                <input id="fallback-models" value={fallbacks} onChange={(e) => setFallbacks(e.target.value)} className="input-field font-mono text-xs" />
              </div>
            </div>

            <div className="rounded-xl border border-zinc-200/80 bg-zinc-50/50 p-3 space-y-2.5">
              <label className="inline-flex items-center gap-2 text-xs font-medium text-zinc-800 cursor-pointer">
                <input
                  type="checkbox"
                  checked={abEnabled}
                  onChange={(e) => setAbEnabled(e.target.checked)}
                  className="rounded border-zinc-300 text-brand-500"
                />
                启用 A/B 分流实验
              </label>
              {abEnabled && (
                <div className="grid grid-cols-2 gap-2.5">
                  <div>
                    <label className="block text-[11px] text-zinc-500 mb-1">Variant B 模型</label>
                    <input aria-label="A/B 实验模型" value={abModel} onChange={(e) => setAbModel(e.target.value)} className="input-field font-mono text-xs" />
                  </div>
                  <div>
                    <label className="block text-[11px] text-zinc-500 mb-1">B 流量比例 (0~1)</label>
                    <input
                      type="number"
                      step={0.1}
                      min={0}
                      max={1}
                      value={abRatio}
                      onChange={(e) => setAbRatio(Number(e.target.value))}
                      className="input-field font-mono text-xs"
                    />
                  </div>
                </div>
              )}
            </div>

            <button type="submit" className="btn-primary text-xs">
              <Save className="h-3.5 w-3.5" /> 保存 [{editingAgent}] 路由配置
            </button>
          </form>
        </div>

        {/* Prompt Versions */}
        <div className="surface-card p-5 xl:col-span-6 space-y-4">
          <div className="flex items-center gap-2">
            <GitCommitVertical className="h-4 w-4 text-brand-500" />
            <h2 className="text-sm font-semibold text-zinc-900">Prompt 版本管理</h2>
          </div>

          <form onSubmit={handleCreatePrompt} className="space-y-2.5">
            <div className="grid grid-cols-2 gap-2.5">
              <input value={promptCode} onChange={(e) => setPromptCode(e.target.value)} className="input-field font-mono text-xs" placeholder="prompt_code" />
              <input value={promptAgent} onChange={(e) => setPromptAgent(e.target.value)} className="input-field font-mono text-xs" placeholder="agent_code" />
            </div>
            <textarea aria-label="系统提示词" rows={2} value={sysPrompt} onChange={(e) => setSysPrompt(e.target.value)} className="input-field text-xs" />
            <div className="flex gap-2">
              <input value={promptNotes} onChange={(e) => setPromptNotes(e.target.value)} className="input-field text-xs" placeholder="变更备注" />
              <button type="submit" className="btn-secondary shrink-0 text-xs">
                <Plus className="h-3.5 w-3.5" /> 发布新版本
              </button>
            </div>
          </form>

          <div tabIndex={0} role="region" aria-label="提示词版本" className="max-h-56 overflow-y-auto divide-y divide-zinc-100 border-t border-zinc-100 pt-2">
            {prompts.slice(0, 14).map((p) => (
              <div key={p.id} className="flex items-center justify-between gap-2 py-2 text-xs">
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="font-mono font-semibold text-zinc-900">{p.prompt_code}</span>
                    <span className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[10px]">v{p.version}</span>
                    {p.is_active && (
                      <span className="rounded-full bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 text-[10px] text-emerald-700">
                        active
                      </span>
                    )}
                  </div>
                  <p className="truncate text-[11px] text-zinc-500">{p.system_prompt}</p>
                </div>
                {!p.is_active && (
                  <button
                    type="button"
                    onClick={async () => {
                      await api.activateLlmPrompt(p.prompt_code, p.version);
                      await reload();
                    }}
                    className="btn-secondary !px-2 !py-1 text-[11px] shrink-0"
                  >
                    切换激活
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Traces Table */}
      <div className="surface-card overflow-hidden">
        <div className="border-b border-zinc-100 px-5 py-3.5">
          <h3 className="text-sm font-semibold text-zinc-900">LLM 调用 Traces（最近 {traces.length} 条）</h3>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-zinc-50/80 text-zinc-500 border-b border-zinc-100">
              <tr>
                <th className="px-4 py-2.5">Agent</th>
                <th className="px-4 py-2.5">Prompt</th>
                <th className="px-4 py-2.5">实际模型</th>
                <th className="px-4 py-2.5">A/B</th>
                <th className="px-4 py-2.5">Fallback</th>
                <th className="px-4 py-2.5">Tokens (In/Out)</th>
                <th className="px-4 py-2.5">Cost</th>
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
                    {t.fallback_used ? (
                      <span className="rounded bg-amber-50 border border-amber-200 px-1.5 py-0.5 text-[10px] text-amber-700">
                        fallback
                      </span>
                    ) : (
                      <span className="text-zinc-400">-</span>
                    )}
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
        </div>
      </div>
    </div>
  );
};
