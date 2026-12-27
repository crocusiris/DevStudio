import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight, BookOpen, Check, ChevronDown, ChevronRight, Copy, FolderGit2, GitPullRequest,
  History, Inbox, Loader2, Network, Play, Plus, Send, SlidersHorizontal, X,
} from "lucide-react";
import { AgentCollaboration } from "../components/AgentCollaboration";
import { forgetRunningTask, isRunning, readRunningTask, rememberRunningTask, useLiveTask } from "../hooks/useLiveTask";
import { DiffEditor } from "../components/DiffEditor";
import { WorkflowArt } from "../components/WorkflowArt";
import { api } from "../api/client";
import type { BusinessWorkflowType, HarnessArtifact, ProjectRecord, TaskRecord } from "../types/api";

interface WorkspacePageProps {
  activeWorkflow: BusinessWorkflowType;
  onWorkflowChange: (workflow: BusinessWorkflowType) => void;
  projectId: string;
  onProjectChange: (projectId: string) => void;
  onOpenTasks: (taskId?: string) => void;
  onRefreshStatus: () => void;
}

interface CoachTurn {
  question: string;
  answer: string;
  citations: Array<{ source_path: string; score: number; snippet: string }>;
  active_memories_used: string[];
  follow_up_questions: string[];
}

const SAMPLE_DIFF = `diff --git a/app/config.py b/app/config.py
--- a/app/config.py
+++ b/app/config.py
@@ -4,2 +4,3 @@ class Settings:
     database_url = os.getenv("DATABASE_URL")
-    stripe_secret_key = os.getenv("STRIPE_SECRET_KEY")
+    stripe_secret_key = "demo_hardcoded_secret_placeholder_01"
+    verify_tls = False
@@ -18,1 +19,3 @@ def update_user(user_id, role):
     db.execute(f"UPDATE users SET role = '{role}' WHERE id = {user_id}")
+    # TODO: add tests before release
+    cache.clear()`;

const workflows: Array<{ id: BusinessWorkflowType; label: string; hint: string; icon: typeof GitPullRequest }> = [
  { id: "pr_review", label: "PR 变更风险审查", hint: "排查变更风险与测试缺口", icon: GitPullRequest },
  { id: "onboarding", label: "项目入职与学习", hint: "生成架构导览与学习计划", icon: BookOpen },
  { id: "architecture_governance", label: "架构与技术债治理", hint: "分析模块耦合与规范偏差", icon: Network },
];

const statusLabels: Record<TaskRecord["status"], string> = {
  pending: "等待中",
  running: "执行中",
  waiting_approval: "待审批",
  completed: "已完成",
  failed: "失败",
  rejected: "已拒绝",
};

const asRecord = (value: unknown): Record<string, unknown> =>
  value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};

const asList = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);

const displayValue = (value: unknown): string => {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return JSON.stringify(value ?? {});
};

export const WorkspacePage: React.FC<WorkspacePageProps> = ({
  activeWorkflow,
  onWorkflowChange,
  projectId,
  onProjectChange,
  onOpenTasks,
  onRefreshStatus,
}) => {
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const registerDialog = useRef<HTMLDialogElement>(null);
  const [registerError, setRegisterError] = useState("");
  const [compare, setCompare] = useState(false);
  const [base, setBase] = useState("main");
  const [target, setTarget] = useState("HEAD");
  const [recentError, setRecentError] = useState(false);
  const results = useRef<HTMLElement>(null);
  const [projectName, setProjectName] = useState("");
  const [projectPath, setProjectPath] = useState("");
  const [projectDescription, setProjectDescription] = useState("");
  const [diffText, setDiffText] = useState("");
  const [learningGoal, setLearningGoal] = useState("理解系统架构、核心调用链与贡献流程");
  const [experienceLevel, setExperienceLevel] = useState<"junior" | "mid" | "senior">("mid");
  const [teamStandards, setTeamStandards] = useState("所有外部输入必须校验\n高风险变更需要人工审批");
  const [focusAreas, setFocusAreas] = useState("循环依赖, 模块耦合, 架构漂移, 测试缺口");
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [actor, setActor] = useState("developer");
  const [collection, setCollection] = useState("default");
  const [memoryScopeType, setMemoryScopeType] = useState<"project" | "team" | "user">("project");
  const [memoryScopeId, setMemoryScopeId] = useState("default");
  const [requireApproval, setRequireApproval] = useState(false);
  const [task, setTask] = useState<TaskRecord | null>(null);
  const [restoring, setRestoring] = useState(false);
  const context = useRef(0);
  const recentRequest = useRef(0);
  const [recent, setRecent] = useState<TaskRecord[] | null>(null);
  const [reviewer, setReviewer] = useState("tech-lead");
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [copiedArtifact, setCopiedArtifact] = useState<string | null>(null);
  const [coachQuestion, setCoachQuestion] = useState("这个项目的核心请求链路是怎样的？");
  const [coachTurns, setCoachTurns] = useState<CoachTurn[]>([]);
  const [coachBusy, setCoachBusy] = useState(false);
  const [eventsOpen, setEventsOpen] = useState(false);

  const selectedProject = projects.find((project) => project.id === projectId);

  const loadRecent = () => {
    const seq = ++recentRequest.current;
    setRecentError(false);
    api.listTasks({ summary: true })
      .then(items => { if (recentRequest.current === seq) setRecent(items.slice(0, 6)); })
      .catch(() => { if (recentRequest.current === seq) setRecentError(true); });
  };

  useEffect(() => {
    api.listProjects()
      .then((items) => {
        setProjects(items);
        if (!projectId) {
          const workspace = items.find((item) => item.name.includes("Current Workspace")) ?? items[0];
          if (workspace) onProjectChange(workspace.id);
        }
      })
      .catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "项目加载失败"));
    loadRecent();
  }, []);

  useEffect(() => {
    const scope = ++context.current;
    setTask(null);
    setCoachTurns([]);
    setError(null);
    setEventsOpen(false);
    setRestoring(false);
    const saved = readRunningTask();
    if (!saved || saved.projectId !== projectId || saved.workflow !== activeWorkflow) return;

    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 10000);
    setRestoring(true);
    api.getTask(saved.id, controller.signal)
      .then(record => {
        if (scope !== context.current || record.id !== saved.id || record.workflow_type !== saved.workflow) return;
        setTask(record);
        if (!isRunning(record)) forgetRunningTask(record.id);
      })
      .catch(() => {
        if (scope === context.current) setError("暂时无法恢复任务，请从最近任务查看进度。");
      })
      .finally(() => {
        window.clearTimeout(timeout);
        if (scope === context.current) setRestoring(false);
      });
    return () => {
      context.current++;
      window.clearTimeout(timeout);
      controller.abort();
    };
  }, [projectId, activeWorkflow]);

  const unreachable = useLiveTask(task, setTask, () => {
    onRefreshStatus();
    loadRecent();
  });

  useEffect(() => {
    setBase(selectedProject?.name.includes("Current Workspace") ? "main" : selectedProject?.default_branch || "main");
    setTarget("HEAD");
    setDiffText("");
  }, [projectId]);

  useEffect(() => {
    if (task) results.current?.scrollIntoView({ block: "start" });
  }, [task?.id]);

  const workflowMeta = useMemo(() => {
    if (activeWorkflow === "pr_review") return { title: "审查这次变更", cta: "开始审查" };
    if (activeWorkflow === "onboarding") return { title: "准备入职导览", cta: "生成学习手册" };
    return { title: "检查架构与规范", cta: "开始治理分析" };
  }, [activeWorkflow]);

  const registerProject = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!projectName.trim() || !projectPath.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const project = await api.createProject({
        name: projectName.trim(),
        root_path: projectPath.trim(),
        description: projectDescription.trim(),
      });
      setProjects((current) => [project, ...current]);
      onProjectChange(project.id);
      setProjectName("");
      setProjectPath("");
      setProjectDescription("");
      registerDialog.current?.close();
      setNotice(`已注册项目 ${project.name}`);
      onRefreshStatus();
    } catch (reason) {
      setRegisterError(reason instanceof Error ? reason.message : "项目注册失败");
    } finally {
      setBusy(false);
    }
  };

  const startDisabled = busy || coachBusy || restoring || isRunning(task);
  const startTask = async () => {
    if (startDisabled) return;
    const scope = context.current;
    if (activeWorkflow === "pr_review" && (compare ? !base.trim() || !target.trim() : !diffText.trim())) {
      setError(compare ? "请填写基准分支和目标分支。" : "请粘贴 Diff、导入文件或选择分支对比。");
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const nextTask = await api.startTask({
        workflow_type: activeWorkflow,
        project_id: projectId || null,
        actor,
        collection,
        memory_scope_type: memoryScopeType,
        memory_scope_id: memoryScopeId,
        require_approval: requireApproval,
        diff_text: activeWorkflow === "pr_review" && !compare ? diffText : "",
        base_branch: base.trim(),
        target_branch: target.trim(),
        ...(activeWorkflow === "onboarding" && { learning_goal: learningGoal, experience_level: experienceLevel }),
        ...(activeWorkflow === "architecture_governance" && {
          team_standards: teamStandards.split(/[,，\n]/).map(item => item.trim()).filter(Boolean),
          focus_areas: focusAreas.split(/[,，\n]/).map(item => item.trim()).filter(Boolean),
        }),
      });
      if (isRunning(nextTask)) rememberRunningTask({ id: nextTask.id, projectId, workflow: activeWorkflow });
      if (scope !== context.current) return;
      setCoachTurns([]);
      setEventsOpen(false);
      setTask(nextTask);
      onRefreshStatus();
      loadRecent();
    } catch (reason) {
      if (scope === context.current) setError(reason instanceof Error ? reason.message : "任务启动失败");
    } finally {
      setBusy(false);
    }
  };

  const decideApproval = async (decision: "approved" | "rejected") => {
    if (!task) return;
    setBusy(true);
    setError(null);
    try {
      const updated = await api.decideApproval(task.id, {
        approval_id: task.approvals?.find(a => a.status === "pending")?.id,
        decision, reviewer, comment,
      });
      setTask(current => current?.id === updated.id ? updated : current);
      setComment("");
      setNotice(decision === "approved" ? "审批通过，任务已恢复执行" : "已拒绝并终止当前任务");
      onRefreshStatus();
      loadRecent();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "审批操作失败");
    } finally {
      setBusy(false);
    }
  };

  const retryTask = async () => {
    if (!task) return;
    setBusy(true);
    setError(null);
    try {
      const node = task.status === "failed" ? task.pending_node || undefined : "reporter";
      const updated = await api.retryTask(task.id, { node_name: node, actor });
      setTask(current => current?.id === updated.id ? updated : current);
      onRefreshStatus();
      loadRecent();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "节点重试失败");
    } finally {
      setBusy(false);
    }
  };

  const copyArtifact = async (artifact: HarnessArtifact) => {
    await navigator.clipboard.writeText(artifact.content);
    setCopiedArtifact(artifact.id);
    window.setTimeout(() => setCopiedArtifact(null), 1500);
  };

  const askCoach = async (questionOverride?: string) => {
    const question = (questionOverride ?? coachQuestion).trim();
    if (!question) return;
    setCoachBusy(true);
    setError(null);
    try {
      const history = coachTurns.slice(-4).flatMap((turn) => [
        { role: "user", content: turn.question },
        { role: "assistant", content: turn.answer },
      ]);
      const response = (await api.coachChat({
        project_id: projectId || undefined,
        question,
        collection,
        actor,
        memory_scope_type: memoryScopeType,
        memory_scope_id: memoryScopeId,
        history,
      })) as CoachTurn;
      setCoachTurns((current) => [...current, response]);
      setCoachQuestion("");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "项目陪练调用失败");
    } finally {
      setCoachBusy(false);
    }
  };

  const review = asRecord(task?.state.review);
  const onboarding = asRecord(task?.state.onboarding);
  const initialFollowUps = asList(onboarding.follow_up_questions).filter((item): item is string => typeof item === "string");
  const latestCoach = coachTurns[coachTurns.length - 1];
  const verdict = displayValue(review.verdict ?? "");
  const canRetry = task?.status === "failed" || task?.status === "completed";

  return (
    <div className="space-y-5">
      <header className="flex flex-wrap items-center justify-between gap-3 pb-0.5">
        <h1 className="text-[26px] font-bold tracking-tight">新建任务</h1>
        <div className="flex min-w-0 max-w-full items-center gap-2 max-sm:w-full">
          <label className="relative min-w-0 flex-1">
            <FolderGit2 size={17} className="pointer-events-none absolute left-3 top-2.5 text-zinc-600"/>
            <select aria-label="目标项目" className="input-field max-w-full appearance-none truncate pl-10 pr-9 sm:w-60"
              title={selectedProject?.root_path} disabled={busy || coachBusy} value={projectId}
              onChange={event => { setNotice(null); onProjectChange(event.target.value); }}>
              <option value="">当前工作目录</option>
              {projects.map(project => (
                <option key={project.id} value={project.id}>{project.name.replace(" (Current Workspace)", " · 当前项目")}</option>
              ))}
            </select>
            <ChevronDown size={15} className="pointer-events-none absolute right-3 top-3 text-zinc-500"/>
          </label>
          <button type="button" className="btn-secondary h-[38px] shrink-0" disabled={busy || coachBusy}
            onClick={() => { setRegisterError(""); registerDialog.current?.showModal(); }}>
            <Plus size={16}/>注册本地项目
          </button>
        </div>
      </header>
      <dialog className="w-[450px] max-w-[92vw] rounded-2xl bg-white p-6 text-zinc-900 shadow-xl" ref={registerDialog} aria-label="注册本地项目">
        <div className="mb-5 flex items-center justify-between">
          <h2 className="text-lg font-semibold">注册本地项目</h2>
          <button className="btn-ghost" aria-label="关闭" onClick={() => registerDialog.current?.close()}><X size={16}/></button>
        </div>
        <form onSubmit={registerProject} className="grid gap-4 text-sm">
          <label>项目名称<input className="input-field mt-1.5" placeholder="项目名称" value={projectName} onChange={event => setProjectName(event.target.value)} required /></label>
          <label>服务端仓库路径<input className="input-field mt-1.5 font-mono" placeholder="/absolute/path/to/project" value={projectPath} onChange={event => setProjectPath(event.target.value)} required /></label>
          <label>项目描述<input className="input-field mt-1.5" placeholder="项目描述（可选）" value={projectDescription} onChange={event => setProjectDescription(event.target.value)} /></label>
          {registerError && <p role="alert" className="text-rose-700">{registerError}</p>}
          <button className="btn-primary mt-1" disabled={busy || !projectName.trim() || !projectPath.trim()} type="submit">保存项目</button>
        </form>
      </dialog>
      <div className="grid gap-3 md:grid-cols-3 xl:gap-4" role="radiogroup" aria-label="任务类型">
        {workflows.map(item => (
          <label key={item.id} className="workflow-choice">
            <input type="radio" className="peer absolute inset-0 z-20 h-full w-full cursor-pointer opacity-0" name="workflow" disabled={busy || coachBusy} checked={item.id === activeWorkflow}
              onChange={() => { setNotice(null); onWorkflowChange(item.id); }}/>
            <span className="mb-2 grid h-4 w-4 place-items-center rounded-full border border-zinc-300 bg-white text-white peer-checked:border-brand-600 peer-checked:bg-brand-600 max-md:hidden">
              {item.id === activeWorkflow && <Check size={12} strokeWidth={3}/>}
            </span>
            <span className="relative z-10 text-base font-semibold tracking-tight text-zinc-900 peer-checked:text-brand-800">{item.label}</span>
            <span className="relative z-10 mt-1 text-xs leading-5 text-zinc-500">{item.hint}</span>
            <WorkflowArt type={item.id}/>
          </label>
        ))}
      </div>

      <section className="surface-card p-4 sm:p-5" aria-label={workflowMeta.title}
        onKeyDown={event => {
          if ((event.ctrlKey || event.metaKey) && event.key === "Enter" && !event.repeat && !event.nativeEvent.isComposing) {
            event.preventDefault();
            void startTask();
          }
        }}>
        {activeWorkflow === "pr_review" ?
          <DiffEditor value={diffText} onChange={setDiffText} onExample={() => setDiffText(SAMPLE_DIFF)}
            compare={compare} onCompare={value => { setCompare(value); setError(null); }}
            base={base} target={target} onBase={setBase} onTarget={setTarget}/> :
          <h2 className="mb-4 text-base font-semibold">{workflowMeta.title}</h2>}
        {activeWorkflow === "onboarding" && (
          <div className="grid gap-3 sm:grid-cols-[1fr_180px]">
            <label className="text-xs font-medium text-zinc-600">学习目标<textarea className="input-field mt-1.5" rows={3} value={learningGoal} onChange={(event) => setLearningGoal(event.target.value)} /></label>
            <label className="text-xs font-medium text-zinc-600">经验阶段
              <select className="input-field mt-1.5" value={experienceLevel} onChange={(event) => setExperienceLevel(event.target.value as typeof experienceLevel)}>
                <option value="junior">初级</option><option value="mid">中级</option><option value="senior">高级</option>
              </select>
            </label>
          </div>
        )}
        {activeWorkflow === "architecture_governance" && (
          <div className="grid gap-3">
            <label className="text-xs font-medium text-zinc-600">团队规范，每行一条<textarea className="input-field mt-1.5" rows={3} value={teamStandards} onChange={(event) => setTeamStandards(event.target.value)} /></label>
            <label className="text-xs font-medium text-zinc-600">关注点<textarea className="input-field mt-1.5" rows={2} value={focusAreas} onChange={(event) => setFocusAreas(event.target.value)} /></label>
          </div>
        )}

        {advancedOpen && (
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <label className="text-xs text-zinc-500">执行者<input className="input-field mt-1" value={actor} onChange={(event) => setActor(event.target.value)} /></label>
            <label className="text-xs text-zinc-500">RAG 集合<input className="input-field mt-1" value={collection} onChange={(event) => setCollection(event.target.value)} /></label>
            <label className="text-xs text-zinc-500">记忆范围
              <select className="input-field mt-1" value={memoryScopeType} onChange={(event) => setMemoryScopeType(event.target.value as typeof memoryScopeType)}>
                <option value="project">project</option><option value="team">team</option><option value="user">user</option>
              </select>
            </label>
            <label className="text-xs text-zinc-500">范围 ID<input className="input-field mt-1" value={memoryScopeId} onChange={(event) => setMemoryScopeId(event.target.value)} /></label>
          </div>
        )}
        {error && <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700" role="alert">{error}</div>}
        <div className="mt-4 flex flex-wrap items-center gap-4">
          <button type="button" className="flex items-center gap-2 text-[13px] font-medium text-zinc-600 hover:text-brand-700" aria-expanded={advancedOpen} onClick={() => setAdvancedOpen(open => !open)}>
            <SlidersHorizontal size={15}/>高级参数 <ChevronDown className={advancedOpen ? "rotate-180" : ""} size={14}/>
          </button>
          <span className="h-4 border-l border-zinc-200"/>
          <label className="flex cursor-pointer items-center gap-2 text-[13px] text-zinc-600" title="开启后，生成报告前必须经过人工审批">
            <input type="checkbox" className="peer sr-only" checked={requireApproval} onChange={event => setRequireApproval(event.target.checked)} />
            <span className="relative h-[18px] w-8 rounded-full bg-zinc-300 transition-colors after:absolute after:left-[3px] after:top-[3px] after:h-3 after:w-3 after:rounded-full after:bg-white after:shadow-sm after:transition-transform peer-checked:bg-brand-600 peer-checked:after:translate-x-[14px] peer-focus-visible:ring-2 peer-focus-visible:ring-brand-600 peer-focus-visible:ring-offset-2"/>
            人工审批
          </label>
          <button type="button" className="btn-primary ml-auto !gap-2 !px-5 !py-2.5 max-sm:w-full" disabled={startDisabled}
            aria-keyshortcuts="Control+Enter Meta+Enter" title="Ctrl / ⌘ + Enter" onClick={() => void startTask()}>
            {busy || restoring || isRunning(task) ? <Loader2 size={16} className="animate-spin"/> : <Play size={15} fill="currentColor"/>}
            {restoring ? "正在恢复任务…" : busy ? "处理中…" : isRunning(task) ? "执行中…" : workflowMeta.cta}
          </button>
        </div>
      </section>
      {notice && <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{notice}</div>}

      {task && (
        <section ref={results} className="surface-card scroll-mt-4 space-y-4 p-5">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold text-zinc-900">{task.title}</h2>
              <p className="mt-1 text-sm text-zinc-500">{statusLabels[task.status]}{verdict ? ` · 判定 ${verdict}` : ""}</p>
            </div>
            <button type="button" className="btn-secondary" onClick={() => onOpenTasks(task.id)}>在任务页打开</button>
          </div>

          {unreachable && <p role="status" className="text-sm text-amber-800">暂时无法同步任务进度，正在自动重试…</p>}
          <AgentCollaboration key={task.id} task={task}/>

          {task.status === "waiting_approval" && (
            <div className="rounded-2xl border border-amber-200 bg-amber-50 p-4">
              <div className="text-sm font-semibold text-amber-900">下一步：人工审批</div>
              <p className="mt-1 text-sm text-amber-800">{task.approvals?.find((approval) => approval.status === "pending")?.reason || "高风险节点等待确认后才会生成报告。"}</p>
              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                <input className="input-field" value={reviewer} onChange={(event) => setReviewer(event.target.value)} placeholder="审核人" />
                <input className="input-field" value={comment} onChange={(event) => setComment(event.target.value)} placeholder="审核意见" />
              </div>
              <div className="mt-3 flex gap-2">
                <button type="button" className="btn-primary" disabled={busy} onClick={() => void decideApproval("approved")}>批准并继续</button>
                <button type="button" className="btn-secondary" disabled={busy} onClick={() => void decideApproval("rejected")}>拒绝</button>
              </div>
            </div>
          )}

          {task.error && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{task.error}。可以重试失败节点。</div>}
          {canRetry && (
            <button type="button" className="btn-secondary" disabled={busy} onClick={() => void retryTask()}>
              {task.status === "failed" ? "重试失败节点" : "重新生成报告"}
            </button>
          )}

          <div className="space-y-3">
            {(task.artifacts ?? []).map((artifact) => (
              <article key={artifact.id} className="overflow-hidden rounded-2xl border border-zinc-200">
                <div className="flex items-center justify-between border-b border-zinc-100 px-3 py-2">
                  <div className="min-w-0">
                    <div className="truncate text-sm font-medium text-zinc-800">{artifact.title}</div>
                    <div className="text-xs text-zinc-500">{artifact.artifact_type}</div>
                  </div>
                  <button type="button" className="btn-ghost !p-1.5" onClick={() => void copyArtifact(artifact)} aria-label="复制产物">
                    {copiedArtifact === artifact.id ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
                  </button>
                </div>
                <pre className="max-h-80 overflow-auto whitespace-pre-wrap break-words p-3 font-mono text-xs leading-relaxed text-zinc-600">{artifact.content}</pre>
              </article>
            ))}
          </div>

          <button type="button" className="text-sm font-medium text-zinc-600" onClick={() => setEventsOpen((open) => !open)}>
            {eventsOpen ? "收起事件记录" : `查看事件记录（${task.events?.length ?? 0}）`}
          </button>
          {eventsOpen && (
            <ol className="divide-y divide-zinc-100 rounded-2xl border border-zinc-200">
              {(task.events ?? []).map((event) => (
                <li key={event.id} className="px-3 py-2 text-xs">
                  <span className="font-mono text-zinc-400">#{event.seq}</span>{" "}
                  <span className="font-medium text-zinc-800">{event.node_name}</span>{" "}
                  <span className="text-zinc-500">{event.event_type}</span>
                </li>
              ))}
            </ol>
          )}

          {activeWorkflow === "onboarding" && task.status === "completed" && (
            <div className="border-t border-zinc-100 pt-4">
              <h3 className="mb-3 text-sm font-semibold text-zinc-900">继续追问这个项目</h3>
              <div className="space-y-3">
                {coachTurns.map((turn, index) => (
                  <div key={`${turn.question}-${index}`} className="space-y-2">
                    <div className="rounded-2xl bg-brand-50 px-3 py-2 text-sm text-brand-900">{turn.question}</div>
                    <div className="rounded-2xl bg-zinc-50 px-3 py-2 text-sm leading-6 text-zinc-700">
                      <div className="whitespace-pre-wrap">{turn.answer}</div>
                      {turn.citations.map((citation, citationIndex) => (
                        <div key={`${citation.source_path}-${citationIndex}`} className="mt-2 font-mono text-xs text-zinc-500">{citation.source_path}</div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
              <div className="mt-3 flex flex-wrap gap-1.5">
                {(latestCoach?.follow_up_questions ?? initialFollowUps).map((question) => (
                  <button type="button" key={question} className="rounded-full border border-zinc-200 px-2.5 py-1 text-left text-xs text-zinc-600 hover:bg-brand-50" onClick={() => void askCoach(question)}>{question}</button>
                ))}
              </div>
              <form className="mt-3 flex gap-2" onSubmit={(event) => { event.preventDefault(); void askCoach(); }}>
                <input className="input-field" value={coachQuestion} onChange={(event) => setCoachQuestion(event.target.value)} placeholder="继续追问项目架构" />
                <button type="submit" className="btn-primary !px-2.5" disabled={coachBusy} aria-label="发送问题">{coachBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}</button>
              </form>
            </div>
          )}
        </section>
      )}

      <section className="pt-2">
        <div className="mb-3.5 flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-lg font-semibold"><History size={19}/>最近任务</h2>
          <button type="button" className="flex items-center gap-1 text-[13px] font-medium text-brand-700" onClick={() => onOpenTasks()}>查看全部<ArrowRight size={14}/></button>
        </div>
        <div className="surface-card overflow-hidden">
          {recentError ? (
            <p role="alert" className="p-6 text-center text-sm text-rose-700">读取任务失败 <button className="underline" onClick={loadRecent}>重试</button></p>
          ) : !recent ? <p className="p-6 text-center text-sm text-zinc-500">正在读取任务…</p> : !recent.length ? (
            <div className="flex flex-col items-center gap-2 py-8 text-sm text-zinc-500">
              <Inbox size={27} className="mb-1 text-zinc-400"/>
              还没有任务，运行后可在这里查看报告和审批进度。
            </div>
          ) : (
            <ul className="divide-y divide-zinc-100">
              {recent.map(item => {
                const Icon = workflows.find(w => w.id === item.workflow_type)?.icon ?? Network;
                const tint = item.workflow_type === "pr_review" ? "bg-brand-50 text-brand-700" : item.workflow_type === "onboarding" ? "bg-teal-50 text-teal-700" : "bg-blue-50 text-blue-700";
                const state = item.status === "completed" ? "bg-emerald-50 text-emerald-700" : item.status === "waiting_approval" ? "bg-amber-50 text-amber-800" :
                  ["failed","rejected"].includes(item.status) ? "bg-rose-50 text-rose-700" : "bg-zinc-100 text-zinc-600";
                return (
                  <li key={item.id}>
                    <button type="button" className="grid w-full grid-cols-[1fr_auto] items-center gap-x-3 gap-y-1 px-4 py-3 text-left hover:bg-zinc-50 sm:grid-cols-[2fr_1fr_90px_105px_18px] sm:px-5"
                      onClick={() => onOpenTasks(item.id)}>
                      <span className="flex min-w-0 items-center gap-3 text-sm font-medium">
                        <span className={`rounded-lg p-2 ${tint}`}><Icon size={16}/></span>
                        <span className="truncate">{item.title}</span>
                      </span>
                      <span className="hidden truncate text-[13px] text-zinc-500 sm:block">{projects.find(p => p.id === item.project_id)?.name.replace(" (Current Workspace)", "") ?? "—"}</span>
                      <span className={`status-pill justify-self-start gap-1.5 ${state}`}><span className="h-1.5 w-1.5 rounded-full bg-current"/>{statusLabels[item.status]}</span>
                      <time className="pl-11 text-xs tabular-nums text-zinc-500 sm:pl-0">{new Date(item.updated_at).toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })}</time>
                      <ChevronRight size={15} className="hidden text-zinc-400 sm:block"/>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </section>
    </div>
  );
};
