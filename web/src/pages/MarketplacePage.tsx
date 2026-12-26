import React, { useEffect, useState } from "react";
import {
  CheckCircle2,
  Download,
  Eye,
  FileCode2,
  Package,
  ShieldCheck,
  Trash2,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import type { InstalledPackage, MarketplaceCatalogItem } from "../types/api";

interface MarketplacePageProps {
  onRefreshStatus: () => void;
}

type SourceType = "skill_md" | "local" | "url" | "github";
type ApiObject = Record<string, any>;

const PACK_TYPES = ["skill_pack", "rag_pack", "mcp_pack", "prompt_pack", "workflow_pack", "benchmark_pack"] as const;

const packLabels: Record<(typeof PACK_TYPES)[number], string> = {
  skill_pack: "Skill Pack",
  rag_pack: "RAG Pack",
  mcp_pack: "MCP Pack",
  prompt_pack: "Prompt Pack",
  workflow_pack: "Workflow Pack",
  benchmark_pack: "Benchmark Pack",
};

const SAMPLE_SKILL_MD = `---
name: Architecture Review Coach
description: Reviews module boundaries and explains architecture trade-offs
author: DevStudio Community
version: 1.0.0
tags: [architecture, review]
---

# Architecture Review Coach

You are an architecture review coach. Given an input, identify coupling risks,
explain module boundaries, and return actionable recommendations with evidence.
Never invent repository facts; state when more context is required.`;

const sourcePlaceholders: Record<SourceType, string> = {
  skill_md: "粘贴 SKILL.md 内容，或填写 SKILL.md 的本地路径",
  local: "/absolute/path/to/package 或 /path/to/plugin.json",
  url: "https://example.com/plugin.json 或 SKILL.md URL",
  github: "github:owner/repo",
};

export const MarketplacePage: React.FC<MarketplacePageProps> = ({ onRefreshStatus }) => {
  const [catalog, setCatalog] = useState<MarketplaceCatalogItem[]>([]);
  const [installed, setInstalled] = useState<InstalledPackage[]>([]);
  const [sourceType, setSourceType] = useState<SourceType>("skill_md");
  const [source, setSource] = useState("");
  const [preview, setPreview] = useState<ApiObject | null>(null);
  const [previewSource, setPreviewSource] = useState<{ source_type: string; source: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadData = async () => {
    try {
      const [catalogItems, installedItems] = await Promise.all([
        api.listMarketplaceCatalog(),
        api.listMarketplaceInstalled(),
      ]);
      setCatalog(catalogItems);
      setInstalled(installedItems);
      setError(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "插件市场数据加载失败");
    }
  };

  useEffect(() => {
    void loadData();
  }, []);

  const previewPackage = async (type: string, packageSource: string) => {
    if (!packageSource.trim()) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const result = await api.previewMarketplace({ source_type: type, source: packageSource.trim() });
      setPreview(result);
      setPreviewSource({ source_type: type, source: packageSource.trim() });
      setNotice(result.valid ? "安全预览完成，契约校验通过" : "预览完成，发现契约校验错误");
    } catch (reason) {
      setPreview(null);
      setPreviewSource(null);
      setError(reason instanceof Error ? reason.message : "资源包预览失败");
    } finally {
      setBusy(false);
    }
  };

  const install = async (type: string, packageSource: string) => {
    setBusy(true);
    setError(null);
    try {
      const result = await api.installMarketplace({ source_type: type, source: packageSource, auto_approve_console: false });
      setNotice(`已安装 ${result.name} · ${result.installed_resources.length} 项资源`);
      setPreview(null);
      setPreviewSource(null);
      if (type === "skill_md") setSource("");
      await loadData();
      onRefreshStatus();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "资源包安装失败");
    } finally {
      setBusy(false);
    }
  };

  const uninstall = async (packageCode: string) => {
    setBusy(true);
    setError(null);
    try {
      await api.uninstallMarketplace(packageCode);
      setNotice(`已卸载 ${packageCode}`);
      await loadData();
      onRefreshStatus();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "资源包卸载失败");
    } finally {
      setBusy(false);
    }
  };

  const manifest = preview?.manifest as ApiObject | undefined;
  const riskSummary = preview?.risk_summary as ApiObject | undefined;
  const installedOnly = installed.filter((item) => item.status === "installed");

  return (
    <div className="space-y-5">
      {error && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</div>}
      {notice && <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{notice}</div>}

      <section>
        <div className="mb-3 flex items-center justify-between"><div><h2 className="text-sm font-semibold text-zinc-950">内置资源包目录</h2><p className="mt-0.5 text-xs text-zinc-500">6 类经过本地契约校验的可组合研发资源</p></div><span className="rounded-full bg-zinc-100 px-2.5 py-1 text-xs text-zinc-500">{catalog.length} packages</span></div>
        <div className="space-y-4">
          {PACK_TYPES.map((packType) => {
            const items = catalog.filter((item) => item.pack_type === packType);
            return (
              <div key={packType}>
                <div className="mb-2 flex items-center gap-2"><span className="rounded-md bg-zinc-900 px-2 py-1 font-mono text-[10px] text-white">{packType}</span><span className="text-xs text-zinc-400">{packLabels[packType]} · {items.length}</span></div>
                {items.length > 0 ? <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
                  {items.map((item) => (
                    <div key={item.package_code} className="surface-card flex flex-col p-4">
                      <div className="flex items-start justify-between gap-3"><div className="flex min-w-0 items-center gap-2.5"><span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-brand-50 text-brand-600"><Package className="h-4 w-4" /></span><div className="min-w-0"><h3 className="truncate text-sm font-semibold text-zinc-900">{item.name}</h3><div className="truncate text-[11px] text-zinc-400">{item.author} · v{item.version}</div></div></div>{item.installed && <span className="shrink-0 rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] text-emerald-700">已安装</span>}</div>
                      <p className="mt-3 line-clamp-2 min-h-8 text-xs leading-relaxed text-zinc-500">{item.description}</p>
                      <div className="mt-3 rounded-lg bg-zinc-50 px-2.5 py-2"><div className="text-[9px] uppercase tracking-wider text-zinc-400">Manifest SHA-256</div><div className="mt-0.5 truncate font-mono text-[10px] text-zinc-500" title={item.manifest_sha256}>{item.manifest_sha256}</div></div>
                      <div className="mt-3 flex gap-2"><button type="button" className="btn-secondary flex-1" disabled={busy} onClick={() => void previewPackage("builtin", item.package_code)}><Eye className="h-3.5 w-3.5" />预览</button><button type="button" className="btn-primary flex-1" disabled={busy} onClick={() => void install("builtin", item.package_code)}><Download className="h-3.5 w-3.5" />{item.installed ? "重新安装" : "安装"}</button></div>
                    </div>
                  ))}
                </div> : <div className="rounded-xl border border-dashed border-zinc-200 bg-white/50 px-4 py-3 text-xs text-zinc-400">当前目录暂无 {packType} 资源包</div>}
              </div>
            );
          })}
        </div>
      </section>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        <section className="surface-card p-5 xl:col-span-5">
          <div className="mb-4 flex items-center gap-2"><FileCode2 className="h-4 w-4 text-brand-500" /><div><h2 className="text-sm font-semibold text-zinc-900">外部来源预览与安装</h2><p className="mt-0.5 text-xs text-zinc-500">先验证契约、权限与签名，再确认安装</p></div></div>
          <div className="mb-3 flex flex-wrap gap-1.5">
            <button
              type="button"
              className="rounded-lg border border-brand-200 bg-brand-50/70 px-2.5 py-1 text-[11px] font-medium text-brand-700 hover:bg-brand-100 pressable"
              onClick={() => {
                setSourceType("local");
                setSource("/home/Projects/DevStudio/docs/plugin_publishing_example");
                void previewPackage("local", "/home/Projects/DevStudio/docs/plugin_publishing_example");
              }}
            >
              一键预览已签名外部示例包 (external_diff_guard)
            </button>
            <button
              type="button"
              className="rounded-lg border border-zinc-200 bg-zinc-50 px-2.5 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-100 pressable"
              onClick={() => {
                setSourceType("local");
                setSource("/home/Projects/DevStudio/docs/plugin_publishing_example/external_adr_reviewer/SKILL.md");
                void previewPackage("local", "/home/Projects/DevStudio/docs/plugin_publishing_example/external_adr_reviewer/SKILL.md");
              }}
            >
              预览外部 SKILL.md 示例 (ADR Reviewer)
            </button>
          </div>
          <div className="space-y-3">
            <div><label htmlFor="marketplace-source" className="mb-1 block text-xs font-medium text-zinc-600">Source Type</label><select id="marketplace-source" className="input-field" value={sourceType} onChange={(event) => { setSourceType(event.target.value as SourceType); setPreview(null); }}><option value="skill_md">skill_md · SKILL.md 转 Prompt Skill</option><option value="local">local · 本地目录 / plugin.json</option><option value="url">url · 远程 Manifest / SKILL.md</option><option value="github">github · github:owner/repo</option></select></div>
            <div><div className="mb-1 flex items-center justify-between"><label className="text-xs font-medium text-zinc-600">Source</label>{sourceType === "skill_md" && <button type="button" className="text-xs font-medium text-brand-600" onClick={() => setSource(SAMPLE_SKILL_MD)}>填入示例 SKILL.md</button>}</div>{sourceType === "skill_md" ? <textarea className="input-field h-52 font-mono text-xs" value={source} onChange={(event) => setSource(event.target.value)} placeholder={sourcePlaceholders[sourceType]} /> : <input className="input-field font-mono text-xs" value={source} onChange={(event) => setSource(event.target.value)} placeholder={sourcePlaceholders[sourceType]} />}</div>
            <button type="button" className="btn-primary w-full" disabled={busy || !source.trim()} onClick={() => void previewPackage(sourceType, source)}><ShieldCheck className="h-4 w-4" />安全预览 (Preview)</button>
            <div className="rounded-xl border border-zinc-100 bg-zinc-50/80 p-3 text-[11px] text-zinc-600 space-y-1">
              <div className="font-semibold text-zinc-800">外部插件贡献工具 CLI（scripts/plugin_cli.py）</div>
              <pre className="overflow-x-auto font-mono text-[10px] text-zinc-500">
{`plugin_cli.py init ./my_pkg --code my_pkg --pack-type skill_pack
plugin_cli.py validate ./my_pkg && plugin_cli.py test ./my_pkg
plugin_cli.py sign ./my_pkg && plugin_cli.py pack ./my_pkg`}
              </pre>
            </div>
          </div>
        </section>

        <section className="surface-card min-h-[420px] p-5 xl:col-span-7">
          <h2 className="mb-4 text-sm font-semibold text-zinc-900">安全预览结果</h2>
          {!preview ? <div className="flex min-h-72 flex-col items-center justify-center text-center text-sm text-zinc-400"><ShieldCheck className="mb-3 h-10 w-10 text-zinc-200" />选择内置包或填写外部来源，查看契约、校验和与风险摘要</div> : (
            <div className="space-y-4">
              <div className={`flex items-center gap-2 rounded-xl px-4 py-3 text-sm font-medium ${preview.valid ? "bg-emerald-50 text-emerald-700" : "bg-rose-50 text-rose-700"}`}>{preview.valid ? <CheckCircle2 className="h-5 w-5" /> : <XCircle className="h-5 w-5" />}{preview.valid ? "Contract validation passed" : "Contract validation failed"}</div>
              {manifest && <div className="rounded-xl border border-zinc-100 p-4"><div className="flex flex-wrap items-center gap-2"><span className="text-base font-semibold text-zinc-900">{String(manifest.name ?? "Unnamed")}</span><span className="rounded bg-zinc-100 px-2 py-0.5 font-mono text-[10px] text-zinc-600">{String(manifest.pack_type)}</span><span className="font-mono text-xs text-zinc-400">v{String(manifest.version)}</span></div><p className="mt-1 text-xs text-zinc-500">{String(manifest.description ?? "")}</p><div className="mt-1 font-mono text-[10px] text-zinc-400">{String(manifest.package_code)} · {String(manifest.author ?? "Unknown")}</div></div>}
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2"><div className="rounded-xl bg-zinc-50 p-3"><div className="text-[10px] uppercase tracking-wider text-zinc-400">SHA-256 Checksum</div><div className="mt-1 break-all font-mono text-[10px] text-zinc-600">{String(preview.manifest_sha256)}</div></div><div className="rounded-xl bg-zinc-50 p-3"><div className="text-[10px] uppercase tracking-wider text-zinc-400">Trust Verification</div><div className="mt-2 flex flex-wrap gap-1.5"><span className={`rounded px-2 py-1 text-[10px] ${preview.signature_verified ? "bg-emerald-100 text-emerald-700" : "bg-amber-100 text-amber-700"}`}>signature {preview.signature_verified ? "verified" : "unsigned"}</span><span className={`rounded px-2 py-1 text-[10px] ${preview.local_verified ? "bg-emerald-100 text-emerald-700" : "bg-zinc-200 text-zinc-600"}`}>local {preview.local_verified ? "verified" : "unverified"}</span></div></div></div>
              {riskSummary && <div className="rounded-xl border border-zinc-100 p-4"><div className="flex items-center justify-between"><span className="text-xs font-semibold text-zinc-700">Permissions & Risk</span><span className="rounded bg-brand-50 px-2 py-1 font-mono text-[10px] text-brand-700">max_risk: {String(riskSummary.max_risk)}</span></div><div className="mt-2 flex flex-wrap gap-1.5">{(Array.isArray(riskSummary.permissions) ? riskSummary.permissions : []).map((permission: unknown) => <span key={String(permission)} className="rounded bg-zinc-100 px-2 py-1 font-mono text-[10px] text-zinc-600">{String(permission)}</span>)}</div>{Array.isArray(riskSummary.skills) && riskSummary.skills.length > 0 && <div className="mt-3 space-y-1">{riskSummary.skills.map((skill: ApiObject, index: number) => <div key={`${String(skill.skill_code)}-${index}`} className="flex items-center justify-between rounded bg-zinc-50 px-2 py-1.5 font-mono text-[10px]"><span className="text-zinc-600">{String(skill.skill_code)}</span><span className="text-brand-600">{String(skill.risk_level)}</span></div>)}</div>}</div>}
              {Array.isArray(preview.errors) && preview.errors.length > 0 && <div className="rounded-xl bg-rose-50 p-3 text-xs text-rose-700">{preview.errors.map((item: unknown, index: number) => <div key={index}>• {String(item)}</div>)}</div>}
              {Array.isArray(preview.warnings) && preview.warnings.length > 0 && <div className="rounded-xl bg-amber-50 p-3 text-xs text-amber-700">{preview.warnings.map((item: unknown, index: number) => <div key={index}>• {String(item)}</div>)}</div>}
              <button type="button" className="btn-primary w-full" disabled={busy || !preview.valid || !previewSource} onClick={() => previewSource && void install(previewSource.source_type, previewSource.source)}><Download className="h-4 w-4" />确认安装</button>
            </div>
          )}
        </section>
      </div>

      <section className="surface-card overflow-hidden">
        <div className="flex items-center justify-between border-b border-zinc-100 px-5 py-4"><div><h2 className="text-sm font-semibold text-zinc-900">已安装资源包</h2><p className="mt-0.5 text-xs text-zinc-500">来源、信任验证、安装次数与已安装资源追踪</p></div><span className="text-xs text-zinc-400">{installedOnly.length} installed</span></div>
        <div className="divide-y divide-zinc-100">
          {installedOnly.map((item) => (
            <div key={item.id} className="p-5">
              <div className="flex flex-wrap items-start justify-between gap-3"><div><div className="flex flex-wrap items-center gap-2"><span className="text-sm font-semibold text-zinc-900">{item.name}</span><span className="rounded bg-zinc-100 px-2 py-0.5 font-mono text-[10px] text-zinc-600">{item.pack_type}</span><span className="font-mono text-[10px] text-zinc-400">v{item.version}</span></div><div className="mt-1 text-xs text-zinc-500">{item.author} · source: <span className="font-mono">{item.source_type}</span> · installed {item.install_count} times</div><div className="mt-1 max-w-2xl truncate font-mono text-[10px] text-zinc-400" title={item.source_url}>{item.source_url}</div></div><button type="button" className="btn-secondary !border-rose-200 !text-rose-600" disabled={busy} onClick={() => void uninstall(item.package_code)}><Trash2 className="h-3.5 w-3.5" />卸载</button></div>
              <div className="mt-3 flex flex-wrap items-center gap-1.5"><span className={`rounded px-2 py-1 text-[10px] ${item.signature_verified ? "bg-emerald-50 text-emerald-700" : "bg-amber-50 text-amber-700"}`}>signature {item.signature_verified ? "verified" : "unsigned"}</span><span className={`rounded px-2 py-1 text-[10px] ${item.local_verified ? "bg-emerald-50 text-emerald-700" : "bg-zinc-100 text-zinc-500"}`}>local {item.local_verified ? "verified" : "unverified"}</span><span className="max-w-xl truncate rounded bg-zinc-50 px-2 py-1 font-mono text-[10px] text-zinc-500" title={item.manifest_sha256}>sha256: {item.manifest_sha256}</span></div>
              <div className="mt-3 flex flex-wrap gap-1.5">{item.installed_resources.map((resource, index) => <span key={`${String(resource.type)}-${index}`} className="rounded-lg border border-zinc-100 bg-zinc-50 px-2 py-1 font-mono text-[10px] text-zinc-500">{String(resource.type)}: {String(resource.skill_code ?? resource.name ?? resource.id ?? resource.prompt_code ?? "resource")}</span>)}</div>
            </div>
          ))}
          {installedOnly.length === 0 && <div className="py-12 text-center text-sm text-zinc-400">尚未安装资源包</div>}
        </div>
      </section>
    </div>
  );
};
