import { memo, useEffect, useMemo, useState, type ReactNode } from "react";
import { Check, Copy, Download } from "lucide-react";
import type { HarnessArtifact } from "../types/api";

function inline(text: string): ReactNode {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).map((part, i) => {
    if (i % 2 === 0) return part;
    if (part.startsWith("**")) return <strong key={i}>{inline(part.slice(2, -2))}</strong>;
    return <code key={i} className="rounded bg-zinc-100 px-1 py-0.5 text-[13px] text-zinc-800">{part.slice(1, -1)}</code>;
  });
}

// Reporter emits a small Markdown subset. Keep HTML, links and images as inert text.
function reportBlocks(lines: string[]) {
  const blocks: ReactNode[] = [];
  const bullet = /^\s*[-*] /;
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (line.startsWith("```")) {
      const start = ++i;
      while (i < lines.length && !lines[i].startsWith("```")) i++;
      blocks.push(<pre key={start} className="whitespace-pre-wrap rounded-lg bg-zinc-100 p-3 text-xs"><code>{lines.slice(start, i).join("\n")}</code></pre>);
    } else if (bullet.test(line)) {
      const start = i;
      while (i + 1 < lines.length && bullet.test(lines[i + 1])) i++;
      blocks.push(
        <ul key={start} className="list-disc space-y-1 pl-5 marker:text-brand-500">
          {lines.slice(start, i + 1).map((item, j) => (
            <li key={j} className={/^\s/.test(item) ? "ml-4" : ""}>{inline(item.replace(bullet, ""))}</li>
          ))}
        </ul>
      );
    } else if (line.startsWith("# ")) {
      blocks.push(<p key={i} className="text-base font-semibold text-zinc-900">{inline(line.slice(2))}</p>);
    } else if (line.startsWith("## ")) {
      blocks.push(<h4 key={i} className="border-t border-zinc-100 pt-3 font-semibold text-zinc-900">{inline(line.slice(3))}</h4>);
    } else if (line.startsWith("### ")) {
      blocks.push(<h5 key={i} className="font-semibold text-zinc-800">{inline(line.slice(4))}</h5>);
    } else if (line.trim()) {
      blocks.push(<p key={i}>{inline(line)}</p>);
    }
  }
  return blocks;
}

const Preview = memo(function Preview({ text, format }: { text: string; format: string }) {
  // For very large artifacts keep one text node and avoid thousands of DOM elements.
  if (text.length <= 64_000) {
    if (format === "markdown") {
      const lines = text.split(/\r?\n/);
      if (lines.length <= 500) return <div className="space-y-2.5 text-sm leading-relaxed text-zinc-700">{reportBlocks(lines)}</div>;
    } else if (format === "json") {
      try {
        text = JSON.stringify(JSON.parse(text), null, 2);
      } catch {
        // Malformed JSON can still be read and downloaded as originally produced.
      }
    }
  }
  return <pre className="whitespace-pre-wrap text-xs leading-relaxed text-zinc-700">{text}</pre>;
});

function download(title: string, text: string, extension: string) {
  const name = title.replace(/[<>:"/\\|?*\x00-\x1f]/g, "_").trim().slice(0, 64) || "report";
  const type = extension === "md" ? "text/markdown" : extension === "json" ? "application/json" : "text/plain";
  const url = URL.createObjectURL(new Blob([text], { type: type + ";charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name + "." + extension;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

const ArtifactCard = memo(function ArtifactCard({ artifact, json }: { artifact: HarnessArtifact; json: boolean }) {
  const [feedback, setFeedback] = useState<"copied" | "failed" | null>(null);
  const text = useMemo(() => json ? JSON.stringify(artifact, null, 2) : artifact.content, [artifact, json]);
  const format = json ? "raw" : artifact.content_format;
  const extension = json || format === "json" ? "json" : format === "markdown" ? "md" : "txt";

  useEffect(() => {
    if (!feedback) return;
    const timer = window.setTimeout(() => setFeedback(null), 2500);
    return () => window.clearTimeout(timer);
  }, [feedback]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setFeedback("copied");
    } catch {
      setFeedback("failed");
    }
  }

  return (
    <article aria-label={artifact.title} className="min-w-0 overflow-hidden rounded-2xl border border-zinc-200 [overflow-wrap:anywhere]">
      <div className="flex flex-wrap items-center gap-2 border-b border-zinc-100 px-3 py-2">
        <div className="min-w-0 flex-[1_1_12rem]">
          <div className="text-sm font-medium text-zinc-900">{artifact.title}</div>
          <div className="text-xs text-zinc-500">{artifact.artifact_type}</div>
        </div>
        <div className="flex flex-wrap gap-1">
          <button type="button" className="btn-ghost !text-xs" aria-label={feedback === "copied" ? "已复制产物" : "复制产物"} onClick={copy}>
            {feedback === "copied" ? <Check size={15} className="text-emerald-600" /> : <Copy size={15} />}
            <span role="status">{feedback === "copied" ? "已复制" : "复制"}</span>
          </button>
          <button type="button" className="btn-secondary !text-xs" onClick={() => download(artifact.title, text, extension)}>
            <Download size={15} />下载 .{extension}
          </button>
        </div>
        {feedback === "failed" && <p role="alert" className="basis-full text-xs text-amber-800">无法访问剪贴板，请手动复制或下载文件。</p>}
      </div>
      <div role="region" aria-label={artifact.title + (json ? " JSON" : " 正文")} tabIndex={0}
        className="max-h-96 overflow-auto p-4 focus-visible:outline-offset-[-2px]">
        <Preview text={text} format={format} />
      </div>
    </article>
  );
});

export const TaskArtifacts = ({ artifacts }: { artifacts: HarnessArtifact[] }) => {
  const [view, setView] = useState("正文");
  return (
    <div className="min-w-0 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-zinc-900">报告与产物</h3>
        {!!artifacts.length && (
          <div role="group" aria-label="产物视图" className="flex rounded-lg bg-zinc-100 p-0.5 text-xs text-zinc-600">
            {["正文", "JSON"].map(mode => (
              <button key={mode} type="button" aria-pressed={view === mode} onClick={() => setView(mode)}
                className="rounded-md px-3 py-1.5 aria-pressed:bg-white aria-pressed:text-brand-700 aria-pressed:shadow-sm">
                {mode}
              </button>
            ))}
          </div>
        )}
      </div>
      {artifacts.map(artifact => <ArtifactCard key={artifact.id + view} artifact={artifact} json={view === "JSON"} />)}
      {!artifacts.length && <p className="rounded-2xl border border-dashed border-zinc-200 py-10 text-center text-sm text-zinc-500">这份任务还没有产物。若正在等待审批，报告会在批准后生成。</p>}
    </div>
  );
};
