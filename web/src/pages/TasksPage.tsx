import { useEffect, useMemo, useRef, useState } from "react";
import { Check, ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight, Clock3, Inbox, RefreshCw, RotateCcw, Search, X } from "lucide-react";
import { AgentCollaboration } from "../components/AgentCollaboration";
import { TaskArtifacts } from "../components/TaskArtifacts";
import { useLiveTask } from "../hooks/useLiveTask";
import { api } from "../api/client";
import type { ProjectRecord, TaskHistoryPage, TaskRecord } from "../types/api";

interface TasksPageProps {
  initialId?: string;
  initialProjectId?: string;
  onRefreshStatus: () => void;
}

const statusLabels = {
  pending: "等待中",
  running: "执行中",
  waiting_approval: "待审批",
  completed: "已完成",
  failed: "失败",
  rejected: "已拒绝",
};

const statusStyle = (status: TaskRecord["status"]) => {
  if (status === "completed") return "bg-emerald-50 text-emerald-700";
  if (status === "waiting_approval") return "bg-amber-50 text-amber-800";
  if (status === "failed" || status === "rejected") return "bg-rose-50 text-rose-700";
  return "bg-zinc-50 text-zinc-600";
};

const workflows: Record<string, string> = {
  pr_review: "PR 风险审查",
  onboarding: "项目入职",
  architecture_governance: "架构治理",
  custom_workflow: "自定义 Workflow",
};

type HistoryQuery = Parameters<typeof api.listTaskPage>[0];
const firstPage = { limit: 20, offset: 0 };

export function TasksPage({ initialId, initialProjectId, onRefreshStatus }: TasksPageProps) {
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [projectError, setProjectError] = useState(false);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState<HistoryQuery>({ ...firstPage, project_id: initialProjectId, anchor_id: initialId });
  const [page, setPage] = useState<TaskHistoryPage | null>(null);
  const [selectedId, setSelectedId] = useState(initialId);
  const [outcome, setOutcome] = useState<{ id: string; status: TaskRecord["status"] }>();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [listVersion, setListVersion] = useState(0);
  const list = useRef<HTMLDivElement>(null);
  const detail = useRef<HTMLElement>(null);
  const projectNames = useMemo(() => new Map(projects.map(project => [
    project.id, project.name.replace(" (Current Workspace)", ""),
  ])), [projects]);
  const projectName = (id?: string | null) => id ? projectNames.get(id) ?? id : "未关联项目";

  useEffect(() => {
    let disposed = false;
    api.listProjects().then(items => {
      if (disposed) return;
      setProjects(items);
      setProjectError(false);
    }).catch(() => { if (!disposed) setProjectError(true); });
    return () => { disposed = true; };
  }, [refresh]);

  useEffect(() => {
    const q = search.trim() || undefined;
    if (q === query.q) return;
    const timer = window.setTimeout(() => {
      setPage(null);
      setSelectedId(undefined);
      setQuery(current => ({ ...current, q, offset: 0, anchor_id: undefined }));
    }, 250);
    return () => window.clearTimeout(timer);
  }, [search, query.q]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    api.listTaskPage(query, controller.signal).then(result => {
      if (controller.signal.aborted) return;
      setPage(result);
      // Never silently open a different approval when a requested task has left this filter.
      setSelectedId(current => current ?? result.items[0]?.id);
    }).catch(reason => {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "任务列表加载失败");
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [query, listVersion]);

  useEffect(() => {
    const pane = list.current;
    const active = pane?.querySelector<HTMLButtonElement>('[aria-current="true"]');
    if (!pane || !active) return;
    const top = active.offsetTop - pane.offsetTop;
    if (top < pane.scrollTop || top + active.offsetHeight > pane.scrollTop + pane.clientHeight) {
      pane.scrollTop = Math.max(0, top - (pane.clientHeight - active.offsetHeight) / 2);
    }
  }, [page, selectedId]);

  function navigate(next: HistoryQuery) {
    setPage(null);
    setOutcome(undefined);
    setSelectedId(next.anchor_id);
    setQuery(next);
  }

  function filter(changes: Partial<HistoryQuery>) {
    navigate({ ...query, q: search.trim() || undefined, offset: 0, anchor_id: undefined, ...changes });
  }

  function reset() {
    setSearch("");
    navigate({ ...firstPage });
  }

  function showTask(id: string) {
    if (page?.items.some(item => item.id === id)) setSelectedId(id);
    else filter({ anchor_id: id, status: "waiting_approval" });
    if (!window.matchMedia("(min-width: 1280px)").matches) detail.current?.scrollIntoView({ block: "start" });
  }

  function changePage(offset: number) {
    navigate({ ...query, offset, anchor_id: undefined });
  }

  function refreshPage() {
    setQuery({ ...query, offset: page?.offset ?? query.offset, anchor_id: selectedId });
    setRefresh(value => value + 1);
    onRefreshStatus();
  }

  function reconcile(record: TaskRecord) {
    setOutcome({ id: record.id, status: record.status });
    setListVersion(version => version + 1);
    onRefreshStatus();
  }

  const filtered = !!(search || query.status || query.workflow_type || query.project_id !== undefined);
  const selected = page?.items.find(item => item.id === selectedId);

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-2 items-end gap-3 sm:grid-cols-4 xl:grid-cols-[minmax(14rem,2fr)_minmax(0,1.35fr)_9rem_11rem_auto]">
        <label className="col-span-2 text-xs font-medium text-zinc-600 sm:col-span-4 xl:col-span-1">
          搜索任务
          <span className="relative mt-1 block">
            <Search size={16} className="pointer-events-none absolute left-3 top-3 text-zinc-500" />
            <input type="search" className="input-field h-10 pl-9" value={search} maxLength={200}
              placeholder="标题、任务 ID 或发起人" onChange={event => setSearch(event.target.value)} />
          </span>
        </label>
        <label className="min-w-0 text-xs font-medium text-zinc-600">项目
          <select className="input-field mt-1 h-10 truncate" value={query.project_id ?? "all"}
            onChange={event => filter({ project_id: event.target.value === "all" ? undefined : event.target.value })}>
            <option value="all">全部项目</option>
            <option value="">未关联项目</option>
            {query.project_id && !projects.some(project => project.id === query.project_id) &&
              <option value={query.project_id}>{query.project_id}</option>}
            {projects.map(project => <option key={project.id} value={project.id}>{projectName(project.id)}</option>)}
          </select>
        </label>
        <label className="text-xs font-medium text-zinc-600">状态
          <select className="input-field mt-1 h-10" value={query.status ?? "all"}
            onChange={event => filter({ status: event.target.value === "all" ? undefined : event.target.value })}>
            <option value="all">全部状态</option>
            {Object.entries(statusLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <label className="text-xs font-medium text-zinc-600">工作流
          <select className="input-field mt-1 h-10" value={query.workflow_type ?? "all"}
            onChange={event => filter({ workflow_type: event.target.value === "all" ? undefined : event.target.value })}>
            <option value="all">全部工作流</option>
            {Object.entries(workflows).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <button type="button" className="btn-secondary h-10" disabled={loading} onClick={refreshPage}>
          <RefreshCw size={15} className={loading ? "animate-spin" : ""} />刷新任务
        </button>
      </div>
      {projectError && <p role="alert" className="text-sm text-amber-800">暂时无法加载项目名称，请刷新任务重试。</p>}
      {error && <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</div>}

      {!!page?.pending_count && query.status !== "waiting_approval" && (
        <section aria-label="待处理审批" className="rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-amber-900">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="flex items-center gap-2 text-sm font-semibold">
              <Clock3 size={16} />{page.pending_count} 个审批等待处理
            </h2>
            <button type="button" className="flex items-center gap-1 text-sm font-medium hover:underline"
              onClick={() => filter({ status: "waiting_approval" })}>查看全部待审批<ChevronRight size={15} /></button>
          </div>
          <div className="mt-2 grid grid-cols-[repeat(auto-fit,minmax(min(100%,15rem),1fr))] gap-1">
            {page.pending.map(approval => (
              <button type="button" key={approval.id} onClick={() => showTask(approval.task_id)}
                title={approval.reason} className="min-w-0 rounded-lg px-2 py-1.5 text-left hover:bg-amber-100">
                <span className="block truncate text-sm font-medium">{approval.title}</span>
                <span className="block truncate text-xs text-amber-800">
                  {projectName(approval.project_id)} · {approval.task_id.slice(-6)} · {approval.reason}
                </span>
              </button>
            ))}
          </div>
        </section>
      )}

      <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-12">
        <section aria-label="任务列表" aria-busy={loading} className="surface-card overflow-hidden xl:col-span-4">
          <div className="flex items-center justify-between gap-2 border-b border-zinc-100 px-4 py-3">
            <h2 className="text-sm font-semibold text-zinc-900">任务列表</h2>
            {filtered && <button type="button" onClick={reset} className="text-xs font-medium text-brand-700 hover:underline">清空筛选</button>}
            <span role="status" className="text-xs tabular-nums text-zinc-500">
              {loading ? "读取中…" : page && `共 ${page.total} 条`}
            </span>
          </div>
          <div ref={list} className="max-h-64 overflow-y-auto xl:max-h-[clamp(20rem,calc(100dvh-29rem),40rem)]">
            {!page?.items.length && (
              <div className="flex flex-col items-center gap-2 px-3 py-12 text-center text-sm text-zinc-500">
                <Inbox size={26} />
                {error ? "读取失败，请刷新任务" : !page ? "正在加载任务…" : filtered ? "没有符合筛选条件的任务" : "还没有任务"}
              </div>
            )}
            {page?.items.map(task => (
              <button type="button" key={task.id} aria-current={task.id === selectedId}
                onClick={() => showTask(task.id)}
                className="block w-full border-b border-zinc-100 px-4 py-3 text-left last:border-0 hover:bg-zinc-50 focus-visible:outline-offset-[-2px] aria-[current=true]:bg-brand-50 aria-[current=true]:shadow-[inset_3px_0_0_var(--accent)]">
                <span className="flex items-center justify-between gap-2">
                  <span className="truncate text-sm font-medium text-zinc-900" title={task.title}>{task.title}</span>
                  <span className={`status-pill shrink-0 ${statusStyle(task.status)}`}>{statusLabels[task.status]}</span>
                </span>
                <span className="mt-1.5 flex items-center justify-between gap-2 text-xs text-zinc-600">
                  <span className="truncate">{projectName(task.project_id)} · {task.actor}</span>
                  <time dateTime={task.updated_at} className="shrink-0 tabular-nums">
                    {new Date(task.updated_at).toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })}
                  </time>
                </span>
                <span className="mt-1 block truncate text-xs text-zinc-500">{workflows[task.workflow_type] ?? task.workflow_type} · {task.id.slice(-6)}</span>
              </button>
            ))}
          </div>
          {page && page.total > page.limit && (
            <nav aria-label="任务分页" className="flex items-center justify-between border-t border-zinc-100 px-2 py-2">
              <button type="button" className="btn-ghost !px-1 disabled:opacity-50" aria-label="第一页" title="第一页"
                disabled={loading || page.offset === 0} onClick={() => changePage(0)}>
                <ChevronsLeft size={16} />
              </button>
              <button type="button" className="btn-ghost !px-1 disabled:opacity-50" disabled={loading || page.offset === 0}
                onClick={() => changePage(Math.max(0, page.offset - page.limit))}>
                <ChevronLeft size={15} />上一页
              </button>
              <span className="text-xs tabular-nums text-zinc-600">{Math.floor(page.offset / page.limit) + 1} / {Math.ceil(page.total / page.limit)}</span>
              <button type="button" className="btn-ghost !px-1 disabled:opacity-50" disabled={loading || page.offset + page.limit >= page.total}
                onClick={() => changePage(page.offset + page.limit)}>
                下一页<ChevronRight size={15} />
              </button>
              <button type="button" className="btn-ghost !px-1 disabled:opacity-50" aria-label="最后一页" title="最后一页"
                disabled={loading || page.offset + page.limit >= page.total}
                onClick={() => changePage(Math.floor((page.total - 1) / page.limit) * page.limit)}>
                <ChevronsRight size={16} />
              </button>
            </nav>
          )}
        </section>

        <section ref={detail} aria-label="任务详情" className="surface-card scroll-mt-4 p-4 [overflow-wrap:anywhere] sm:p-5 xl:col-span-8">
          {selected ? (
            <TaskDetail key={selected.id} summary={selected} refresh={refresh} project={projectName(selected.project_id)} onChanged={reconcile} />
          ) : selectedId && page && outcome?.id === selectedId ? (
            <div className="space-y-3 py-12 text-center text-sm">
              <p role="status">任务 {selectedId} {statusLabels[outcome.status]}，已移出当前筛选结果。</p>
              <button type="button" className="btn-secondary" onClick={() => filter({ status: undefined, anchor_id: selectedId })}>
                查看更新后的任务
              </button>
            </div>
          ) : (
            <p role="status" className="py-12 text-center text-sm text-zinc-500 xl:py-36">
              {loading ? "正在加载…" : selectedId && page ? "所选任务已不在当前筛选结果中，请重新选择。" : "选择一条任务查看详情"}
            </p>
          )}
        </section>
      </div>
    </div>
  );
}

interface TaskDetailProps {
  summary: TaskRecord;
  project: string;
  refresh: number;
  onChanged: (record: TaskRecord) => void;
}

function TaskDetail({ summary, project, refresh, onChanged }: TaskDetailProps) {
  const { id, status, updated_at } = summary;
  const lastRefresh = useRef(refresh);
  const [selected, setSelected] = useState<TaskRecord | null>(null);
  const [reviewer, setReviewer] = useState("tech-lead");
  const [draft, setDraft] = useState({ id: "", text: "" });
  const [retryNode, setRetryNode] = useState("reporter");
  const [eventsOpen, setEventsOpen] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const pending = selected?.approvals?.find(approval => approval.status === "pending");
  const comment = pending?.id === draft.id ? draft.text : "";

  useEffect(() => {
    if (busy) return;
    // A decision can complete after leaving this task and opening it again.
    // Reconcile a changed summary, but reuse a matching POST or live snapshot.
    if (lastRefresh.current === refresh && selected?.status === status && selected.updated_at === updated_at) return;
    lastRefresh.current = refresh;
    const controller = new AbortController();
    setSelected(null);
    setError("");
    api.getTask(id, controller.signal).then(task => {
      if (controller.signal.aborted) return;
      setSelected(task);
      setRetryNode(task.status === "failed" ? task.pending_node || "reporter" : "reporter");
    }).catch(reason => {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "任务详情加载失败");
    });
    return () => controller.abort();
  }, [id, refresh, status, updated_at]);

  const unreachable = useLiveTask(selected, setSelected, record => {
    if (record.status === "failed") setRetryNode(record.pending_node || "reporter");
    onChanged(record);
  });

  async function update(action: "approved" | "rejected" | "retry") {
    if (!selected || busy) return;
    if (action !== "retry" && !pending) return;
    setBusy(true);
    setError("");
    try {
      const updated = action === "retry"
        ? await api.retryTask(id, { node_name: retryNode || undefined, actor: "developer" })
        : await api.decideApproval(id, { approval_id: pending!.id, decision: action, reviewer, comment });
      setSelected(updated);
      setRetryNode(updated.status === "failed" ? updated.pending_node || "reporter" : "reporter");
      onChanged(updated);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : action === "retry" ? "节点重试失败" : "审批操作失败");
    } finally {
      setBusy(false);
    }
  }

  if (!selected) return error
    ? <p role="alert" className="text-sm text-rose-700">{error}，请刷新任务重试。</p>
    : <p role="status" className="py-12 text-center text-sm text-zinc-500">正在加载详情…</p>;

  const canRetry = selected.workflow_type !== "custom_workflow" && (selected.status === "failed" || selected.status === "completed");
  return (
    <div className="space-y-5">
      <div className="border-b border-zinc-100 pb-4">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-lg font-semibold text-zinc-950">{selected.title}</h2>
          <span className={`status-pill ${statusStyle(selected.status)}`}>{statusLabels[selected.status]}</span>
        </div>
        <div className="mt-1 text-sm text-zinc-600">{project} · {workflows[selected.workflow_type] ?? selected.workflow_type} · {selected.actor}</div>
        <div className="mt-1 font-mono text-xs text-zinc-500">{selected.id}</div>
      </div>
      {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
      {unreachable && <p role="status" className="text-sm text-amber-800">暂时无法同步任务进度，正在自动重试…</p>}
      <AgentCollaboration task={selected} />

      {selected.status === "waiting_approval" && (
        <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4">
          <div className="text-sm font-semibold text-amber-900">审批 {selected.pending_node || "approval_gate"}</div>
          <p className="mt-1 text-sm text-amber-800">{pending ? pending.reason : "无法读取审批记录，请刷新任务。"}</p>
          <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-3">
            <input className="input-field" value={reviewer} disabled={busy} onChange={event => setReviewer(event.target.value)} aria-label="审核人" placeholder="审核人" />
            <input className="input-field sm:col-span-2" value={comment} disabled={busy || !pending}
              onChange={event => pending && setDraft({ id: pending.id, text: event.target.value })} aria-label="审批意见" placeholder="审批意见" />
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            <button type="button" className="btn-primary" disabled={busy || !pending} onClick={() => void update("approved")}><Check size={16} />批准并恢复</button>
            <button type="button" className="btn-secondary" disabled={busy || !pending} onClick={() => void update("rejected")}><X size={16} />拒绝</button>
          </div>
        </div>
      )}

      {selected.error && <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">{selected.error}。{canRetry ? "请确认失败节点后重试。" : "请检查已执行节点的结果，再从画布发起新运行。"}</div>}

      {canRetry && (
        <div className="flex flex-wrap items-end gap-2">
          <label className="min-w-40 flex-1 text-xs text-zinc-500">重试节点
            <input className="input-field mt-1 !py-1.5 font-mono text-xs" value={retryNode} onChange={event => setRetryNode(event.target.value)} />
          </label>
          <button type="button" className="btn-secondary" disabled={busy} onClick={() => void update("retry")}><RotateCcw size={14} />重试节点</button>
        </div>
      )}
      <TaskArtifacts artifacts={selected.artifacts ?? []} />

      <button type="button" className="text-sm font-medium text-zinc-600" aria-expanded={eventsOpen} onClick={() => setEventsOpen(open => !open)}>
        {eventsOpen ? "收起事件记录" : `查看事件记录（${selected.events?.length ?? 0}）`}
      </button>
      {eventsOpen && (
        <div className="max-h-[420px] space-y-2 overflow-y-auto">
          {(selected.events ?? []).map(event => (
            <div key={event.id} className="rounded-xl border border-zinc-100 p-3">
              <div className="flex flex-wrap items-center gap-1.5 text-xs">
                <span className="font-mono text-zinc-500">#{event.seq}</span>
                <span className="font-semibold text-zinc-800">{event.node_name}</span>
                <span className="text-zinc-500">{event.event_type}</span>
              </div>
              <pre className="mt-2 max-h-28 overflow-auto whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-zinc-500">{JSON.stringify(event.payload, null, 2)}</pre>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
