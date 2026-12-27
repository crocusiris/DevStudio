import { useRef, useState } from "react";
import { Braces, CloudUpload, Eye, FileCode2, Pencil, GitCompareArrows, Trash2, WandSparkles } from "lucide-react";

type DiffProps = {
  value: string;
  onChange: (diff: string) => void;
  onExample: () => void;
  compare: boolean;
  onCompare: (compare: boolean) => void;
  base: string;
  target: string;
  onBase: (value: string) => void;
  onTarget: (value: string) => void;
};

function DiffPreview({ value }: { value: string }) {
  const lines = value.split("\n");
  const limit = 500;
  return (
    <div className="diff-preview overflow-auto py-2 font-mono text-[13px] leading-6" tabIndex={0} role="region" aria-label="Diff 预览">
      <div className="w-max min-w-full">
        {lines.slice(0, limit).map((line, index) => {
          const color = /^(diff --git |index |--- |\+\+\+ )/.test(line) ? "text-zinc-700"
            : line.startsWith("+") ? "bg-emerald-100/60 text-emerald-900"
            : line.startsWith("-") ? "bg-rose-100/60 text-rose-900"
            : line.startsWith("@@") ? "bg-brand-100/70 text-brand-800" : "text-zinc-700";
          return (
            <div className={`flex pr-4 ${color}`} key={index}>
              <span aria-hidden className="mr-4 w-11 select-none border-r border-zinc-200 pr-3 text-right text-xs leading-6 text-zinc-600">{index + 1}</span>
              <span className="whitespace-pre">{line}</span>
            </div>
          );
        })}
      </div>
      {lines.length > limit && <p className="px-4 py-2 font-sans text-zinc-600">仅预览前 {limit} 行，切换到编辑可查看全部内容。</p>}
    </div>
  );
}

export function DiffEditor({ value, onChange, onExample, compare, onCompare, base, target, onBase, onTarget }: DiffProps) {
  const [preview, setPreview] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const [error, setError] = useState("");
  const loadFile = async (file?: File) => {
    if (!file) return;
    if (file.size > 2 * 1024 * 1024 || !/\.(diff|patch|txt)$/i.test(file.name)) {
      setError("请选择 2 MB 以内的 .diff、.patch 或 .txt 文件。");
      return;
    }
    try {
      onChange(await file.text());
      setPreview(false);
      setError("");
    } catch {
      setError("文件读取失败，请重新选择或粘贴内容。");
    }
  };
  return <>
    <div className="flex flex-wrap items-center justify-between gap-3 pb-4">
      <div className="flex gap-5" role="group" aria-label="变更来源">
        <button type="button" className="mode-tab" aria-pressed={!compare} onClick={() => onCompare(false)}><Braces size={16}/>粘贴 Diff</button>
        <button type="button" className="mode-tab" aria-pressed={compare} onClick={() => onCompare(true)}><GitCompareArrows size={16}/>分支对比</button>
      </div>
      {!compare && <div className="flex items-center gap-4 text-xs">
        <button type="button" className="flex items-center gap-1.5 text-zinc-600 hover:text-brand-700" onClick={() => fileInput.current?.click()}><CloudUpload size={15}/>导入文件</button>
        <input type="file" hidden ref={fileInput} accept=".diff,.patch,.txt" aria-label="导入 Diff 文件"
          onChange={e => { void loadFile(e.target.files?.[0]); e.target.value = ""; }}/>
        {value ?
          <>
            <button type="button" className="flex items-center gap-1.5 text-brand-700" onClick={() => setPreview(!preview)}>
              {preview ? <><Pencil size={14}/>编辑</> : <><Eye size={14}/>预览</>}
            </button>
            <button type="button" className="flex items-center gap-1.5 text-zinc-600 hover:text-rose-700" onClick={() => { onChange(""); setPreview(false); setError(""); }}><Trash2 size={14}/>清空</button>
          </> :
          <button type="button" className="flex items-center gap-1.5 font-medium text-brand-700" onClick={() => { onExample(); setPreview(true); setError(""); }}><WandSparkles size={14}/>填入高风险示例</button>}
      </div>}
    </div>
    {compare ? (
      <div className="rounded-xl border border-zinc-200 bg-zinc-50 p-5">
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="text-sm">基准分支<input className="input-field mt-2 font-mono" value={base} onChange={e => onBase(e.target.value)} required/></label>
          <label className="text-sm">目标分支或提交<input className="input-field mt-2 font-mono" value={target} onChange={e => onTarget(e.target.value)} required/></label>
        </div>
        <p className="mt-4 break-all text-xs text-zinc-500">仅比较本地已提交的变更 · <code>git diff {base}...{target}</code></p>
      </div>
    ) : (
      <div>
        <div className="diff-editor" onDrop={e => {
          if (e.dataTransfer.files.length) { e.preventDefault(); void loadFile(e.dataTransfer.files[0]); }
        }} onDragOver={e => { if (e.dataTransfer.types.includes("Files")) e.preventDefault(); }}>
          {value && preview ? <DiffPreview value={value}/> :
          <textarea aria-label="变更内容" spellCheck={false} wrap="off" placeholder="在此粘贴 git diff 内容，或拖入 .diff / .patch 文件…" value={value} onChange={e => { setPreview(false); onChange(e.target.value); setError(""); }}/>}
          {!value && <div className="pointer-events-none absolute bottom-3 right-4 flex items-center gap-1.5 rounded bg-zinc-50 px-1.5 py-0.5 font-mono text-[11px] text-zinc-500">
            <FileCode2 size={13}/>Unified Diff
          </div>}
        </div>
        {error && <p role="alert" className="pt-2 text-sm text-rose-700">{error}</p>}
      </div>
    )}
  </>;
}
