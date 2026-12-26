import React, { useEffect, useState } from "react";
import { BookOpen, FilePlus2, FolderInput, Search, Shield, Trash2 } from "lucide-react";
import { api } from "../api/client";
import type { RagCollection, RagDocument, RagSearchHit } from "../types/api";

export const RagPage: React.FC = () => {
  const [collections, setCollections] = useState<RagCollection[]>([]);
  const [selectedCol, setSelectedCol] = useState("default");
  const [actorFilter, setActorFilter] = useState("*");
  const [includeHistory, setIncludeHistory] = useState(false);
  const [docs, setDocs] = useState<RagDocument[]>([]);

  // Ingest state
  const [sourcePath, setSourcePath] = useState("docs/architecture_notes.md");
  const [content, setContent] = useState(
    "# Architecture Notes\n\n## Approval Isolation\nApprovals use `skill_code + agent_code` keys so manual console testing never authorizes workflow_runner."
  );
  const [aclInput, setAclInput] = useState("*");
  const [dirPath, setDirPath] = useState("");
  const [ingestMsg, setIngestMsg] = useState<string | null>(null);

  // Search state
  const [query, setQuery] = useState("approval isolation workflow_runner");
  const [topK, setTopK] = useState(5);
  const [useRerank, setUseRerank] = useState(false);
  const [searchMeta, setSearchMeta] = useState<{ backend: string; reranker_used: string } | null>(null);
  const [hits, setHits] = useState<RagSearchHit[]>([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  const loadCollections = async () => {
    const cols = await api.listRagCollections();
    setCollections(cols);
  };

  const loadDocs = async () => {
    const list = await api.listRagDocuments({
      collection: selectedCol || undefined,
      actor: actorFilter || "*",
      include_history: includeHistory,
    });
    setDocs(list);
  };

  useEffect(() => {
    loadCollections().catch((e) => setErr(e.message));
  }, []);

  useEffect(() => {
    loadDocs().catch((e) => setErr(e.message));
  }, [selectedCol, actorFilter, includeHistory]);

  const handleIngestDoc = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    setIngestMsg(null);
    try {
      const principals = aclInput
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await api.ingestRag({
        collection: selectedCol || "default",
        documents: [
          {
            source_path: sourcePath,
            content,
            allowed_principals: principals.length ? principals : ["*"],
          },
        ],
      });
      setIngestMsg(
        `已新增或更新 ${res.ingested} 篇，跳过 ${res.skipped} 篇。` +
        (res.mirror_pending ? "内容已保存到 SQLite，等待同步到向量库。" : "")
      );
      await Promise.all([loadCollections(), loadDocs()]);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleIngestDir = async () => {
    if (!dirPath.trim()) return;
    setBusy(true);
    setErr(null);
    setIngestMsg(null);
    try {
      const principals = aclInput
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const res = await api.ingestRag({
        collection: selectedCol || "default",
        directory_path: dirPath.trim(),
        allowed_principals: principals.length ? principals : ["*"],
      });
      setIngestMsg(
        `目录入库 ${res.documents_ingested ?? 0} 篇，跳过 ${res.documents_skipped ?? 0} 篇，共 ${res.chunks_created ?? 0} 个分块。` +
        (res.mirror_pending ? "内容已保存到 SQLite，等待同步到向量库。" : "")
      );
      await Promise.all([loadCollections(), loadDocs()]);
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;
    setBusy(true);
    setErr(null);
    try {
      const res = await api.searchRag({
        collection: selectedCol || "default",
        query,
        top_k: topK,
        actor: actorFilter || "*",
        use_rerank: useRerank,
      });
      setHits(res.results);
      setSearchMeta({ backend: res.backend, reranker_used: res.reranker_used });
    } catch (e: any) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteCol = async (col: string) => {
    await api.deleteRagCollection(col);
    await Promise.all([loadCollections(), loadDocs()]);
  };

  return (
    <div className="space-y-5">
      {err && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{err}</div>
      )}

      {/* Top Collections & ACL Filter Bar */}
      <div className="surface-card p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-medium text-zinc-500">Collection:</span>
          <input
            value={selectedCol}
            onChange={(e) => setSelectedCol(e.target.value)}
            className="input-field !w-44"
            placeholder="collection name"
          />
          <div className="flex flex-wrap gap-1.5">
            {collections.map((c) => (
              <span
                key={c.collection}
                className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs cursor-pointer pressable ${
                  selectedCol === c.collection
                    ? "border-brand-300 bg-brand-50 text-brand-700 font-medium"
                    : "border-zinc-200 bg-zinc-50 text-zinc-600 hover:bg-zinc-100"
                }`}
              >
                <button
                  type="button"
                  className="inline-flex items-center gap-1.5"
                  aria-pressed={selectedCol === c.collection}
                  onClick={() => setSelectedCol(c.collection)}
                >
                  <BookOpen className="h-3 w-3" />
                  {c.collection}
                  <span className="font-mono text-[10px]">({c.document_count}d / {c.chunk_count}c)</span>
                </button>
                <button
                  type="button"
                  onClick={(ev) => {
                    ev.stopPropagation();
                    handleDeleteCol(c.collection);
                  }}
                  className="ml-0.5 text-zinc-400 hover:text-rose-600"
                  aria-label={`删除知识库 ${c.collection}`}
                  title="删除 Collection"
                >
                  <Trash2 className="h-3 w-3" />
                </button>
              </span>
            ))}
          </div>
        </div>

        <div className="flex items-center gap-3">
          <div className="flex items-center gap-1.5">
            <Shield className="h-3.5 w-3.5 text-zinc-400" />
            <span className="text-xs text-zinc-500">当前查询身份 (ACL):</span>
            <input
              value={actorFilter}
              onChange={(e) => setActorFilter(e.target.value)}
              className="input-field !w-32 !py-1 text-xs font-mono"
              placeholder="* 或 team-a"
            />
          </div>
          <label className="inline-flex items-center gap-1.5 text-xs text-zinc-600 cursor-pointer">
            <input
              type="checkbox"
              checked={includeHistory}
              onChange={(e) => setIncludeHistory(e.target.checked)}
              className="rounded border-zinc-300 text-brand-500 focus:ring-brand-500"
            />
            显示历史版本
          </label>
        </div>
      </div>

      {/* Main 2-column grid */}
      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        {/* Ingest Panel */}
        <div className="surface-card p-5 xl:col-span-5 space-y-4">
          <div className="flex items-center gap-2">
            <FilePlus2 className="h-4 w-4 text-brand-500" />
            <h2 className="text-sm font-semibold text-zinc-900">增量文档入库（类型感知切分 + ACL）</h2>
          </div>

          <form onSubmit={handleIngestDoc} className="space-y-3">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-zinc-600 mb-1">文档路径（自动识别语言/类型）</label>
                <input
                  value={sourcePath}
                  onChange={(e) => setSourcePath(e.target.value)}
                  className="input-field font-mono text-xs"
                  placeholder="docs/guide.md 或 app/auth.py"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-zinc-600 mb-1">可见主体 ACL（逗号分隔）</label>
                <input
                  value={aclInput}
                  onChange={(e) => setAclInput(e.target.value)}
                  className="input-field font-mono text-xs"
                  placeholder="* 或 sec-team, alice"
                />
              </div>
            </div>

            <div>
              <label htmlFor="rag-content" className="block text-xs font-medium text-zinc-600 mb-1">文档内容</label>
              <textarea id="rag-content"
                rows={5}
                value={content}
                onChange={(e) => setContent(e.target.value)}
                className="input-field font-mono text-xs"
              />
            </div>

            <button type="submit" disabled={busy} className="btn-primary w-full">
              增量入库并切分索引
            </button>
          </form>

          <div className="border-t border-zinc-100 pt-3 space-y-2">
            <label className="flex items-center gap-1.5 text-xs font-medium text-zinc-600">
              <FolderInput className="h-3.5 w-3.5 text-zinc-400" />
              批量扫描本地目录入库
            </label>
            <div className="flex gap-2">
              <input
                value={dirPath}
                onChange={(e) => setDirPath(e.target.value)}
                className="input-field font-mono text-xs"
                placeholder="/home/Projects/DevStudio/docs"
              />
              <button type="button" onClick={handleIngestDir} disabled={busy} className="btn-secondary shrink-0">
                导入目录
              </button>
            </div>
          </div>

          {ingestMsg && (
            <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
              {ingestMsg}
            </div>
          )}
        </div>

        {/* Hybrid Search Playground */}
        <div className="surface-card p-5 xl:col-span-7 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Search className="h-4 w-4 text-brand-500" />
              <h2 className="text-sm font-semibold text-zinc-900">混合检索调试（BM25 + 语义向量 + RRF / 可选 Rerank）</h2>
            </div>
            {searchMeta && (
              <div className="flex items-center gap-1.5 text-[11px] font-mono">
                <span className="rounded bg-zinc-100 px-2 py-0.5 text-zinc-600">backend: {searchMeta.backend}</span>
                <span className="rounded bg-brand-50 px-2 py-0.5 text-brand-700">
                  reranker: {searchMeta.reranker_used}
                </span>
              </div>
            )}
          </div>

          <form onSubmit={handleSearch} className="flex flex-wrap gap-2">
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              className="input-field flex-1 min-w-[200px]"
              placeholder="输入检索问题或代码关键字..."
            />
            <input
              type="number"
              min={1}
              max={20}
              value={topK}
              onChange={(e) => setTopK(Number(e.target.value))}
              className="input-field !w-20 text-center"
              title="Top K"
            />
            <label className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 px-2.5 text-xs text-zinc-700 cursor-pointer">
              <input
                type="checkbox"
                checked={useRerank}
                onChange={(e) => setUseRerank(e.target.checked)}
                className="rounded border-zinc-300 text-brand-500"
              />
              LLM Rerank
            </label>
            <button type="submit" disabled={busy} className="btn-primary">
              检索
            </button>
          </form>

          <div className="space-y-2.5 max-h-[360px] overflow-y-auto pr-1">
            {hits.length === 0 ? (
              <div className="rounded-xl border border-dashed border-zinc-200 py-10 text-center text-xs text-zinc-400">
                输入关键词测试当前 ACL 身份下的混合检索结果
              </div>
            ) : (
              hits.map((h, i) => (
                <div key={h.chunk_id} className="rounded-xl border border-zinc-200/80 bg-zinc-50/50 p-3 space-y-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="inline-flex h-5 w-5 items-center justify-center rounded-md bg-zinc-900 text-[11px] font-semibold text-white">
                        {i + 1}
                      </span>
                      <span className="font-mono text-xs font-medium text-zinc-900">{h.source_path}</span>
                      <span className="rounded bg-zinc-200/70 px-1.5 py-0.5 text-[10px] text-zinc-600">
                        v{h.version}
                      </span>
                    </div>
                    <div className="flex flex-wrap gap-1.5 font-mono text-[10px] text-zinc-500">
                      <span className="rounded bg-white px-1.5 py-0.5 border border-zinc-200">
                        score {h.score.toFixed(4)}
                      </span>
                      <span className="rounded bg-white px-1.5 py-0.5 border border-zinc-200">
                        bm25 {h.bm25_score.toFixed(2)}
                      </span>
                      <span className="rounded bg-white px-1.5 py-0.5 border border-zinc-200">
                        sem {h.semantic_score.toFixed(2)}
                      </span>
                      {h.rerank_score !== null && h.rerank_score !== undefined && (
                        <span className="rounded bg-brand-50 px-1.5 py-0.5 border border-brand-200 text-brand-700">
                          rerank {h.rerank_score.toFixed(2)}
                        </span>
                      )}
                    </div>
                  </div>
                  {h.parent_context && (
                    <div className="text-[11px] text-zinc-500 truncate">Parent: {h.parent_context}</div>
                  )}
                  <pre className="whitespace-pre-wrap font-mono text-xs text-zinc-700 bg-white rounded-lg p-2.5 border border-zinc-100">
                    {h.content}
                  </pre>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {/* Document Version Table */}
      <div className="surface-card overflow-hidden">
        <div className="flex items-center justify-between border-b border-zinc-100 px-5 py-3.5">
          <h3 className="text-sm font-semibold text-zinc-900">
            受治理文档列表（{docs.length} 条，已按 ACL 身份 <span className="font-mono text-brand-600">{actorFilter || "*"}</span> 过滤）
          </h3>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-zinc-50/80 text-zinc-500 border-b border-zinc-100">
              <tr>
                <th className="px-4 py-2.5 font-medium">路径</th>
                <th className="px-4 py-2.5 font-medium">类型</th>
                <th className="px-4 py-2.5 font-medium">版本</th>
                <th className="px-4 py-2.5 font-medium">状态</th>
                <th className="px-4 py-2.5 font-medium">ACL 主体</th>
                <th className="px-4 py-2.5 font-medium">Chunks</th>
                <th className="px-4 py-2.5 font-medium">内容 Hash</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {docs.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-zinc-400">
                    当前 Collection 与 ACL 视角下暂无可见文档
                  </td>
                </tr>
              ) : (
                docs.map((d) => (
                  <tr key={d.id} className="hover:bg-zinc-50/60">
                    <td className="px-4 py-2.5 font-mono font-medium text-zinc-900">{d.source_path}</td>
                    <td className="px-4 py-2.5 text-zinc-600">{d.doc_type}</td>
                    <td className="px-4 py-2.5 font-mono">v{d.version}</td>
                    <td className="px-4 py-2.5">
                      {d.is_current ? (
                        <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 border border-emerald-200">
                          current
                        </span>
                      ) : (
                        <span className="rounded-full bg-zinc-100 px-2 py-0.5 text-[11px] text-zinc-500">
                          archived (valid_to)
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 font-mono text-zinc-600">{d.allowed_principals.join(", ")}</td>
                    <td className="px-4 py-2.5 font-mono">{d.chunk_count ?? "-"}</td>
                    <td className="px-4 py-2.5 font-mono text-zinc-400">{d.content_hash.slice(0, 12)}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
