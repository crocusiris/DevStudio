import React, { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, Check, RefreshCw, RotateCcw, X } from "lucide-react";
import { AgentCollaboration } from "../components/AgentCollaboration";
import { useLiveTask } from "../hooks/useLiveTask";
import { api } from "../api/client";
import type { HarnessApproval, TaskRecord } from "../types/api";

interface TasksPageProps {
  initialId?: string | null;
  onRefreshStatus: () => void;
}

type StatusFilter = "all" | TaskRecord["status"];

const statusLabels: Record<TaskRecord["status"], string> = {
  pending: "等待中",
  running: "执行中",
  waiting_approval: "待审批",
  completed: "已完成",
  failed: "失败",
  rejected: "已拒绝",
};

const statusStyle = (status: TaskRecord["status"]) => {
  if (status === "completed") return "bg-emerald-50 text-emerald-700";
  if (status === "waiting_approval") return "bg-amber-50 text-amber-700";
  if (status === "failed" || status === "rejected") return "bg-rose-50 text-rose-700";
  return "bg-zinc-50 text-zinc-600";
};

const workflowLabel = (workflow: string) => ({
  pr_review: "PR 风险审查",
  onboarding: "项目入职",
  architecture_governance: "架构治理",
  custom_workflow: "自定义 Workflow",
}[workflow] ?? workflow);

const prettyContent = (content: string, format: string) => {
  if (format !== "json") return content;
  try {
    return JSON.stringify(JSON.parse(content), null, 2);
  } catch {
    return content;
  }
};

export const TasksPage: React.FC<TasksPageProps> = ({ initialId, onRefreshStatus }) => {
  const [tasks, setTasks] = useState<TaskRecord[]>([]);
  const [approvals, setApprovals] = useState<HarnessApproval[]>([]);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [workflowFilter, setWorkflowFilter] = useState("all");
  const [selectedId, setSelectedId] = useState<string | null>(initialId ?? null);
  const [detail, setSelected] = useState<TaskRecord | null>(null);
  const selected = detail?.id === selectedId ? detail : null;
  const [reviewer, setReviewer] = useState("tech-lead");
  const [comment, setComment] = useState("");
  const [retryNode, setRetryNode] = useState("reporter");
  const [artifactMode, setArtifactMode] = useState<"rendered" | "json">("rendered");
  const [eventsOpen, setEventsOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const requestSeq = useRef(0);

  const loadTasks = useCallback(async () => {
    const seq = ++requestSeq.current;
    try {
      const [taskList, pending] = await Promise.all([
        api.listTasks({
          status: statusFilter === "all" ? undefined : statusFilter,
          workflow_type: workflowFilter === "all" ? undefined : workflowFilter,
          summary: true,
        }),
        api.listApprovals("pending"),
      ]);
      if (seq !== requestSeq.current) return;
      setTasks(taskList);
      setApprovals(pending);
      setSelectedId((current) => {
        if (current && taskList.some((task) => task.id === current)) return current;
        if (initialId && taskList.some((task) => task.id === initialId)) return initialId;
        return taskList[0]?.id ?? null;
      });
      setError(null);
    } catch (reason) {
      if (seq !== requestSeq.current) return;
      setError(reason instanceof Error ? reason.message : "任务列表加载失败");
    }
  }, [statusFilter, workflowFilter, initialId]);

  useEffect(() => {
    void loadTasks();
  }, [loadTasks]);

  useEffect(() => {
    if (initialId) setSelectedId(initialId);
  }, [initialId]);

  useEffect(() => {
    if (!selectedId) {
      setSelected(null);
      return;
    }
    const controller = new AbortController();
    setSelected(current => current?.id === selectedId ? current : null);
    setComment("");
    api.getTask(selectedId, controller.signal)
      .then((task) => {
        if (controller.signal.aborted) return;
        setSelected(task);
        setRetryNode(task.status === "failed" ? task.pending_node || "reporter" : "reporter");
        setEventsOpen(false);
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "任务详情加载失败");
      });
    return () => controller.abort();
  }, [selectedId]);

  const unreachable = useLiveTask(selected, setSelected, record => {
    if (record.status === "failed") setRetryNode(record.pending_node || "reporter");
    void loadTasks();
    onRefreshStatus();
  });

  const inspectApproval = async (approval: HarnessApproval) => {
    setSelectedId(approval.task_id);
  };

  const decide = async (decision: "approved" | "rejected") => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await api.decideApproval(selected.id, {
        approval_id: selected.approvals?.find(a => a.status === "pending")?.id,
        decision, reviewer, comment,
      });
      setSelected(current => current?.id === updated.id ? updated : current);
      setComment("");
      await loadTasks();
      onRefreshStatus();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "审批操作失败");
    } finally {
      setBusy(false);
    }
  };

  const retry = async () => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await api.retryTask(selected.id, { node_name: retryNode || undefined, actor: "developer" });
      setSelected(current => current?.id === updated.id ? updated : current);
      await loadTasks();
      onRefreshStatus();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "节点重试失败");
    } finally {
      setBusy(false);
    }
  };

  const canRetry = selected?.workflow_type !== "custom_workflow"
    && (selected?.status === "failed" || selected?.status === "completed");

  return (
    <div className="space-y-5">
      {error && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700" role="alert">{error}</div>}

      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <label className="text-xs font-medium text-zinc-500">状态
            <select className="input-field mt-1 !w-40 !py-1.5" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value as StatusFilter)}>
              <option value="all">全部状态</option>
              <option value="pending">等待中</option>
              <option value="running">执行中</option>
              <option value="waiting_approval">待人工审批</option>
              <option value="completed">已完成</option>
              <option value="failed">失败</option>
              <option value="rejected">已拒绝</option>
            </select>
          </label>
          <label className="text-xs font-medium text-zinc-500">工作流
            <select className="input-field mt-1 !w-48 !py-1.5" value={workflowFilter} onChange={(event) => setWorkflowFilter(event.target.value)}>
              <option value="all">全部 Workflow</option><option value="pr_review">PR 风险审查</option><option value="onboarding">项目入职</option><option value="architecture_governance">架构治理</option><option value="custom_workflow">自定义 Workflow</option>
            </select>
          </label>
        </div>
        <button type="button" className="btn-secondary" onClick={() => void loadTasks()}><RefreshCw className="h-3.5 w-3.5" />刷新任务</button>
      </div>

      {approvals.length > 0 && (
        <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-amber-900"><AlertTriangle className="h-4 w-4" />{approvals.length} 个审批等待处理</div>
          <div className="mt-3 divide-y divide-amber-100">
            {approvals.slice(0, 4).map((approval) => (
              <button type="button" key={approval.id} onClick={() => void inspectApproval(approval)} className="flex w-full items-center justify-between py-2 text-left">
                <span className="min-w-0"><span className="block truncate text-sm font-medium text-amber-900">{approval.node_name}</span><span className="block truncate text-xs text-amber-700">{approval.reason}</span></span>
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        <section className="xl:col-span-4">
          <div className="surface-card overflow-hidden">
            <div className="flex items-center justify-between border-b border-zinc-100 px-4 py-3">
              <div className="text-sm font-semibold text-zinc-900">任务列表</div>
              <span className="text-xs text-zinc-400">{tasks.length} 条</span>
            </div>
            <div className="max-h-64 overflow-y-auto xl:max-h-[680px]">
              {tasks.length === 0 && <div className="py-16 text-center text-sm text-zinc-400">当前筛选条件下没有任务</div>}
              {tasks.map((task) => (
                <button type="button" key={task.id} onClick={() => setSelectedId(task.id)} className={`w-full border-b border-zinc-100 px-4 py-3 text-left last:border-0 ${selectedId === task.id ? "bg-brand-50 text-brand-800" : "hover:bg-zinc-50"}`}>
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-sm font-medium text-zinc-900">{task.title}</span>
                    <span className={`status-pill shrink-0 ${statusStyle(task.status)}`}>{statusLabels[task.status]}</span>
                  </div>
                  <div className="mt-1.5 flex items-center justify-between gap-2 text-xs text-zinc-500">
                    <span>{workflowLabel(task.workflow_type)}</span>
                    <time>{new Date(task.updated_at).toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })}</time>
                  </div>
                </button>
              ))}
            </div>
          </div>
        </section>

        <section className="surface-card min-h-[420px] p-5 xl:col-span-8">
          {!selected ? (
            <div className="flex min-h-[320px] items-center justify-center text-sm text-zinc-400">选择一条任务，先看结论和下一步操作。</div>
          ) : (
            <div className="space-y-5">
              <div className="border-b border-zinc-100 pb-4">
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-lg font-semibold text-zinc-950">{selected.title}</h2>
                  <span className={`status-pill ${statusStyle(selected.status)}`}>{statusLabels[selected.status]}</span>
                </div>
                <div className="mt-1 text-sm text-zinc-500">{workflowLabel(selected.workflow_type)} · {selected.actor}</div>
                <div className="mt-1 font-mono text-xs text-zinc-400">{selected.id}</div>
              </div>

              {unreachable && <p role="status" className="text-sm text-amber-800">暂时无法同步任务进度，正在自动重试…</p>}
              <AgentCollaboration key={selected.id} task={selected}/>

              {selected.status === "waiting_approval" && (
                <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4">
                  <div className="text-sm font-semibold text-amber-900">下一步：审批 {selected.pending_node || "approval_gate"}</div>
                  <p className="mt-1 text-sm text-amber-800">{selected.approvals?.find((approval) => approval.status === "pending")?.reason}</p>
                  <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-3">
                    <input className="input-field" value={reviewer} onChange={(event) => setReviewer(event.target.value)} placeholder="审核人" />
                    <input className="input-field sm:col-span-2" value={comment} onChange={(event) => setComment(event.target.value)} placeholder="审批意见" />
                  </div>
                  <div className="mt-3 flex gap-2">
                    <button type="button" className="btn-primary" disabled={busy} onClick={() => void decide("approved")}><Check className="h-4 w-4" />批准并恢复</button>
                    <button type="button" className="btn-secondary" disabled={busy} onClick={() => void decide("rejected")}><X className="h-4 w-4" />拒绝</button>
                  </div>
                </div>
              )}

              {selected.error && <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">{selected.error}。{canRetry ? "请确认失败节点后重试。" : "请检查已执行节点的结果，再从画布发起新运行。"}</div>}

              {canRetry && (
                <div className="flex flex-wrap items-end gap-2">
                  <label className="min-w-40 flex-1 text-xs text-zinc-500">重试节点
                    <input className="input-field mt-1 !py-1.5 font-mono text-xs" value={retryNode} onChange={(event) => setRetryNode(event.target.value)} />
                  </label>
                  <button type="button" className="btn-secondary" disabled={busy} onClick={() => void retry()}><RotateCcw className="h-3.5 w-3.5" />重试节点</button>
                </div>
              )}

              <div>
                <div className="mb-3 flex items-center justify-between">
                  <h3 className="text-sm font-semibold text-zinc-900">报告与产物</h3>
                  <div className="flex rounded-lg bg-zinc-100 p-0.5 text-xs">
                    <button type="button" className={`rounded-md px-2 py-1 ${artifactMode === "rendered" ? "bg-white text-zinc-800" : "text-zinc-500"}`} onClick={() => setArtifactMode("rendered")}>正文</button>
                    <button type="button" className={`rounded-md px-2 py-1 ${artifactMode === "json" ? "bg-white text-zinc-800" : "text-zinc-500"}`} onClick={() => setArtifactMode("json")}>JSON</button>
                  </div>
                </div>
                <div className="space-y-3">
                  {(selected.artifacts ?? []).map((artifact) => (
                    <article key={artifact.id} className="overflow-hidden rounded-2xl border border-zinc-200">
                      <div className="border-b border-zinc-100 px-3 py-2">
                        <div className="text-sm font-medium text-zinc-800">{artifact.title}</div>
                        <div className="text-xs text-zinc-400">{artifact.artifact_type}</div>
                      </div>
                      <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words p-3 font-mono text-xs leading-relaxed text-zinc-600">{artifactMode === "json" ? JSON.stringify({ ...artifact, content: prettyContent(artifact.content, artifact.content_format) }, null, 2) : prettyContent(artifact.content, artifact.content_format)}</pre>
                    </article>
                  ))}
                  {(selected.artifacts ?? []).length === 0 && <div className="rounded-2xl border border-dashed border-zinc-200 py-10 text-center text-sm text-zinc-400">这份任务还没有产物。若正在等待审批，报告会在批准后生成。</div>}
                </div>
              </div>

              <button type="button" className="text-sm font-medium text-zinc-600" onClick={() => setEventsOpen((open) => !open)}>
                {eventsOpen ? "收起事件记录" : `查看事件记录（${selected.events?.length ?? 0}）`}
              </button>
              {eventsOpen && (
                <div className="max-h-[420px] space-y-2 overflow-y-auto">
                  {(selected.events ?? []).map((event) => (
                    <div key={event.id} className="rounded-xl border border-zinc-100 p-3">
                      <div className="flex flex-wrap items-center gap-1.5 text-xs">
                        <span className="font-mono text-zinc-400">#{event.seq}</span>
                        <span className="font-semibold text-zinc-800">{event.node_name}</span>
                        <span className="text-zinc-500">{event.event_type}</span>
                      </div>
                      <pre className="mt-2 max-h-28 overflow-auto whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-zinc-500">{JSON.stringify(event.payload, null, 2)}</pre>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </section>
      </div>
    </div>
  );
};
