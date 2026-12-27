import React, { useEffect, useState } from "react";
import { BarChart3, Download, Play, Plus, Trash2 } from "lucide-react";
import { api } from "../api/client";
import type { BenchmarkRun, RagGoldSet } from "../types/api";

export const BenchmarkPage: React.FC = () => {
  const [collection, setCollection] = useState("gold_chunking");
  const [topK, setTopK] = useState(3);
  const [suite, setSuite] = useState<"rag" | "llm" | "workflow" | "mcp" | "multi_agent" | "all">("rag");
  const [goldSets, setGoldSets] = useState<RagGoldSet[]>([]);
  const [runs, setRuns] = useState<BenchmarkRun[]>([]);
  const [latestRun, setLatestRun] = useState<BenchmarkRun | null>(null);

  // Add Gold Set form
  const [gsName, setGsName] = useState("");
  const [gsQuery, setGsQuery] = useState("");
  const [gsSources, setGsSources] = useState("");
  const [gsKeywords, setGsKeywords] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const reload = async () => {
    const [gs, rns] = await Promise.all([api.listGoldSets(collection || undefined), api.listBenchmarkRuns()]);
    setGoldSets(gs);
    setRuns(rns);
    if (!latestRun && rns.length > 0) setLatestRun(rns[0]);
  };

  useEffect(() => {
    reload().catch((e) => setErr(e.message));
  }, [collection]);

  const handleLoadDefault = async () => {
    setBusy(true);
    setErr(null);
    try {
      const res = await api.loadDefaultGoldSet(collection || "gold_chunking");
      setMsg(
        `已加载默认切分 Gold Set（覆盖 Markdown/Java/Python/部署文本）：文档 ${res.documents_ingested ?? 4}，评测集 ${res.gold_sets_loaded ?? 0} 条。`
      );
      await reload();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleAddGoldSet = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!gsName.trim() || !gsQuery.trim()) return;
    setBusy(true);
    setErr(null);
    try {
      await api.createGoldSet({
        name: gsName.trim(),
        collection: collection || "gold_chunking",
        query: gsQuery.trim(),
        expected_sources: gsSources.split(",").map((s) => s.trim()).filter(Boolean),
        expected_keywords: gsKeywords.split(",").map((s) => s.trim()).filter(Boolean),
      });
      setGsName("");
      setGsQuery("");
      setGsSources("");
      setGsKeywords("");
      await reload();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleRun = async () => {
    setBusy(true);
    setErr(null);
    try {
      const res = await api.runBenchmark({ suite, collection: collection || "gold_chunking", top_k: topK });
      setLatestRun(res);
      setMsg(`Benchmark [${suite}] 运行完成。`);
      await reload();
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const ragMetrics = latestRun?.summary?.rag;
  const team = latestRun?.summary?.multi_agent;

  return (
    <div className="space-y-5">
      {err && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{err}</div>}
      {msg && <div className="rounded-xl border border-brand-200 bg-brand-50 px-4 py-2.5 text-xs text-brand-800">{msg}</div>}

      {/* Runner Bar */}
      <div className="surface-card p-5 flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-wrap items-end gap-3">
          <div>
            <label htmlFor="benchmark-suite" className="block text-xs font-medium text-zinc-600 mb-1">评测套件</label>
            <select id="benchmark-suite" value={suite} onChange={(e) => setSuite(e.target.value as any)} className="input-field !w-44 text-xs">
              <option value="rag">RAG (Gold Set)</option>
              <option value="llm">LLM (Fallback & Trace)</option>
              <option value="workflow">Workflow (LangGraph 编译)</option>
              <option value="mcp">MCP (工具发现与调用)</option>
              <option value="multi_agent">多智能体协作</option>
              <option value="all">全量 5 维评测 (All)</option>
            </select>
          </div>
          <div>
            <label htmlFor="benchmark-collection" className="block text-xs font-medium text-zinc-600 mb-1">RAG Collection</label>
            <input id="benchmark-collection" value={collection} onChange={(e) => setCollection(e.target.value)} className="input-field !w-44 font-mono text-xs" />
          </div>
          <div>
            <label htmlFor="benchmark-top-k" className="block text-xs font-medium text-zinc-600 mb-1">Top K</label>
            <input id="benchmark-top-k" type="number" min={1} max={10} value={topK} onChange={(e) => setTopK(Number(e.target.value))} className="input-field !w-20 text-center text-xs" />
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button type="button" onClick={handleLoadDefault} disabled={busy} className="btn-secondary text-xs">
            <Download className="h-3.5 w-3.5" /> 加载默认切分 Gold Set
          </button>
          <button type="button" onClick={handleRun} disabled={busy} className="btn-primary text-xs">
            <Play className="h-3.5 w-3.5" /> 运行 Benchmark
          </button>
        </div>
      </div>

      {Array.isArray(team?.roles) && (
        <section aria-label="智能体协作评测" className="surface-card grid grid-cols-2 gap-4 p-5 sm:grid-cols-4">
          {[
            ["参与角色", team.roles.length],
            ["报告收录上游意见", `${team.messages_in_report} / ${team.upstream_messages}`],
            ["发起复核", team.challenges],
            ["工具调用", team.tool_calls],
          ].map(([title, value]) => (
            <div key={title}>
              <div className="text-xs text-zinc-600">{title}</div>
              <div className="mt-1 text-xl font-semibold tabular-nums">{value}</div>
            </div>
          ))}
        </section>
      )}

      {/* RAG Metrics Spotlight */}
      {ragMetrics && (
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          {[
            { label: "Recall@K", val: ragMetrics.recall_at_k },
            { label: "Precision@K", val: ragMetrics.precision_at_k },
            { label: "MRR", val: ragMetrics.mrr },
            { label: "Chunk Hit Rate", val: ragMetrics.chunk_hit_rate },
          ].map((m) => (
            <div key={m.label} className="surface-card p-4">
              <div className="text-xs text-zinc-500">{m.label}</div>
              <div className="mt-1 font-mono text-2xl font-semibold text-zinc-950">
                {typeof m.val === "number" ? m.val.toFixed(2) : "-"}
              </div>
              <div className="mt-2 h-1.5 w-full rounded-full bg-zinc-100 overflow-hidden">
                <div
                  className="h-full rounded-full bg-brand-500"
                  style={{ width: `${Math.min(100, Math.round((Number(m.val) || 0) * 100))}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Gold Set Management + Latest Run Result */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        <div className="surface-card p-5 xl:col-span-6 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-zinc-900">Chunk Gold Set 管理（{goldSets.length} 条）</h2>
          </div>

          <form onSubmit={handleAddGoldSet} className="space-y-2.5 rounded-xl border border-zinc-200/80 bg-zinc-50/50 p-3.5">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <input value={gsName} onChange={(e) => setGsName(e.target.value)} className="input-field text-xs" placeholder="用例名称" />
              <input value={gsSources} onChange={(e) => setGsSources(e.target.value)} className="input-field font-mono text-xs" placeholder="期望来源文件（逗号分隔）" />
            </div>
            <input value={gsQuery} onChange={(e) => setGsQuery(e.target.value)} className="input-field text-xs" placeholder="检索 Query" />
            <div className="flex gap-2">
              <input value={gsKeywords} onChange={(e) => setGsKeywords(e.target.value)} className="input-field text-xs" placeholder="期望命中关键词（逗号分隔）" />
              <button type="submit" disabled={busy} className="btn-secondary shrink-0 text-xs">
                <Plus className="h-3.5 w-3.5" /> 新增 Gold Set
              </button>
            </div>
          </form>

          <div className="max-h-72 overflow-y-auto divide-y divide-zinc-100">
            {goldSets.length === 0 ? (
              <div className="py-8 text-center text-xs text-zinc-400">
                当前 Collection 暂无 Gold Set，可点击上方「加载默认切分 Gold Set」一键导入。
              </div>
            ) : (
              goldSets.map((g) => (
                <div key={g.id} className="flex items-start justify-between gap-2 py-2.5 text-xs">
                  <div className="space-y-0.5">
                    <div className="font-medium text-zinc-900">{g.name}</div>
                    <div className="text-zinc-600">{g.query}</div>
                    <div className="font-mono text-[11px] text-zinc-400">
                      sources: {g.expected_sources.join(", ") || "-"} | keywords: {g.expected_keywords.join(", ") || "-"}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={async () => {
                      await api.deleteGoldSet(g.id);
                      await reload();
                    }}
                    className="btn-ghost !p-1 text-zinc-400 hover:text-rose-600"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))
            )}
          </div>
        </div>

        <div className="surface-card p-5 xl:col-span-6 space-y-3">
          <div className="flex items-center gap-2">
            <BarChart3 className="h-4 w-4 text-brand-500" />
            <h2 className="text-sm font-semibold text-zinc-900">最新评测明细 & 历史记录</h2>
          </div>

          {latestRun && (
            <pre className="rounded-xl bg-zinc-950 p-3.5 font-mono text-xs text-zinc-100 overflow-x-auto max-h-64">
              {JSON.stringify(latestRun.summary, null, 2)}
            </pre>
          )}

          <div className="space-y-1.5 max-h-52 overflow-y-auto">
            {runs.map((r) => (
              <button
                key={r.id}
                type="button"
                onClick={() => setLatestRun(r)}
                className={`flex w-full items-center justify-between rounded-lg border px-3 py-2 text-left text-xs pressable ${
                  latestRun?.id === r.id
                    ? "border-brand-300 bg-brand-50/50 text-zinc-900"
                    : "border-zinc-200/80 bg-white text-zinc-600 hover:bg-zinc-50"
                }`}
              >
                <span className="font-mono font-medium">
                  [{r.suite}] {r.collection}
                </span>
                <span className="font-mono text-[11px] text-zinc-400">{r.created_at.slice(0, 19).replace("T", " ")}</span>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
};
