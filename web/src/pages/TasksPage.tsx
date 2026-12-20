import React, { useCallback, useEffect, useState } from "react";
import { Activity, AlertTriangle, Check, ChevronRight, ClipboardList, RefreshCw, RotateCcw, X } from "lucide-react";
import { api } from "../api/client";
import type { HarnessApproval, TaskRecord } from "../types/api";

interface TasksPageProps {
  onRefreshStatus: () => void;
}

type StatusFilter = "all" | "waiting_approval" | "completed" | "failed" | "rejected";

const statusLabels: Record<TaskRecord["status"], string> = {
  pending: "等待中",
  running: "执行中",
  waiting_approval: "待审批",
  completed: "已完成",
  failed: "失败",
  rejected: "已拒绝",
};

const statusStyle = (status: TaskRecord["status"]) => {
  if (status === "completed") return "bg-emerald-50 text-emerald-700 ring-emerald-200";
  if (status === "waiting_approval") return "bg-amber-50 text-amber-700 ring-amber-200";
  if (status === "failed" || status === "rejected") return "bg-rose-50 text-rose-700 ring-rose-200";
  return "bg-zinc-50 text-zinc-600 ring-zinc-200";
};

const workflowLabel = (workflow: string) => ({
  pr_review: "PR 风险审查",
  onboarding: "项目入职",
  architecture_governance: "架构治理",
  custom_workflow: "自定义 Workflow",
}[workflow] ?? workflow);

const eventHighlight = (eventType: string) => {
  if (["approval_requested", "approval_granted"].includes(eventType)) return "border-amber-200 bg-amber-50/70";
  if (["checkpoint_saved", "task_resumed", "node_retried"].includes(eventType)) return "border-orange-200 bg-orange-50/60";
  return "border-zinc-100 bg-white";
};

const prettyContent = (content: string, format: string) => {
  if (format !== "json") return content;
  try {
    return JSON.stringify(JSON.parse(content), null, 2);
  } catch {
    return content;
  }
};

export const TasksPage: React.FC<TasksPageProps> = ({ onRefreshStatus }) => {
  const [tasks, setTasks] = useState<TaskRecord[]>([]);
  const [approvals, setApprovals] = useState<HarnessApproval[]>([]);
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("all");
  const [workflowFilter, setWorkflowFilter] = useState("all");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selected, setSelected] = useState<TaskRecord | null>(null);
  const [reviewer, setReviewer] = useState("tech-lead");
  const [comment, setComment] = useState("");
  const [retryNode, setRetryNode] = useState("reporter");
  const [artifactMode, setArtifactMode] = useState<"rendered" | "json">("rendered");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadTasks = useCallback(async () => {
    try {
      const [taskList, pending] = await Promise.all([
        api.listTasks({
          status: statusFilter === "all" ? undefined : statusFilter,
          workflow_type: workflowFilter === "all" ? undefined : workflowFilter,
        }),
        api.listApprovals("pending"),
      ]);
      setTasks(taskList);
      setApprovals(pending);
      setSelectedId((current) => current ?? taskList[0]?.id ?? null);
      setError(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "任务列表加载失败");
    }
  }, [statusFilter, workflowFilter]);

  useEffect(() => {
    void loadTasks();
  }, [loadTasks]);

  useEffect(() => {
    if (!selectedId) {
      setSelected(null);
      return;
    }
    api
      .getTask(selectedId)
      .then((task) => {
        setSelected(task);
        setRetryNode(task.pending_node || "reporter");
      })
      .catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "任务详情加载失败"));
  }, [selectedId]);

  useEffect(() => {
    if (!selected || !["pending", "running"].includes(selected.status)) return;
    const timer = window.setInterval(() => {
      api.getTask(selected.id).then(setSelected).catch(() => undefined);
    }, 1200);
    return () => window.clearInterval(timer);
  }, [selected?.id, selected?.status]);

  const inspectApproval = async (approval: HarnessApproval) => {
    setSelectedId(approval.task_id);
    if (!tasks.some((task) => task.id === approval.task_id)) {
      try {
        setSelected(await api.getTask(approval.task_id));
      } catch (reason) {
        setError(reason instanceof Error ? reason.message : "审批任务加载失败");
      }
    }
  };

  const decide = async (decision: "approved" | "rejected") => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    try {
      setSelected(await api.decideApproval(selected.id, { decision, reviewer, comment }));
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
      setSelected(await api.retryTask(selected.id, { node_name: retryNode || undefined, actor: "developer" }));
      await loadTasks();
      onRefreshStatus();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "节点重试失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5">
      {error && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</div>}

      <div className="surface-card flex flex-wrap items-center justify-between gap-3 p-4">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-medium text-zinc-500">状态</span>
          <select className="input-field !w-40 !py-1.5" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value as StatusFilter)}>
            <option value="all">全部状态</option><option value="waiting_approval">待人工审批</option><option value="completed">已完成</option><option value="failed">失败</option><option value="rejected">已拒绝</option>
          </select>
          <span className="ml-2 text-xs font-medium text-zinc-500">工作流</span>
          <select className="input-field !w-48 !py-1.5" value={workflowFilter} onChange={(event) => setWorkflowFilter(event.target.value)}>
            <option value="all">全部 Workflow</option><option value="pr_review">PR 风险审查</option><option value="onboarding">项目入职</option><option value="architecture_governance">架构治理</option><option value="custom_workflow">自定义 Workflow</option>
          </select>
        </div>
        <button type="button" className="btn-secondary" onClick={() => void loadTasks()}><RefreshCw className="h-3.5 w-3.5" />刷新任务</button>
      </div>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        <section className="xl:col-span-4">
          {approvals.length > 0 && (
            <div className="mb-4 rounded-xl border border-amber-200 bg-amber-50 p-4">
              <div className="flex items-center gap-2 text-sm font-semibold text-amber-900"><AlertTriangle className="h-4 w-4" />{approvals.length} 个审批等待处理</div>
              <div className="mt-3 space-y-2">
                {approvals.slice(0, 4).map((approval) => (
                  <button type="button" key={approval.id} onClick={() => void inspectApproval(approval)} className="flex w-full items-center justify-between rounded-lg border border-amber-200/70 bg-white/70 px-3 py-2 text-left pressable">
                    <span className="min-w-0"><span className="block truncate text-xs font-medium text-amber-900">{approval.node_name}</span><span className="block truncate text-[11px] text-amber-700">{approval.reason}</span></span><ChevronRight className="h-4 w-4 shrink-0 text-amber-500" />
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="surface-card overflow-hidden">
            <div className="flex items-center justify-between border-b border-zinc-100 px-4 py-3"><div className="flex items-center gap-2 text-sm font-semibold text-zinc-900"><ClipboardList className="h-4 w-4 text-orange-500" />任务列表</div><span className="text-xs text-zinc-400">{tasks.length} 条</span></div>
            <div className="max-h-[680px] overflow-y-auto">
              {tasks.length === 0 && <div className="py-16 text-center text-sm text-zinc-400">当前筛选条件下没有任务</div>}
              {tasks.map((task) => (
                <button type="button" key={task.id} onClick={() => setSelectedId(task.id)} className={`w-full border-b border-zinc-100 px-4 py-3 text-left last:border-0 pressable ${selectedId === task.id ? "bg-orange-50/70" : "hover:bg-zinc-50"}`}>
                  <div className="flex items-start justify-between gap-2"><span className="truncate text-sm font-medium text-zinc-900">{task.title}</span><span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ring-1 ring-inset ${statusStyle(task.status)}`}>{statusLabels[task.status]}</span></div>
                  <div className="mt-1.5 flex items-center justify-between gap-2 text-[11px]"><span className="text-zinc-500">{workflowLabel(task.workflow_type)}</span><time className="text-zinc-400">{new Date(task.updated_at).toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })}</time></div>
                  <div className="mt-1 truncate font-mono text-[10px] text-zinc-400">{task.id}</div>
                </button>
              ))}
            </div>
          </div>
        </section>

        <section className="surface-card min-h-[650px] p-5 xl:col-span-8">
          {!selected ? (
            <div className="flex h-full min-h-[500px] flex-col items-center justify-center text-zinc-400"><Activity className="mb-3 h-10 w-10 text-zinc-200" /><p className="text-sm">选择任务查看完整 Harness 时间线与产物</p></div>
          ) : (
            <div className="space-y-5">
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-zinc-100 pb-4">
                <div><div className="flex items-center gap-2"><h2 className="text-base font-semibold text-zinc-950">{selected.title}</h2><span className={`rounded-full px-2 py-0.5 text-[11px] ring-1 ring-inset ${statusStyle(selected.status)}`}>{statusLabels[selected.status]}</span></div><div className="mt-1 font-mono text-xs text-zinc-400">{selected.id} · {workflowLabel(selected.workflow_type)}</div><div className="mt-1 text-xs text-zinc-500">Actor {selected.actor} · 更新于 {new Date(selected.updated_at).toLocaleString("zh-CN")}</div></div>
              </div>

              {selected.status === "waiting_approval" && (
                <div className="rounded-xl border border-amber-200 bg-amber-50 p-4">
                  <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-amber-900"><AlertTriangle className="h-4 w-4" />人工审批 · {selected.pending_node || "approval_gate"}</div>
                  <p className="mb-3 text-xs text-amber-800">{selected.approvals?.find((approval) => approval.status === "pending")?.reason}</p>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-3"><input className="input-field !bg-white" value={reviewer} onChange={(event) => setReviewer(event.target.value)} placeholder="Reviewer" /><input className="input-field !bg-white sm:col-span-2" value={comment} onChange={(event) => setComment(event.target.value)} placeholder="审批意见" /></div>
                  <div className="mt-3 flex gap-2"><button type="button" className="btn-primary !bg-emerald-600 hover:!bg-emerald-700" disabled={busy} onClick={() => void decide("approved")}><Check className="h-4 w-4" />批准并恢复</button><button type="button" className="btn-secondary !border-rose-200 !text-rose-600" disabled={busy} onClick={() => void decide("rejected")}><X className="h-4 w-4" />拒绝</button></div>
                </div>
              )}

              <div className="flex flex-wrap items-end gap-2 rounded-xl bg-zinc-50 p-3"><div className="min-w-40 flex-1"><label className="mb-1 block text-[11px] text-zinc-500">重试节点</label><input className="input-field !py-1.5 font-mono text-xs" value={retryNode} onChange={(event) => setRetryNode(event.target.value)} /></div><button type="button" className="btn-secondary" disabled={busy} onClick={() => void retry()}><RotateCcw className="h-3.5 w-3.5" />Retry Node</button></div>
              {selected.error && <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">{selected.error}</div>}

              <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
                <div>
                  <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-zinc-500">Full Harness Event Timeline</h3>
                  <div className="max-h-[480px] space-y-2 overflow-y-auto pr-1">
                    {(selected.events ?? []).map((event) => (
                      <div key={event.id} className={`rounded-lg border p-3 ${eventHighlight(event.event_type)}`}>
                        <div className="flex flex-wrap items-center gap-1.5"><span className="font-mono text-[10px] text-zinc-400">#{event.seq}</span><span className="text-xs font-semibold text-zinc-800">{event.node_name}</span><span className="rounded bg-white/80 px-1.5 py-0.5 font-mono text-[10px] text-zinc-500 ring-1 ring-inset ring-zinc-200/60">{event.event_type}</span></div>
                        <pre className="mt-2 max-h-28 overflow-auto whitespace-pre-wrap break-words font-mono text-[10px] leading-relaxed text-zinc-500">{JSON.stringify(event.payload, null, 2)}</pre>
                        <time className="mt-1 block text-[10px] text-zinc-400">{new Date(event.created_at).toLocaleTimeString("zh-CN")}</time>
                      </div>
                    ))}
                  </div>
                </div>

                <div>
                  <div className="mb-3 flex items-center justify-between"><h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-500">Artifacts</h3><div className="flex rounded-lg bg-zinc-100 p-0.5 text-[11px]"><button type="button" className={`rounded-md px-2 py-1 ${artifactMode === "rendered" ? "bg-white text-zinc-800 shadow-sm" : "text-zinc-500"}`} onClick={() => setArtifactMode("rendered")}>Markdown</button><button type="button" className={`rounded-md px-2 py-1 ${artifactMode === "json" ? "bg-white text-zinc-800 shadow-sm" : "text-zinc-500"}`} onClick={() => setArtifactMode("json")}>JSON</button></div></div>
                  <div className="max-h-[480px] space-y-3 overflow-y-auto pr-1">
                    {(selected.artifacts ?? []).map((artifact) => (
                      <div key={artifact.id} className="overflow-hidden rounded-xl border border-zinc-200"><div className="border-b border-zinc-100 bg-zinc-50 px-3 py-2"><div className="text-xs font-medium text-zinc-800">{artifact.title}</div><div className="text-[10px] text-zinc-400">{artifact.artifact_type}</div></div><pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words p-3 font-mono text-[11px] leading-relaxed text-zinc-600">{artifactMode === "json" ? JSON.stringify({ ...artifact, content: prettyContent(artifact.content, artifact.content_format) }, null, 2) : prettyContent(artifact.content, artifact.content_format)}</pre></div>
                    ))}
                    {(selected.artifacts ?? []).length === 0 && <div className="rounded-xl border border-dashed border-zinc-200 py-12 text-center text-xs text-zinc-400">此任务尚未生成产物</div>}
                  </div>
                </div>
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  );
};
