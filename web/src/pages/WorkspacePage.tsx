import React, { useEffect, useMemo, useState } from "react";
import {
  BookOpen,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  GitPullRequest,
  Loader2,
  Network,
  Play,
  Plus,
  RotateCcw,
  Send,
  ShieldAlert,
} from "lucide-react";
import { api } from "../api/client";
import { SlidingTabs } from "../components/SlidingTabs";
import type { BusinessWorkflowType, HarnessArtifact, ProjectRecord, TaskRecord } from "../types/api";

interface WorkspacePageProps {
  activeWorkflow: BusinessWorkflowType;
  onWorkflowChange: (workflow: BusinessWorkflowType) => void;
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

const workflowTabs = [
  { id: "pr_review" as const, label: "PR 变更风险审查" },
  { id: "onboarding" as const, label: "项目入职与学习" },
  { id: "architecture_governance" as const, label: "架构与技术债治理" },
];

const asRecord = (value: unknown): Record<string, unknown> =>
  value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : {};

const asList = (value: unknown): unknown[] => (Array.isArray(value) ? value : []);

const displayValue = (value: unknown): string => {
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return JSON.stringify(value ?? {});
};

const statusClass = (status: TaskRecord["status"]) => {
  if (status === "completed") return "border-emerald-200 bg-emerald-50 text-emerald-700";
  if (status === "waiting_approval") return "border-amber-200 bg-amber-50 text-amber-700";
  if (status === "failed" || status === "rejected") return "border-rose-200 bg-rose-50 text-rose-700";
  return "border-zinc-200 bg-zinc-50 text-zinc-600";
};

export const WorkspacePage: React.FC<WorkspacePageProps> = ({
  activeWorkflow,
  onWorkflowChange,
  onRefreshStatus,
}) => {
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [projectId, setProjectId] = useState("");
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
  const [reviewer, setReviewer] = useState("tech-lead");
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [copiedArtifact, setCopiedArtifact] = useState<string | null>(null);
  const [coachQuestion, setCoachQuestion] = useState("这个项目的核心请求链路是怎样的？");
  const [coachTurns, setCoachTurns] = useState<CoachTurn[]>([]);
  const [coachBusy, setCoachBusy] = useState(false);

  useEffect(() => {
    api
      .listProjects()
      .then(setProjects)
      .catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "项目加载失败"));
  }, []);

  useEffect(() => {
    if (!task || !["pending", "running"].includes(task.status)) return;
    const timer = window.setInterval(() => {
      api
        .getTask(task.id)
        .then((latest) => {
          setTask(latest);
          if (!["pending", "running"].includes(latest.status)) onRefreshStatus();
        })
        .catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "任务刷新失败"));
    }, 1200);
    return () => window.clearInterval(timer);
  }, [task?.id, task?.status, onRefreshStatus]);

  const workflowMeta = useMemo(() => {
    if (activeWorkflow === "pr_review") return { icon: GitPullRequest, title: "变更风险审查", cta: "启动 PR 多 Agent 审查" };
    if (activeWorkflow === "onboarding") return { icon: BookOpen, title: "项目入职学习", cta: "生成入职导览与学习手册" };
    return { icon: Network, title: "架构治理", cta: "启动架构与技术债分析" };
  }, [activeWorkflow]);
  const WorkflowIcon = workflowMeta.icon;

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
      setProjects((current) => [...current, project]);
      setProjectId(project.id);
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
      setTask(await api.decideApproval(task.id, { decision, reviewer, comment }));
      setComment("");
      setNotice(decision === "approved" ? "审批通过，任务已恢复执行" : "已拒绝并终止当前任务");
      onRefreshStatus();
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
      setTask(await api.retryTask(task.id, { node_name: task.pending_node || "reporter", actor }));
      onRefreshStatus();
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
  const analysisSummary = asRecord(analysis.summary);
  const onboarding = asRecord(task?.state.onboarding);
  const initialFollowUps = asList(onboarding.follow_up_questions).filter((item): item is string => typeof item === "string");
  const latestCoach = coachTurns[coachTurns.length - 1];

  const kpis = activeWorkflow === "pr_review"
    ? [
        { label: "Verdict", value: displayValue(review.verdict ?? "—") },
        { label: "Risk Score", value: displayValue(review.risk_score ?? "—") },
        { label: "Findings", value: String(asList(review.findings).length) },
        { label: "Test Gaps", value: String(asList(review.test_gaps).length) },
      ]
    : activeWorkflow === "onboarding"
      ? [
          { label: "Module Handbook", value: `${asList(onboarding.module_handbook).length} 个模块` },
          { label: "Learning Plan", value: `${asList(onboarding.learning_plan).length} 个阶段` },
          { label: "Experience", value: displayValue(onboarding.experience_level ?? experienceLevel) },
        ]
      : [
          { label: "Coupling / Risk", value: displayValue(analysisSummary.risk_score ?? "—") },
          { label: "Tech Debt Priorities", value: `${asList(analysis.findings).length} 项` },
          { label: "Files Analyzed", value: displayValue(analysisSummary.total_files ?? "—") },
        ];

  return (
    <div className="space-y-5">
      {error && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</div>}
      {notice && <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{notice}</div>}

      <div className="surface-card p-3">
        <SlidingTabs items={workflowTabs} value={activeWorkflow} onChange={onWorkflowChange} />
      </div>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        <section className="surface-card p-5 xl:col-span-4">
          <div className="mb-5 flex items-center gap-2.5">
            <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-orange-50 text-orange-600"><WorkflowIcon className="h-4 w-4" /></span>
            <div>
              <div className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">Zone 1 · 任务配置</div>
              <h2 className="text-sm font-semibold text-zinc-900">{workflowMeta.title}</h2>
            </div>
          </div>

          <div className="space-y-4">
            <div>
              <div className="mb-1.5 flex items-center justify-between">
                <label className="text-xs font-medium text-zinc-600">目标项目</label>
                <button type="button" className="btn-ghost !px-1.5 !py-0.5 text-xs text-orange-600" onClick={() => setRegisterOpen((open) => !open)}>
                  <Plus className="h-3 w-3" /> 注册本地项目
                </button>
              </div>
              <select className="input-field" value={projectId} onChange={(event) => setProjectId(event.target.value)}>
                <option value="">当前工作目录</option>
                {projects.map((project) => <option key={project.id} value={project.id}>{project.name} · {project.root_path}</option>)}
              </select>
            </div>

            {registerOpen && (
              <form onSubmit={registerProject} className="space-y-2 rounded-xl border border-orange-100 bg-orange-50/50 p-3">
                <input className="input-field" placeholder="项目名称" value={projectName} onChange={(event) => setProjectName(event.target.value)} required />
                <input className="input-field font-mono text-xs" placeholder="/absolute/path/to/project" value={projectPath} onChange={(event) => setProjectPath(event.target.value)} required />
                <input className="input-field" placeholder="项目描述（可选）" value={projectDescription} onChange={(event) => setProjectDescription(event.target.value)} />
                <button className="btn-secondary w-full" disabled={busy} type="submit">保存项目</button>
              </form>
            )}

            {activeWorkflow === "pr_review" && (
              <div>
                <div className="mb-1.5 flex items-center justify-between">
                  <label className="text-xs font-medium text-zinc-600">PR Diff</label>
                  <button type="button" className="text-xs font-medium text-orange-600 hover:text-orange-700" onClick={() => setDiffText(SAMPLE_DIFF)}>填充高风险示例 Diff</button>
                </div>
                <textarea className="input-field min-h-52 font-mono text-xs leading-relaxed" placeholder="粘贴 unified diff，或使用高风险示例..." value={diffText} onChange={(event) => setDiffText(event.target.value)} />
              </div>
            )}

            {activeWorkflow === "onboarding" && (
              <>
                <div>
                  <label className="mb-1.5 block text-xs font-medium text-zinc-600">Learning Goal</label>
                  <textarea className="input-field" rows={3} value={learningGoal} onChange={(event) => setLearningGoal(event.target.value)} />
                </div>
                <div>
                  <label className="mb-1.5 block text-xs font-medium text-zinc-600">Experience Level</label>
                  <select className="input-field" value={experienceLevel} onChange={(event) => setExperienceLevel(event.target.value as typeof experienceLevel)}>
                    <option value="junior">junior · 初级</option><option value="mid">mid · 中级</option><option value="senior">senior · 高级</option>
                  </select>
                </div>
              </>
            )}

            {activeWorkflow === "architecture_governance" && (
              <>
                <div>
                  <label className="mb-1.5 block text-xs font-medium text-zinc-600">Team Standards（逗号或换行分隔）</label>
                  <textarea className="input-field" rows={4} value={teamStandards} onChange={(event) => setTeamStandards(event.target.value)} />
                </div>
                <div>
                  <label className="mb-1.5 block text-xs font-medium text-zinc-600">Focus Areas</label>
                  <textarea className="input-field" rows={3} value={focusAreas} onChange={(event) => setFocusAreas(event.target.value)} />
                </div>
              </>
            )}

            <div className="rounded-xl border border-zinc-200/80">
              <button type="button" className="flex w-full items-center justify-between px-3 py-2.5 text-xs font-medium text-zinc-700" onClick={() => setAdvancedOpen((open) => !open)}>
                高级参数 {advancedOpen ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
              </button>
              {advancedOpen && (
                <div className="space-y-3 border-t border-zinc-100 p-3">
                  <div><label className="mb-1 block text-xs text-zinc-500">Actor</label><input className="input-field" value={actor} onChange={(event) => setActor(event.target.value)} /></div>
                  <div><label className="mb-1 block text-xs text-zinc-500">RAG Collection</label><input className="input-field" value={collection} onChange={(event) => setCollection(event.target.value)} /></div>
                  <div className="grid grid-cols-2 gap-2">
                    <select className="input-field" value={memoryScopeType} onChange={(event) => setMemoryScopeType(event.target.value as typeof memoryScopeType)}><option value="project">project</option><option value="team">team</option><option value="user">user</option></select>
                    <input className="input-field" value={memoryScopeId} onChange={(event) => setMemoryScopeId(event.target.value)} placeholder="scope_id" />
                  </div>
                  <label className="flex cursor-pointer items-start gap-2 rounded-lg bg-amber-50 p-2.5 text-xs text-amber-800">
                    <input type="checkbox" className="mt-0.5 rounded border-zinc-300 text-orange-500 focus:ring-orange-500" checked={requireApproval} onChange={(event) => setRequireApproval(event.target.checked)} />
                    启用节点级人工审批 (require_approval)
                  </label>
                </div>
              )}
            </div>

            <button type="button" className="btn-primary w-full" disabled={busy} onClick={startTask}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}{workflowMeta.cta}
            </button>
          </div>
        </section>

        <section className="surface-card flex min-h-[560px] flex-col p-5 xl:col-span-4">
          <div className="mb-5 flex items-center justify-between">
            <div><div className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">Zone 2 · 执行动态</div><h2 className="text-sm font-semibold text-zinc-900">Harness Event Timeline</h2></div>
            {task && <span className={`rounded-full border px-2 py-1 text-[11px] font-medium ${statusClass(task.status)}`}>{task.status}</span>}
          </div>

          {!task ? (
            <div className="flex flex-1 flex-col items-center justify-center text-center text-sm text-zinc-400"><Play className="mb-3 h-8 w-8 text-zinc-200" />启动任务后，节点事件将实时显示在这里</div>
          ) : (
            <div className="space-y-4">
              <div className="rounded-lg bg-zinc-50 px-3 py-2"><div className="truncate text-xs font-medium text-zinc-800">{task.title}</div><div className="mt-0.5 font-mono text-[10px] text-zinc-400">{task.id}</div></div>
              {task.status === "waiting_approval" && (
                <div className="rounded-xl border border-amber-200 bg-amber-50 p-4">
                  <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-amber-900"><ShieldAlert className="h-4 w-4" />人工审核门禁</div>
                  <p className="mb-3 text-xs leading-relaxed text-amber-700">{task.approvals?.find((approval) => approval.status === "pending")?.reason || "高风险节点等待人工确认后恢复执行。"}</p>
                  <input className="input-field mb-2 !bg-white" value={reviewer} onChange={(event) => setReviewer(event.target.value)} placeholder="Reviewer" />
                  <textarea className="input-field mb-3 !bg-white" rows={2} value={comment} onChange={(event) => setComment(event.target.value)} placeholder="审核意见..." />
                  <div className="flex gap-2"><button type="button" disabled={busy} className="btn-primary flex-1 !bg-emerald-600 hover:!bg-emerald-700" onClick={() => decideApproval("approved")}>审批通过并恢复执行</button><button type="button" disabled={busy} className="btn-secondary !border-rose-200 !text-rose-600" onClick={() => decideApproval("rejected")}>拒绝</button></div>
                </div>
              )}
              {task.error && <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">{task.error}</div>}
              <button type="button" className="btn-secondary w-full" disabled={busy} onClick={retryTask}><RotateCcw className="h-3.5 w-3.5" />重试当前/报告节点</button>
              <div className="max-h-[390px] space-y-0 overflow-y-auto pr-1">
                {(task.events ?? []).map((event) => (
                  <div key={event.id} className="relative border-l border-zinc-200 pb-4 pl-4 last:pb-0">
                    <span className={`absolute -left-[5px] top-1 h-2.5 w-2.5 rounded-full ring-4 ring-white ${event.event_type.includes("approval") ? "bg-amber-500" : event.event_type.includes("failed") ? "bg-rose-500" : "bg-orange-400"}`} />
                    <div className="flex items-center gap-1.5 text-xs"><span className="font-mono text-zinc-400">#{event.seq}</span><span className="font-medium text-zinc-800">{event.node_name}</span><span className="rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] text-zinc-500">{event.event_type}</span></div>
                    <div className="mt-1.5 flex flex-wrap gap-1">
                      {Object.entries(event.payload).slice(0, 4).map(([key, value]) => <span key={key} className="max-w-full truncate rounded-full bg-zinc-50 px-2 py-0.5 font-mono text-[10px] text-zinc-500">{key}={displayValue(value).slice(0, 70)}</span>)}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </section>

        <section className="surface-card min-h-[560px] p-5 xl:col-span-4">
          <div className="mb-5"><div className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">Zone 3 · 结果产物 + 项目陪练</div><h2 className="text-sm font-semibold text-zinc-900">结构化结果与产物</h2></div>
          <div className="mb-4 grid grid-cols-2 gap-2">
            {kpis.map((kpi) => <div key={kpi.label} className="rounded-xl border border-zinc-100 bg-zinc-50/70 p-3"><div className="text-[10px] uppercase tracking-wide text-zinc-400">{kpi.label}</div><div className="mt-1 truncate text-lg font-semibold capitalize text-zinc-900">{kpi.value}</div></div>)}
          </div>
          <div className="space-y-3">
            {(task?.artifacts ?? []).map((artifact) => (
              <div key={artifact.id} className="overflow-hidden rounded-xl border border-zinc-200">
                <div className="flex items-center justify-between border-b border-zinc-100 bg-zinc-50 px-3 py-2"><div className="min-w-0"><div className="truncate text-xs font-medium text-zinc-800">{artifact.title}</div><div className="text-[10px] text-zinc-400">{artifact.artifact_type} · {artifact.content_format}</div></div><button type="button" className="btn-ghost !p-1.5" onClick={() => copyArtifact(artifact)} title="复制产物">{copiedArtifact === artifact.id ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}</button></div>
                <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words bg-white p-3 font-mono text-[11px] leading-relaxed text-zinc-600">{artifact.content}</pre>
              </div>
            ))}
            {!task && <div className="rounded-xl border border-dashed border-zinc-200 py-10 text-center text-sm text-zinc-400">报告、风险发现和学习计划将归档为可复制产物</div>}
          </div>

          {activeWorkflow === "onboarding" && (
            <div className="mt-5 border-t border-zinc-100 pt-4">
              <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-zinc-900"><BookOpen className="h-4 w-4 text-orange-500" />交互式项目陪练</div>
              <div className="max-h-96 space-y-3 overflow-y-auto">
                {coachTurns.map((turn, index) => (
                  <div key={`${turn.question}-${index}`} className="space-y-2">
                    <div className="ml-6 rounded-xl rounded-tr-sm bg-orange-50 px-3 py-2 text-xs text-orange-900">{turn.question}</div>
                    <div className="mr-3 rounded-xl rounded-tl-sm bg-zinc-50 px-3 py-2 text-xs leading-relaxed text-zinc-700"><div className="whitespace-pre-wrap">{turn.answer}</div>
                      {turn.citations.length > 0 && <div className="mt-2 space-y-1 border-t border-zinc-200 pt-2"><div className="font-medium text-zinc-500">RAG Citations</div>{turn.citations.map((citation, citationIndex) => <div key={`${citation.source_path}-${citationIndex}`} className="rounded bg-white p-2"><div className="font-mono text-[10px] text-orange-600">{citation.source_path} · {citation.score.toFixed(3)}</div><div className="mt-0.5 text-[10px] text-zinc-500">{citation.snippet}</div></div>)}</div>}
                      {turn.active_memories_used.length > 0 && <div className="mt-2"><div className="font-medium text-zinc-500">Active Memories</div>{turn.active_memories_used.map((memory, memoryIndex) => <div key={memoryIndex} className="mt-1 text-[10px] text-zinc-500">{memory}</div>)}</div>}
                    </div>
                  </div>
                ))}
              </div>
              <div className="mt-3 flex flex-wrap gap-1.5">{(latestCoach?.follow_up_questions ?? initialFollowUps).map((question) => <button type="button" key={question} className="rounded-full border border-zinc-200 px-2.5 py-1 text-left text-[10px] text-zinc-500 hover:border-orange-200 hover:bg-orange-50 hover:text-orange-700" onClick={() => void askCoach(question)}>{question}</button>)}</div>
              <form className="mt-3 flex gap-2" onSubmit={(event) => { event.preventDefault(); void askCoach(); }}><input className="input-field !py-1.5 text-xs" value={coachQuestion} onChange={(event) => setCoachQuestion(event.target.value)} placeholder="继续追问项目架构..." /><button type="submit" className="btn-primary !px-2.5" disabled={coachBusy}>{coachBusy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}</button></form>
            </div>
          )}
        </section>
      </div>
    </div>
  );
};
