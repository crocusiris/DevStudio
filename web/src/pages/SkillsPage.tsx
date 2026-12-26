import React, { useEffect, useState } from "react";
import {
  Box,
  Check,
  CheckCircle2,
  Container,
  FlaskConical,
  GitCompareArrows,
  History,
  Loader2,
  Play,
  RefreshCw,
  RotateCcw,
  ShieldCheck,
  TerminalSquare,
  WandSparkles,
  X,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import type { SandboxProbeResult, SandboxStatus, SkillApproval, SkillRecord } from "../types/api";

interface SkillsPageProps {
  onRefreshStatus: () => void;
}

type ApiObject = Record<string, any>;
type SandboxOverride = "auto" | "local" | "docker";
type InvokeTab = "output" | "stdio" | "docker";

const riskStyle = (risk: string) => {
  if (["high", "critical"].includes(risk)) return "bg-rose-50 text-rose-700 ring-rose-200";
  if (risk === "medium") return "bg-amber-50 text-amber-700 ring-amber-200";
  return "bg-emerald-50 text-emerald-700 ring-emerald-200";
};

const displayValue = (value: unknown) => {
  if (value === undefined) return "—";
  if (typeof value === "string") return value || '""';
  try {
    return JSON.stringify(value, null, 2) ?? String(value);
  } catch {
    return String(value);
  }
};

const starterValue = (schema: ApiObject): unknown => {
  if (schema.default !== undefined) return schema.default;
  if (schema.example !== undefined) return schema.example;
  if (Array.isArray(schema.enum) && schema.enum.length > 0) return schema.enum[0];
  if (schema.type === "number" || schema.type === "integer") return 0;
  if (schema.type === "boolean") return false;
  if (schema.type === "array") return [];
  if (schema.type === "object") return {};
  return "";
};

export const SkillsPage: React.FC<SkillsPageProps> = ({ onRefreshStatus }) => {
  const [sandbox, setSandbox] = useState<SandboxStatus | null>(null);
  const [probe, setProbe] = useState<SandboxProbeResult | null>(null);
  const [skills, setSkills] = useState<SkillRecord[]>([]);
  const [selectedCode, setSelectedCode] = useState("");
  const [approvals, setApprovals] = useState<SkillApproval[]>([]);
  const [versions, setVersions] = useState<ApiObject[]>([]);
  const [executions, setExecutions] = useState<ApiObject[]>([]);
  const [inputJson, setInputJson] = useState("{}");
  const [sandboxOverride, setSandboxOverride] = useState<SandboxOverride>("auto");
  const [invokeResult, setInvokeResult] = useState<ApiObject | null>(null);
  const [invokeTab, setInvokeTab] = useState<InvokeTab>("output");
  const [testRun, setTestRun] = useState<ApiObject | null>(null);
  const [dependencies, setDependencies] = useState<ApiObject | null>(null);
  const [diffFrom, setDiffFrom] = useState("");
  const [diffTo, setDiffTo] = useState("");
  const [diffResult, setDiffResult] = useState<ApiObject | null>(null);
  const [busy, setBusy] = useState(false);
  const [probeBusy, setProbeBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const selected = skills.find((skill) => skill.skill_code === selectedCode) ?? null;

  const loadWorkbench = async (code: string) => {
    if (!code) return;
    try {
      const [approvalList, versionList, executionList] = await Promise.all([
        api.listSkillApprovals(code),
        api.getSkillVersions(code),
        api.listSkillExecutions(code),
      ]);
      setApprovals(approvalList);
      setVersions(versionList);
      setExecutions(executionList);
      setInvokeResult(null);
      setTestRun(null);
      setDependencies(null);
      setDiffResult(null);
      setDiffFrom(String(versionList[1]?.version ?? versionList[0]?.version ?? ""));
      setDiffTo(String(versionList[0]?.version ?? ""));
      setError(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Skill 工作台加载失败");
    }
  };

  useEffect(() => {
    Promise.all([api.getSandboxStatus(), api.listSkills()])
      .then(([sandboxStatus, skillList]) => {
        setSandbox(sandboxStatus);
        setSkills(skillList);
        const first = skillList[0]?.skill_code ?? "";
        setSelectedCode(first);
      })
      .catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "Skill 列表加载失败"));
  }, []);

  useEffect(() => {
    void loadWorkbench(selectedCode);
  }, [selectedCode]);

  const refreshSkills = async () => {
    const skillList = await api.listSkills();
    setSkills(skillList);
  };

  const probeSandbox = async (runSelfTest: boolean) => {
    setProbeBusy(true);
    setError(null);
    try {
      const result = await api.probeSandbox(runSelfTest);
      setProbe(result);
      setSandbox(result.status);
      setNotice(runSelfTest ? (result.self_test_passed ? "容器隔离自检通过" : "容器隔离自检未通过") : "Docker 沙箱状态已刷新");
      onRefreshStatus();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Docker 沙箱探测失败");
    } finally {
      setProbeBusy(false);
    }
  };

  const changeApproval = async (agentCode: "skill_console" | "workflow_runner") => {
    if (!selected) return;
    const currentStatus = approvals.find((approval) => approval.agent_code === agentCode)?.status;
    setBusy(true);
    setError(null);
    try {
      await api.setSkillApproval(selected.skill_code, {
        agent_code: agentCode,
        status: currentStatus === "approved" ? "revoked" : "approved",
        approved_by: "admin",
        reason: `${agentCode} identity managed independently in Skills console`,
      });
      setApprovals(await api.listSkillApprovals(selected.skill_code));
      await refreshSkills();
      setNotice(`${selected.skill_code} · ${agentCode} 审批状态已更新`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "审批状态更新失败");
    } finally {
      setBusy(false);
    }
  };

  const fillExampleInput = () => {
    if (!selected) return;
    const testInputs = selected.test_cases[0]?.inputs;
    if (testInputs && typeof testInputs === "object" && !Array.isArray(testInputs)) {
      setInputJson(JSON.stringify(testInputs, null, 2));
      setNotice("已填充首个测试用例输入");
      return;
    }
    const properties = selected.input_schema.properties;
    const starter = properties && typeof properties === "object" && !Array.isArray(properties)
      ? Object.fromEntries(Object.entries(properties as Record<string, unknown>).map(([key, value]) => [
          key,
          starterValue(value && typeof value === "object" && !Array.isArray(value) ? value as ApiObject : {}),
        ]))
      : {};
    setInputJson(JSON.stringify(starter, null, 2));
    setNotice(Object.keys(starter).length > 0 ? "已根据 input_schema 生成示例输入" : "当前 Skill 未声明输入字段");
  };

  const invoke = async (agentCode: "skill_console" | "workflow_runner") => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const inputs = JSON.parse(inputJson) as Record<string, unknown>;
      if (!inputs || Array.isArray(inputs) || typeof inputs !== "object") throw new Error("Skill 输入必须是 JSON 对象");
      const result = await api.invokeSkill(selected.skill_code, {
        agent_code: agentCode,
        inputs,
        ...(selected.execution_type === "code" && sandboxOverride !== "auto" ? { sandbox_override: sandboxOverride } : {}),
      });
      setInvokeResult(result);
      setInvokeTab("output");
      setNotice(`已作为 ${agentCode} 调用 · ${result.status}`);
      setExecutions(await api.listSkillExecutions(selected.skill_code));
      onRefreshStatus();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Skill 调用失败");
      setExecutions(await api.listSkillExecutions(selected.skill_code).catch(() => []));
    } finally {
      setBusy(false);
    }
  };

  const runTests = async () => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    try {
      setTestRun(await api.runSkillTests(selected.skill_code));
      setExecutions(await api.listSkillExecutions(selected.skill_code));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "测试用例运行失败");
    } finally {
      setBusy(false);
    }
  };

  const checkDependencies = async () => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    try {
      setDependencies(await api.checkSkillDependencies(selected.skill_code));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "依赖检查失败");
    } finally {
      setBusy(false);
    }
  };

  const compareVersions = async () => {
    if (!selected || !diffFrom || !diffTo) return;
    setBusy(true);
    setError(null);
    try {
      setDiffResult(await api.diffSkillVersions(selected.skill_code, diffFrom, diffTo));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "版本 Diff 加载失败");
    } finally {
      setBusy(false);
    }
  };

  const rollback = async (version: string) => {
    if (!selected) return;
    setBusy(true);
    setError(null);
    try {
      await api.rollbackSkill(selected.skill_code, version, "Rollback from Skills workbench");
      await refreshSkills();
      await loadWorkbench(selected.skill_code);
      setNotice(`已回滚到 ${version}，并生成新的版本快照`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "版本回滚失败");
    } finally {
      setBusy(false);
    }
  };

  const approvalStatus = (agentCode: string) => approvals.find((approval) => approval.agent_code === agentCode)?.status ?? "pending";
  const testResults = Array.isArray(testRun?.results) ? (testRun.results as ApiObject[]) : [];
  const diffChanges = Array.isArray(diffResult?.changes) ? (diffResult.changes as ApiObject[]) : [];
  const dockerPreview = Array.isArray(invokeResult?.docker_command_preview) ? (invokeResult.docker_command_preview as unknown[]).map(String) : [];
  const durationMs = Number(invokeResult?.duration_ms ?? 0);

  return (
    <div className="space-y-5">
      {error && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</div>}
      {notice && <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{notice}</div>}

      <section className="surface-card p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="flex items-center gap-3"><span className="flex h-10 w-10 items-center justify-center rounded-xl bg-zinc-900 text-brand-400"><Container className="h-5 w-5" /></span><div><h2 className="text-sm font-semibold text-zinc-950">Docker 沙箱实时监控与容器自检</h2><p className="mt-0.5 text-xs text-zinc-500">Code Skill 隔离执行环境、运行时探测与安全约束</p></div></div>
          <div className="flex flex-wrap gap-2">
            <button type="button" className="btn-secondary" disabled={probeBusy} onClick={() => void probeSandbox(false)}><RefreshCw className={`h-3.5 w-3.5 ${probeBusy ? "animate-spin" : ""}`} />刷新状态</button>
            <button type="button" className="btn-primary" disabled={probeBusy} onClick={() => void probeSandbox(true)}>{probeBusy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <ShieldCheck className="h-3.5 w-3.5" />}容器隔离自检 (Dry-Run Probe)</button>
          </div>
        </div>
        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <div className="rounded-xl border border-zinc-100 bg-zinc-50 p-3"><div className="text-[11px] text-zinc-400">Docker Binary</div><div className={`mt-1 flex items-center gap-1.5 text-sm font-medium ${sandbox?.docker_binary_available ? "text-emerald-700" : "text-rose-700"}`}>{sandbox?.docker_binary_available ? <CheckCircle2 className="h-4 w-4" /> : <XCircle className="h-4 w-4" />}{sandbox ? (sandbox.docker_binary_available ? "Available" : "Unavailable") : "Loading"}</div></div>
          <div className="rounded-xl border border-zinc-100 bg-zinc-50 p-3"><div className="flex items-center justify-between gap-2 text-[11px] text-zinc-400"><span>Docker Daemon</span>{sandbox?.docker_version && <span className="rounded bg-white px-1.5 py-0.5 font-mono text-[9px] text-zinc-500 ring-1 ring-zinc-200">{sandbox.docker_version}</span>}</div><div className={`mt-1 flex items-center gap-1.5 text-sm font-medium ${sandbox?.docker_daemon_reachable ? "text-emerald-700" : "text-rose-700"}`}>{sandbox?.docker_daemon_reachable ? <CheckCircle2 className="h-4 w-4" /> : <XCircle className="h-4 w-4" />}{sandbox ? (sandbox.docker_daemon_reachable ? "Reachable" : "Unreachable") : "Loading"}</div></div>
          <div className="rounded-xl border border-zinc-100 bg-zinc-50 p-3"><div className="flex items-center justify-between gap-2 text-[11px] text-zinc-400"><span>Image Cached</span><span className={`rounded px-1.5 py-0.5 text-[9px] font-medium ${sandbox?.docker_image_cached ? "bg-emerald-50 text-emerald-700" : "bg-zinc-100 text-zinc-500"}`}>{sandbox?.docker_image_cached ? "cached" : "not cached"}</span></div><div className="mt-1 truncate font-mono text-xs font-medium text-zinc-700" title={sandbox?.docker_image}>{sandbox?.docker_image ?? "—"}</div></div>
          <div className="rounded-xl border border-zinc-100 bg-zinc-50 p-3"><div className="text-[11px] text-zinc-400">Configured Mode</div><div className="mt-1"><span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold ring-1 ring-inset ${sandbox?.configured_mode === "docker" ? "bg-brand-50 text-brand-700 ring-brand-200" : "bg-white text-zinc-600 ring-zinc-200"}`}>{sandbox?.configured_mode ?? "loading"}</span></div></div>
        </div>
        {sandbox && <div className="mt-4 flex flex-wrap gap-1.5">
          <span className="rounded-md bg-zinc-100 px-2 py-1 font-mono text-[10px] text-zinc-600">--network {sandbox.security_constraints.network}</span>
          <span className={`rounded-md px-2 py-1 font-mono text-[10px] ${sandbox.security_constraints.read_only_root ? "bg-emerald-50 text-emerald-700" : "bg-zinc-100 text-zinc-500"}`}>--read-only {String(sandbox.security_constraints.read_only_root)}</span>
          <span className={`rounded-md px-2 py-1 font-mono text-[10px] ${sandbox.security_constraints.read_only_package_mount ? "bg-emerald-50 text-emerald-700" : "bg-zinc-100 text-zinc-500"}`}>package mount :ro {String(sandbox.security_constraints.read_only_package_mount)}</span>
          <span className="rounded-md bg-zinc-100 px-2 py-1 font-mono text-[10px] text-zinc-600">--cap-drop {sandbox.security_constraints.cap_drop.join(",")}</span>
          <span className="rounded-md bg-zinc-100 px-2 py-1 font-mono text-[10px] text-zinc-600">no-new-privileges {String(sandbox.security_constraints.no_new_privileges)}</span>
          <span className="rounded-md bg-brand-50 px-2 py-1 font-mono text-[10px] text-brand-700">memory {sandbox.security_constraints.memory_limit}</span>
          <span className="rounded-md bg-brand-50 px-2 py-1 font-mono text-[10px] text-brand-700">cpu {sandbox.security_constraints.cpu_limit}</span>
          <span className="rounded-md bg-brand-50 px-2 py-1 font-mono text-[10px] text-brand-700">pids {sandbox.security_constraints.pids_limit}</span>
          <span className="rounded-md bg-brand-50 px-2 py-1 font-mono text-[10px] text-brand-700">timeout {sandbox.security_constraints.timeout_seconds}s</span>
        </div>}
        {probe && <div className="mt-4 rounded-xl border border-zinc-200 bg-white p-4">
          <div className="flex flex-wrap items-center gap-2">
            <span className={`rounded-full px-2.5 py-1 text-[10px] font-semibold ring-1 ring-inset ${probe.self_test_ran ? (probe.self_test_passed ? "bg-emerald-50 text-emerald-700 ring-emerald-200" : "bg-rose-50 text-rose-700 ring-rose-200") : "bg-zinc-50 text-zinc-600 ring-zinc-200"}`}>{probe.self_test_ran ? (probe.self_test_passed ? "SELF-TEST PASS" : "SELF-TEST FAIL") : "STATUS REFRESHED"}</span>
            <span className="text-xs text-zinc-600">{probe.message || (probe.self_test_ran ? "容器探测已完成" : "沙箱状态探测已完成")}</span>
            <span className="ml-auto font-mono text-[10px] text-zinc-400">{probe.duration_ms.toFixed(1)} ms</span>
          </div>
          <div className="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-2">
            <div><div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-400">stdout</div><pre className="max-h-32 min-h-16 overflow-auto whitespace-pre-wrap rounded-lg bg-zinc-50 p-2.5 font-mono text-[10px] text-zinc-600">{probe.stdout || "(empty)"}</pre></div>
            <div><div className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-400">stderr</div><pre className="max-h-32 min-h-16 overflow-auto whitespace-pre-wrap rounded-lg bg-zinc-50 p-2.5 font-mono text-[10px] text-zinc-600">{probe.stderr || "(empty)"}</pre></div>
          </div>
          <div className="mt-3"><div className="mb-1 flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-zinc-400"><TerminalSquare className="h-3 w-3" />Hardened docker run preview</div><pre className="overflow-x-auto whitespace-pre-wrap break-all rounded-lg bg-zinc-950 p-3 font-mono text-[10px] leading-relaxed text-brand-200">{probe.command_preview.join(" ") || "No Docker command preview available"}</pre></div>
        </div>}
      </section>

      <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
        <aside className="surface-card overflow-hidden xl:col-span-3">
          <div className="flex items-center justify-between border-b border-zinc-100 px-4 py-3"><h2 className="text-sm font-semibold text-zinc-900">Registered Skills</h2><span className="text-xs text-zinc-400">{skills.length}</span></div>
          <div className="max-h-[850px] overflow-y-auto">
            {skills.map((skill) => (
              <button type="button" key={skill.skill_code} className={`w-full border-b border-zinc-100 p-4 text-left last:border-0 pressable ${selectedCode === skill.skill_code ? "bg-brand-50/70" : "hover:bg-zinc-50"}`} onClick={() => setSelectedCode(skill.skill_code)}>
                <div className="flex items-start justify-between gap-2"><span className="text-sm font-semibold text-zinc-900">{skill.name}</span><span className="font-mono text-[10px] text-zinc-400">v{skill.version}</span></div>
                <p className="mt-1 line-clamp-2 text-xs leading-relaxed text-zinc-500">{skill.description}</p>
                <div className="mt-2 flex flex-wrap gap-1.5"><span className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[10px] text-zinc-600">{skill.execution_type}</span><span className={`rounded px-1.5 py-0.5 text-[10px] font-medium ring-1 ring-inset ${riskStyle(skill.risk_level)}`}>{skill.risk_level}</span></div>
                <div className="mt-2 truncate font-mono text-[10px] text-zinc-400">{skill.skill_code}</div>
              </button>
            ))}
            {skills.length === 0 && <div className="py-12 text-center text-xs text-zinc-400">暂无注册 Skill</div>}
          </div>
        </aside>

        <section className="min-w-0 space-y-5 xl:col-span-9">
          {!selected ? <div className="surface-card flex min-h-96 items-center justify-center text-sm text-zinc-400">选择 Skill 查看契约与测试工作台</div> : (
            <>
              <div className="surface-card p-5">
                <div className="flex flex-wrap items-start justify-between gap-3"><div><div className="flex items-center gap-2"><h2 className="text-base font-semibold text-zinc-950">{selected.name}</h2><span className="rounded bg-zinc-100 px-2 py-0.5 font-mono text-[10px] text-zinc-500">{selected.execution_type}</span></div><p className="mt-1 text-sm text-zinc-500">{selected.description}</p><div className="mt-1 font-mono text-xs text-zinc-400">{selected.skill_code} · v{selected.version}</div></div><button type="button" className="btn-secondary" onClick={() => void loadWorkbench(selected.skill_code)}><RefreshCw className="h-3.5 w-3.5" />刷新</button></div>
                <div className="mt-4 grid grid-cols-1 gap-3 lg:grid-cols-3">
                  <div className="rounded-xl border border-zinc-100 p-3"><div className="mb-2 text-xs font-semibold text-zinc-700">Permissions</div><div className="flex flex-wrap gap-1">{selected.permissions.map((permission) => <span key={permission} className="rounded bg-brand-50 px-1.5 py-0.5 font-mono text-[10px] text-brand-700">{permission}</span>)}</div></div>
                  <div className="rounded-xl border border-zinc-100 p-3"><div className="mb-2 text-xs font-semibold text-zinc-700">input_schema</div><pre tabIndex={0} aria-label="input_schema" className="max-h-32 overflow-auto whitespace-pre-wrap font-mono text-[10px] text-zinc-500">{JSON.stringify(selected.input_schema, null, 2)}</pre></div>
                  <div className="rounded-xl border border-zinc-100 p-3"><div className="mb-2 text-xs font-semibold text-zinc-700">output_schema</div><pre tabIndex={0} aria-label="output_schema" className="max-h-32 overflow-auto whitespace-pre-wrap font-mono text-[10px] text-zinc-500">{JSON.stringify(selected.output_schema, null, 2)}</pre></div>
                </div>
              </div>

              <div className="surface-card p-5">
                <div className="mb-2 flex items-center gap-2 text-sm font-semibold text-zinc-900"><ShieldCheck className="h-4 w-4 text-brand-500" />严格身份审批隔离</div>
                <div className="mb-4 rounded-lg border border-brand-100 bg-brand-50 px-3 py-2 text-xs text-brand-800">审批键为 <code>skill_code + agent_code</code>。批准 <code>skill_console</code> 不会放行 <code>workflow_runner</code>，两种身份必须独立授权。</div>
                <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                  {(["skill_console", "workflow_runner"] as const).map((agentCode) => {
                    const status = approvalStatus(agentCode);
                    return <div key={agentCode} className="rounded-xl border border-zinc-200 p-4"><div className="flex items-center justify-between gap-2"><div><div className="font-mono text-sm font-semibold text-zinc-800">{agentCode}</div><div className="mt-1 text-xs text-zinc-500">{agentCode === "skill_console" ? "Skills 页面手动测试" : "可视化 Workflow 自动执行"}</div></div><span className={`rounded-full px-2 py-1 text-[10px] font-medium ring-1 ring-inset ${status === "approved" ? "bg-emerald-50 text-emerald-700 ring-emerald-200" : "bg-zinc-50 text-zinc-500 ring-zinc-200"}`}>{status}</span></div><button type="button" className={`mt-3 w-full ${status === "approved" ? "btn-secondary !border-rose-200 !text-rose-700" : "btn-primary"}`} disabled={busy} onClick={() => void changeApproval(agentCode)}>{status === "approved" ? <><X className="h-3.5 w-3.5" />Revoke</> : <><Check className="h-3.5 w-3.5" />Approve</>}</button></div>;
                  })}
                </div>
              </div>

              <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-2">
                <div className="surface-card p-5">
                  <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-zinc-900"><Play className="h-4 w-4 text-brand-500" />手动测试调用</div>
                  <div className="mb-2 flex items-end justify-between gap-2"><label htmlFor="skill-input" className="block text-xs text-zinc-500">Input JSON · agent_code 独立传递</label><button type="button" className="btn-secondary !px-2 !py-1 text-[11px]" onClick={fillExampleInput}><WandSparkles className="h-3 w-3" />填充示例输入</button></div>
                  <textarea id="skill-input" className="input-field h-36 font-mono text-xs" value={inputJson} onChange={(event) => setInputJson(event.target.value)} spellCheck={false} />
                  {selected.execution_type === "code" && <div className="mt-3"><label htmlFor="skill-sandbox" className="mb-1 block text-xs text-zinc-500">Sandbox Mode override</label><select id="skill-sandbox" className="input-field" value={sandboxOverride} onChange={(event) => setSandboxOverride(event.target.value as SandboxOverride)}><option value="auto">auto · 使用全局配置 ({sandbox?.configured_mode ?? "loading"})</option><option value="local">local · 当前进程执行</option><option value="docker">docker · 容器隔离执行</option></select></div>}
                  <div className="mt-3 space-y-2"><button type="button" className="btn-primary w-full" disabled={busy} onClick={() => void invoke("skill_console")}>{busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}作为 skill_console 调用</button><button type="button" className="btn-secondary w-full" disabled={busy} onClick={() => void invoke("workflow_runner")}><ShieldCheck className="h-3.5 w-3.5" />测试 workflow_runner 身份调用</button></div>
                  {invokeResult && <div className="mt-4 overflow-hidden rounded-xl border border-zinc-200">
                    <div className="flex flex-wrap items-center gap-1.5 border-b border-zinc-100 bg-zinc-50 px-3 py-2.5">
                      <span className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${invokeResult.status === "success" ? "bg-emerald-100 text-emerald-700" : "bg-rose-100 text-rose-700"}`}>{String(invokeResult.status ?? "unknown")}</span>
                      <span className="rounded-full bg-zinc-900 px-2 py-0.5 font-mono text-[9px] text-white">{String(invokeResult.sandbox_mode ?? "unknown")}</span>
                      <span className="rounded-full bg-white px-2 py-0.5 font-mono text-[9px] text-zinc-500 ring-1 ring-zinc-200">{String(invokeResult.agent_code ?? "—")}</span>
                      <span className="ml-auto flex items-center gap-1.5 font-mono text-[10px] text-zinc-500"><span className={`h-1.5 w-1.5 rounded-full ${durationMs < 500 ? "bg-emerald-400" : durationMs < 2000 ? "bg-amber-400" : "bg-rose-400"}`} />{durationMs.toFixed(1)} ms</span>
                    </div>
                    <div className="flex border-b border-zinc-100 px-2 pt-2">
                      {([["output", "Output JSON"], ["stdio", "stdout / stderr"], ["docker", "Docker 加固命令预览"]] as Array<[InvokeTab, string]>).map(([tab, label]) => <button type="button" key={tab} className={`px-2.5 py-2 text-[10px] font-medium ${invokeTab === tab ? "border-b-2 border-brand-500 text-brand-700" : "text-zinc-400 hover:text-zinc-700"}`} onClick={() => setInvokeTab(tab)}>{label}</button>)}
                    </div>
                    <div className="p-3">
                      {invokeTab === "output" && <pre className="max-h-64 overflow-auto whitespace-pre-wrap rounded-lg bg-zinc-50 p-3 font-mono text-[10px] text-zinc-600">{displayValue(invokeResult.output)}</pre>}
                      {invokeTab === "stdio" && <div className="grid grid-cols-1 gap-2"><div><div className="mb-1 text-[10px] font-medium text-zinc-400">stdout</div><pre className="max-h-32 overflow-auto whitespace-pre-wrap rounded-lg bg-zinc-50 p-2.5 font-mono text-[10px] text-zinc-600">{String(invokeResult.stdout || "(empty)")}</pre></div><div><div className="mb-1 text-[10px] font-medium text-zinc-400">stderr</div><pre className="max-h-32 overflow-auto whitespace-pre-wrap rounded-lg bg-zinc-50 p-2.5 font-mono text-[10px] text-zinc-600">{String(invokeResult.stderr || "(empty)")}</pre></div></div>}
                      {invokeTab === "docker" && <pre className="max-h-64 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-zinc-950 p-3 font-mono text-[10px] leading-relaxed text-brand-200">{dockerPreview.length > 0 ? dockerPreview.join(" ") : "当前调用无 Docker 命令预览"}</pre>}
                    </div>
                  </div>}
                </div>

                <div className="space-y-5">
                  <div className="surface-card p-5">
                    <div className="flex items-center justify-between"><div className="flex items-center gap-2 text-sm font-semibold text-zinc-900"><FlaskConical className="h-4 w-4 text-brand-500" />契约测试用例</div><button type="button" className="btn-secondary !py-1.5" disabled={busy} onClick={() => void runTests()}>一键运行测试用例</button></div>
                    {testRun && <div className="mt-3"><div className={`rounded-lg px-3 py-2 text-xs font-medium ${testRun.passed ? "bg-emerald-50 text-emerald-700" : "bg-rose-50 text-rose-700"}`}>{testRun.passed_cases} / {testRun.total_cases} passed · {testRun.failed_cases} failed</div><div className="mt-2 space-y-1.5">{testResults.map((result, index) => <div key={`${String(result.name)}-${index}`} className="rounded-lg border border-zinc-100 p-2"><div className="flex items-center gap-2 text-xs">{result.passed ? <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" /> : <XCircle className="h-3.5 w-3.5 text-rose-700" />}<span className="font-medium text-zinc-700">{String(result.name)}</span></div>{result.error && <div className="mt-1 text-[10px] text-rose-700">{String(result.error)}</div>}</div>)}</div></div>}
                  </div>
                  <div className="surface-card p-5">
                    <div className="flex items-center justify-between"><div className="text-sm font-semibold text-zinc-900">依赖健康检查</div><button type="button" className="btn-secondary !py-1.5" disabled={busy} onClick={() => void checkDependencies()}>检查依赖</button></div>
                    {dependencies && <div className="mt-3"><div className={`flex items-center gap-2 text-xs font-medium ${dependencies.satisfied ? "text-emerald-700" : "text-rose-700"}`}>{dependencies.satisfied ? <CheckCircle2 className="h-4 w-4" /> : <XCircle className="h-4 w-4" />}{dependencies.satisfied ? "全部依赖满足" : `缺失 ${(dependencies.missing as string[]).join(", ")}`}</div><pre className="mt-2 max-h-32 overflow-auto rounded bg-zinc-50 p-2 font-mono text-[10px] text-zinc-500">{JSON.stringify(dependencies.checks, null, 2)}</pre></div>}
                  </div>
                </div>
              </div>

              <div className="surface-card p-5">
                <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-zinc-900"><History className="h-4 w-4 text-brand-500" />版本快照历史与一键回滚</div>
                {versions.length >= 2 && <div className="mb-4 rounded-xl border border-zinc-200 bg-zinc-50/70 p-3">
                  <div className="flex flex-wrap items-end gap-2"><div className="flex items-center gap-1.5 pb-2 text-xs font-semibold text-zinc-700"><GitCompareArrows className="h-3.5 w-3.5 text-brand-500" />对比版本</div><div className="min-w-28 flex-1"><label className="mb-1 block text-[10px] text-zinc-400">from_version</label><select aria-label="起始版本" className="input-field !py-1.5 font-mono text-xs" value={diffFrom} onChange={(event) => { setDiffFrom(event.target.value); setDiffResult(null); }}>{versions.map((version, index) => <option key={`from-${String(version.version)}-${index}`} value={String(version.version)}>v{String(version.version)}</option>)}</select></div><div className="min-w-28 flex-1"><label className="mb-1 block text-[10px] text-zinc-400">to_version</label><select aria-label="目标版本" className="input-field !py-1.5 font-mono text-xs" value={diffTo} onChange={(event) => { setDiffTo(event.target.value); setDiffResult(null); }}>{versions.map((version, index) => <option key={`to-${String(version.version)}-${index}`} value={String(version.version)}>v{String(version.version)}</option>)}</select></div><button type="button" className="btn-secondary" disabled={busy || !diffFrom || !diffTo} onClick={() => void compareVersions()}><GitCompareArrows className="h-3.5 w-3.5" />对比 Diff</button></div>
                  {diffResult && <div className="mt-3 space-y-2"><div className="text-[10px] text-zinc-400">v{String(diffResult.from_version)} → v{String(diffResult.to_version)} · {diffChanges.length} field changes</div>{diffChanges.map((change) => <div key={String(change.field)} className="overflow-hidden rounded-lg border border-zinc-200 bg-white"><div className="border-b border-zinc-100 px-3 py-1.5 font-mono text-[10px] font-semibold text-brand-700">{String(change.field)}</div><div className="grid grid-cols-1 md:grid-cols-2"><div className="border-b border-rose-100 bg-rose-50/50 p-2.5 md:border-b-0 md:border-r"><div className="mb-1 text-[9px] font-semibold uppercase text-rose-400">before</div><pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words font-mono text-[10px] text-rose-800">{displayValue(change.before)}</pre></div><div className="bg-emerald-50/50 p-2.5"><div className="mb-1 text-[9px] font-semibold uppercase text-emerald-500">after</div><pre className="max-h-48 overflow-auto whitespace-pre-wrap break-words font-mono text-[10px] text-emerald-800">{displayValue(change.after)}</pre></div></div></div>)}{diffChanges.length === 0 && <div className="rounded-lg border border-dashed border-zinc-200 bg-white py-5 text-center text-xs text-zinc-400">两个版本之间没有字段差异</div>}</div>}
                </div>}
                <div className="space-y-2">{versions.map((version, index) => <div key={`${String(version.version)}-${index}`} className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-zinc-100 px-3 py-2"><div><span className="font-mono text-xs font-semibold text-zinc-800">v{String(version.version)}</span><span className="ml-3 text-xs text-zinc-500">{String(version.changelog || "无变更说明")}</span><div className="mt-0.5 text-[10px] text-zinc-400">{version.created_at ? new Date(String(version.created_at)).toLocaleString("zh-CN") : ""}</div></div><button type="button" className="btn-secondary !py-1 text-xs" disabled={busy || version.version === selected.version} onClick={() => void rollback(String(version.version))}><RotateCcw className="h-3 w-3" />回滚到此版本</button></div>)}</div>
              </div>

              <div className="surface-card overflow-hidden">
                <div className="border-b border-zinc-100 px-5 py-3 text-sm font-semibold text-zinc-900">Recent Execution Logs</div>
                <div className="overflow-x-auto"><table className="w-full text-left text-xs"><thead className="bg-zinc-50 text-[10px] uppercase tracking-wider text-zinc-400"><tr><th className="px-4 py-2">Execution</th><th className="px-4 py-2">Agent</th><th className="px-4 py-2">Status</th><th className="px-4 py-2">Sandbox</th><th className="px-4 py-2">Duration</th><th className="px-4 py-2">Time</th></tr></thead><tbody className="divide-y divide-zinc-100">{executions.map((execution) => <tr key={String(execution.id)}><td className="max-w-36 truncate px-4 py-2 font-mono text-[10px] text-zinc-500">{String(execution.id)}</td><td className="px-4 py-2 font-mono text-[10px] text-zinc-600">{String(execution.agent_code)}</td><td className="px-4 py-2"><span className={execution.status === "success" ? "text-emerald-600" : "text-rose-700"}>{String(execution.status)}</span>{execution.error && <div className="max-w-52 truncate text-[10px] text-rose-400" title={String(execution.error)}>{String(execution.error)}</div>}</td><td className="px-4 py-2 text-zinc-500">{String(execution.sandbox_mode)}</td><td className="px-4 py-2 text-zinc-500">{Number(execution.duration_ms ?? 0).toFixed(1)} ms</td><td className="px-4 py-2 text-[10px] text-zinc-400">{execution.created_at ? new Date(String(execution.created_at)).toLocaleString("zh-CN") : "—"}</td></tr>)}</tbody></table>{executions.length === 0 && <div className="py-8 text-center text-xs text-zinc-400">暂无执行日志</div>}</div>
              </div>
            </>
          )}
        </section>
      </div>
    </div>
  );
};
