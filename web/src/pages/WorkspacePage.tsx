import React, { useEffect, useMemo, useState } from "react";
import { BookOpen, Check, ChevronDown, ChevronUp, Copy, GitPullRequest, Loader2, Network, Play, Plus, Send } from "lucide-react";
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
index 91a32bc..8ef21a0 100644
--- a/app/config.py
+++ b/app/config.py
@@ -4,6 +4,8 @@ class Settings:
     database_url = os.getenv("DATABASE_URL")
+    stripe_secret_key = "demo_hardcoded_secret_placeholder_01"
+    verify_tls = False
@@ -18,3 +20,5 @@ def update_user(user_id, role):
     db.execute(f"UPDATE users SET role = '{role}' WHERE id = {user_id}")
+    # TODO: add tests before release
+    cache.clear()`;

const workflows: Array<{ id: BusinessWorkflowType; label: string; hint: string; icon: typeof GitPullRequest }> = [
  { id: "pr_review", label: "PR 变更风险审查", hint: "分析 Diff、调用链和测试缺口", icon: GitPullRequest },
  { id: "onboarding", label: "项目入职与学习", hint: "生成架构导览和学习计划", icon: BookOpen },
  { id: "architecture_governance", label: "架构与技术债治理", hint: "检查耦合、循环依赖和规范", icon: Network },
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
  const [registerOpen, setRegisterOpen] = useState(false);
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
  const [recent, setRecent] = useState<TaskRecord[]>([]);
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
    api.listTasks({ summary: true }).then((items) => setRecent(items.slice(0, 6))).catch(() => undefined);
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
    setTask(null);
    setCoachTurns([]);
    setError(null);
    setEventsOpen(false);
  }, [projectId, activeWorkflow]);

  useEffect(() => {
    if (!task || !["pending", "running"].includes(task.status)) return;
    const timer = window.setInterval(() => {
      api.getTask(task.id)
        .then((latest) => {
          setTask(latest);
          if (!["pending", "running"].includes(latest.status)) {
            onRefreshStatus();
            loadRecent();
          }
        })
        .catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "任务刷新失败"));
    }, 1200);
    return () => window.clearInterval(timer);
  }, [task?.id, task?.status, onRefreshStatus]);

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
      setRegisterOpen(false);
      setNotice(`已注册项目 ${project.name}`);
      onRefreshStatus();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "项目注册失败");
    } finally {
      setBusy(false);
    }
  };

  const startTask = async () => {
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
        diff_text: diffText,
        learning_goal: learningGoal,
        experience_level: experienceLevel,
        team_standards: teamStandards.split(/[,\n]/).map((item) => item.trim()).filter(Boolean),
        focus_areas: focusAreas.split(/[,\n]/).map((item) => item.trim()).filter(Boolean),
      });
      setTask(nextTask);
      onRefreshStatus();
      loadRecent();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "任务启动失败");
    } finally {
      setBusy(false);
    }
  };

  const decideApproval = async (decision: "approved" | "rejected") => {
    if (!task) return;
    setBusy(true);
    setError(null);
    try {
      setTask(await api.decideApproval(task.id, {
        approval_id: task.approvals?.find(a => a.status === "pending")?.id,
        decision, reviewer, comment,
      }));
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
      setTask(await api.retryTask(task.id, { node_name: node, actor }));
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
  const analysis = asRecord(task?.state.analysis);
  const onboarding = asRecord(task?.state.onboarding);
  const initialFollowUps = asList(onboarding.follow_up_questions).filter((item): item is string => typeof item === "string");
  const latestCoach = coachTurns[coachTurns.length - 1];
  const verdict = displayValue(review.verdict ?? "");
  const canRetry = task?.status === "failed" || task?.status === "completed";

  return (
    <div className="space-y-8">
      <header className="space-y-2">
        <h1 className="text-[28px] font-semibold tracking-tight text-zinc-900">今天要处理哪一个仓库？</h1>
        <p className="max-w-[62ch] text-sm leading-6 text-zinc-500">先确认目标项目，再选择任务。没有运行结果时，这里只保留输入和最近任务。</p>
      </header>

      {error && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700" role="alert">{error}</div>}
      {notice && <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{notice}</div>}

      <section className="space-y-3">
        <div className="flex flex-wrap items-end gap-3">
          <label className="min-w-[240px] flex-1 text-sm font-medium text-zinc-700">
            目标项目
            <select className="input-field mt-1.5" value={projectId} onChange={(event) => { setNotice(null); onProjectChange(event.target.value); }}>
              <option value="">当前工作目录</option>
              {projects.map((project) => (
                <option key={project.id} value={project.id}>{project.name}</option>
              ))}
            </select>
          </label>
          <button type="button" className="btn-secondary" onClick={() => setRegisterOpen((open) => !open)}>
            <Plus className="h-3.5 w-3.5" /> 注册本地项目
          </button>
        </div>
        <p className="truncate font-mono text-xs text-zinc-500">{selectedProject?.root_path || "未指定项目时，任务使用当前工作目录。"}</p>
        {registerOpen && (
          <form onSubmit={registerProject} className="grid gap-2 rounded-2xl border border-zinc-200 bg-zinc-50 p-3 sm:grid-cols-2">
            <input className="input-field" placeholder="项目名称" value={projectName} onChange={(event) => setProjectName(event.target.value)} required />
            <input className="input-field font-mono text-xs" placeholder="/absolute/path/to/project" value={projectPath} onChange={(event) => setProjectPath(event.target.value)} required />
            <input className="input-field sm:col-span-2" placeholder="项目描述（可选）" value={projectDescription} onChange={(event) => setProjectDescription(event.target.value)} />
            <button className="btn-secondary sm:col-span-2" disabled={busy} type="submit">保存项目</button>
          </form>
        )}
      </section>

      <section>
        <div className="mb-3 text-sm font-medium text-zinc-700">任务类型</div>
        <div className="grid gap-2 md:grid-cols-3" role="radiogroup" aria-label="任务类型">
          {workflows.map((item) => {
            const Icon = item.icon;
            const active = item.id === activeWorkflow;
            return (
              <button
                key={item.id}
                type="button"
                role="radio"
                aria-checked={active}
                className={`rounded-2xl border px-4 py-3 text-left pressable ${active ? "border-brand-300 bg-brand-50" : "border-zinc-200 bg-white hover:bg-zinc-50"}`}
                onClick={() => { setNotice(null); onWorkflowChange(item.id); }}
              >
                <span className="flex items-center gap-2 text-sm font-medium text-zinc-900"><Icon className="h-4 w-4 text-brand-600" />{item.label}</span>
                <span className="mt-1 block text-xs leading-5 text-zinc-500">{item.hint}</span>
              </button>
            );
          })}
        </div>
      </section>

      <section className="rounded-[20px] border border-zinc-200 bg-zinc-50/70 p-4 sm:p-5">
        <div className="mb-3 flex items-center justify-between gap-3">
          <h2 className="text-base font-semibold text-zinc-900">{workflowMeta.title}</h2>
          {activeWorkflow === "pr_review" && (
            <button type="button" className="text-xs font-medium text-brand-700" onClick={() => setDiffText(SAMPLE_DIFF)}>填入高风险示例</button>
          )}
        </div>

        {activeWorkflow === "pr_review" && (
          <textarea className="input-field min-h-44 font-mono text-xs leading-relaxed" placeholder="粘贴 unified diff。留空时只比较已提交的分支差异。" value={diffText} onChange={(event) => setDiffText(event.target.value)} />
        )}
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

        <button type="button" className="mt-3 flex items-center gap-1 text-xs font-medium text-zinc-600" onClick={() => setAdvancedOpen((open) => !open)}>
          高级参数 {advancedOpen ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
        </button>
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
            <label className="flex items-start gap-2 text-xs text-zinc-700 sm:col-span-2">
              <input type="checkbox" className="mt-0.5" checked={requireApproval} onChange={(event) => setRequireApproval(event.target.checked)} />
              报告生成前需要人工审批
            </label>
          </div>
        )}

        <button type="button" className="btn-primary mt-4" disabled={busy} onClick={() => void startTask()}>
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}
          {workflowMeta.cta}
        </button>
      </section>

      {task && (
        <section className="space-y-4 border-t border-zinc-200 pt-6">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 className="text-lg font-semibold text-zinc-900">{task.title}</h2>
              <p className="mt-1 text-sm text-zinc-500">{statusLabels[task.status]}{verdict ? ` · 判定 ${verdict}` : ""}</p>
            </div>
            <button type="button" className="btn-secondary" onClick={() => onOpenTasks(task.id)}>在任务页打开</button>
          </div>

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

      <section>
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-zinc-900">最近任务</h2>
          <button type="button" className="text-xs font-medium text-brand-700" onClick={() => onOpenTasks()}>查看全部</button>
        </div>
        {recent.length === 0 ? (
          <p className="text-sm text-zinc-500">还没有任务。选好项目并运行后，结果会出现在这里。</p>
        ) : (
          <ul className="divide-y divide-zinc-100 rounded-2xl border border-zinc-200">
            {recent.map((item) => (
              <li key={item.id}>
                <button type="button" className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left hover:bg-zinc-50" onClick={() => onOpenTasks(item.id)}>
                  <span className="min-w-0">
                    <span className="block truncate text-sm font-medium text-zinc-900">{item.title}</span>
                    <span className="mt-0.5 block text-xs text-zinc-500">{statusLabels[item.status]}</span>
                  </span>
                  <time className="shrink-0 text-xs text-zinc-400">{new Date(item.updated_at).toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" })}</time>
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
};
