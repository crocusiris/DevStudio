import { useState } from "react";
import {
  ArrowRight, BookOpen, Check, ChevronDown, ChevronRight, ChevronUp, CircleAlert,
  ClipboardList, FileCheck2, GitPullRequest, Library, Loader2, Network,
  Radar, ScanSearch, ShieldCheck, Wrench, type LucideIcon,
} from "lucide-react";
import { isRunning } from "../hooks/useLiveTask";
import type { HarnessEvent, TaskRecord } from "../types/api";

const roles: Record<string, { label: string; icon: LucideIcon; color: string }> = {
  planner: { label: "任务规划", icon: ClipboardList, color: "bg-brand-100 text-brand-800" },
  analyzer: { label: "项目分析", icon: Network, color: "bg-blue-50 text-blue-700" },
  reviewer: { label: "代码审查", icon: GitPullRequest, color: "bg-teal-50 text-teal-700" },
  rag_agent: { label: "知识检索", icon: Library, color: "bg-cyan-50 text-cyan-800" },
  onboarding: { label: "学习陪练", icon: BookOpen, color: "bg-teal-50 text-teal-700" },
  supervisor: { label: "流程监督", icon: ShieldCheck, color: "bg-amber-50 text-amber-800" },
  reporter: { label: "报告生成", icon: FileCheck2, color: "bg-brand-100 text-brand-800" },
};
const tools: Record<string, string> = {
  dependency_trace: "依赖追踪", change_impact: "变更影响", knowledge_search: "知识检索",
};
const kinds: Record<string, string> = {
  plan: "任务分派", opinion: "分析意见", challenge: "提出质疑", decision: "复核结论", report: "生成报告",
};
const roleName = (key: string) => roles[key]?.label ?? key;

function MessageBody({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const short = text.split("\n").slice(0, 3).join("\n").slice(0, 140);
  return (
    <p className="mt-1 whitespace-pre-wrap text-[13px] leading-[1.7] text-zinc-700">
      {open || short === text ? text : short + "…"}
      {short !== text && (
        <button type="button" aria-expanded={open} className="ml-1 text-xs font-medium text-brand-700 hover:underline"
          onClick={() => setOpen(!open)}>{open ? "收起全文" : "展开全文"}</button>
      )}
    </p>
  );
}

function Message({ event }: { event: HarnessEvent }) {
  const { payload, node_name } = event;
  const role = roles[node_name];
  const tool = event.event_type === "agent_tool";
  const isChallenge = payload.kind === "challenge";
  const Icon = tool ? Wrench : isChallenge ? ScanSearch : role?.icon ?? Radar;
  const round = Number(payload.round) || 1;
  const kind = String(payload.kind ?? "");
  const action = tool ? tools[String(payload.tool)] ?? String(payload.tool)
    : kind === "opinion" && round > 1 ? "复核意见" : kinds[kind] ?? kind;
  const recipients = Array.isArray(payload.recipients) ? payload.recipients.map(String).map(roleName) : [];
  const evidence = Array.isArray(payload.evidence) ? payload.evidence.filter((row): row is string => typeof row === "string") : [];
  const model = typeof payload.model === "string" ? payload.model : "";
  const source = payload.source === "local" ? "本地规则" : payload.source === "fallback" ? "回退 · " + model : model;
  return (
    <li className="relative flex min-w-0 gap-3 pb-4 last:pb-0">
      <span className={`relative mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-xl ring-4 ring-white ${tool ? "bg-zinc-100 text-zinc-600" : role?.color ?? "bg-brand-50 text-brand-700"}`}>
        <Icon size={17} aria-hidden/>
      </span>
      <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
          <span className="text-sm font-semibold text-zinc-900">{roleName(node_name)}</span>
          {recipients.length > 0 && <span className="inline-flex max-w-full items-center gap-1 text-zinc-600">
            <ArrowRight size={13} aria-hidden/><span className="sr-only">交给</span>{recipients.join("、")}
          </span>}
          <span className={isChallenge ? "font-semibold text-amber-800" : "text-brand-700"}>{tool ? "工具 · " : ""}{action}</span>
          <span className="ml-auto text-zinc-500">第 {round} 轮</span>
        </div>
        {typeof payload.summary === "string" && <MessageBody text={payload.summary}/>}
        {tool && evidence.length > 0 && (
          <details className="mt-1 text-xs leading-5 text-zinc-700">
            <summary className="w-fit cursor-pointer text-brand-800">查看依据（{evidence.length}）</summary>
            <ul className="mt-1 list-disc space-y-1 rounded-lg bg-zinc-50 py-2 pl-6 pr-2">
              {evidence.map((row, i) => <li key={i}>{row}</li>)}
            </ul>
          </details>
        )}
        {Array.isArray(payload.assignments) && payload.assignments.length > 0 &&
          <ul className="mt-2 space-y-1 rounded-xl bg-zinc-50 px-3 py-2 text-xs leading-5 text-zinc-600">
            {payload.assignments.map((assignment, i) => (
              <li key={i}><strong className="mr-2 font-medium text-zinc-900">{roleName(String(assignment.role))}</strong>{String(assignment.goal)}</li>
            ))}
          </ul>}
        {source && <div className="mt-1 text-xs text-zinc-500" title={String(payload.trace_id ?? "")}>{source}</div>}
      </div>
    </li>
  );
}

export function AgentCollaboration({ task }: { task: TaskRecord }) {
  const [expanded, setExpanded] = useState(false);
  const running = isRunning(task);
  if (task.workflow_type === "custom_workflow") return null;

  const messages: HarnessEvent[] = [];
  const steps = new Map<string, string>();
  for (const event of task.events ?? []) {
    if (event.event_type === "node_retried") {
      // Only the surviving handoffs belong to the current approval and report.
      const count = event.payload.retained_records;
      if (typeof count === "number" && Number.isSafeInteger(count) && count >= 0) {
        messages.splice(count);
        steps.clear();
        for (const record of messages) steps.set(record.node_name, "node_completed");
      }
      continue;
    }
    if (event.event_type === "agent_message" || event.event_type === "agent_tool") messages.push(event);
    if (!roles[event.node_name]) continue;
    if (event.event_type === "node_entered" || event.event_type === "node_completed") {
      steps.set(event.node_name, event.event_type);
    } else if (!steps.has(event.node_name) && event.event_type === "agent_message") {
      steps.set(event.node_name, "agent_message");
    }
  }
  if (!running && !messages.length) return null;
  messages.reverse();
  const active = Array.from(steps).filter(([, state]) => state === "node_entered").map(([role]) => roleName(role));
  const challenges = messages.filter(e => e.payload.kind === "challenge").length;
  const toolCalls = messages.filter(e => e.event_type === "agent_tool").length;
  const highlights = [challenges && `${challenges} 次质疑`, toolCalls && `${toolCalls} 次工具调用`].filter(Boolean).join(" · ");
  const limit = task.status === "waiting_approval" && challenges ? 4 : 2;
  return (
    <section aria-label="智能体协作" className="overflow-hidden rounded-2xl border border-zinc-200 bg-white">
      <div className="border-b border-zinc-100 bg-gradient-to-r from-brand-50 to-zinc-50 px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="flex items-center gap-2 text-sm font-semibold"><Radar size={17} aria-hidden className="text-brand-700"/>智能体协作</h3>
          <div role="status" className="flex items-center gap-1.5 text-xs font-medium text-brand-800">
            {running ? <><Loader2 size={14} className="animate-spin"/>{active.length ? active.join("、") + "处理中" : "正在同步进度"}</>
              : <>{steps.size} 个角色{highlights && ` · ${highlights}`}</>}
          </div>
        </div>
        {!!steps.size && <ol aria-label="按首次执行排序的角色" className="mt-2 flex flex-wrap items-center gap-y-1 text-xs text-zinc-600">
          {Array.from(steps).map(([name, state], i) => (
            <li key={name} className="inline-flex shrink-0 items-center gap-1 py-0.5">
              {i > 0 && <ChevronRight className="mx-1 text-zinc-400" aria-hidden size={13}/>}
              {state === "node_completed" ? <Check className="text-teal-700" size={13} aria-label="完成"/> :
                task.status === "failed" && task.pending_node === name ? <CircleAlert className="text-rose-700" size={13} aria-label="失败"/> : null}
              <span className={state === "node_entered" && running ? "font-semibold text-brand-700" : ""}>{roleName(name)}</span>
            </li>
          ))}
        </ol>}
      </div>
      {!!messages.length && <ol aria-label="最新协作记录在前" className="relative mx-4 my-4 before:absolute before:bottom-3 before:left-4 before:top-2 before:border-l before:border-zinc-200">
        {messages.slice(0, expanded ? undefined : limit).map(event => <Message key={event.seq} event={event}/>)}
      </ol>}
      {messages.length > limit && (
        <button type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}
          className="flex w-full items-center justify-center gap-1.5 border-t border-zinc-100 py-2.5 text-xs font-medium text-brand-700 hover:bg-brand-50 focus-visible:-outline-offset-2">
          {expanded ? <ChevronUp size={14}/> : <ChevronDown size={14}/>}
          {expanded ? "收起更早的记录" : `查看更早的 ${messages.length - limit} 条记录`}
        </button>
      )}
    </section>
  );
}
