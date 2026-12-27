import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowRight,
  Bot,
  Boxes,
  Braces,
  CheckCircle2,
  Circle,
  Database,
  GitBranch,
  GitFork,
  LayoutGrid,
  Link2,
  Loader2,
  Play,
  Plus,
  Save,
  ShieldCheck,
  Split,
  Trash2,
  Wrench,
} from "lucide-react";
import { api } from "../api/client";
import type {
  McpServer,
  SkillRecord,
  WorkflowDefinition,
  WorkflowEdge,
  WorkflowNode,
  WorkflowRecord,
  WorkflowRunRecord,
} from "../types/api";

interface WorkflowCanvasPageProps {
  onRefreshStatus: () => void;
}

type CanvasSelection = { kind: "node" | "edge"; id: string } | null;
type DragState = { id: string; startX: number; startY: number; originX: number; originY: number };
type RunPanelTab = "outputs" | "traces";
type ConditionOperator = ">=" | ">" | "==" | "!=" | "<" | "<=" | "contains" | "default/else";

const paletteTypes: Array<Exclude<WorkflowNode["type"], "start">> = [
  "agent",
  "skill",
  "rag_query",
  "mcp_tool",
  "condition",
  "human_approval",
  "parallel",
  "end",
];

const nodeLabels: Record<WorkflowNode["type"], string> = {
  start: "开始",
  agent: "Agent",
  skill: "Skill",
  rag_query: "RAG Query",
  mcp_tool: "MCP Tool",
  condition: "Condition",
  human_approval: "Human Approval",
  parallel: "Parallel",
  end: "End",
};

const nodeSemantics: Record<WorkflowNode["type"], { accent: string; badge: string; icon: string }> = {
  start: { accent: "bg-emerald-400", badge: "bg-emerald-50 text-emerald-700", icon: "text-emerald-500" },
  agent: { accent: "bg-zinc-400", badge: "bg-zinc-100 text-zinc-600", icon: "text-zinc-500" },
  skill: { accent: "bg-brand-500", badge: "bg-brand-50 text-brand-700", icon: "text-brand-500" },
  rag_query: { accent: "bg-sky-400", badge: "bg-sky-50 text-sky-700", icon: "text-sky-500" },
  mcp_tool: { accent: "bg-gradient-to-r from-slate-500 to-emerald-500", badge: "bg-emerald-50 text-emerald-700", icon: "text-emerald-600" },
  condition: { accent: "bg-amber-400", badge: "bg-amber-50 text-amber-700", icon: "text-amber-500" },
  human_approval: { accent: "bg-amber-500", badge: "bg-amber-50 text-amber-700", icon: "text-amber-600" },
  parallel: { accent: "bg-gradient-to-r from-indigo-500 to-sky-400", badge: "bg-indigo-50 text-indigo-700", icon: "text-indigo-500" },
  end: { accent: "bg-zinc-300", badge: "bg-zinc-100 text-zinc-500", icon: "text-zinc-400" },
};

const NodeTypeIcon: React.FC<{ type: WorkflowNode["type"]; className?: string }> = ({ type, className }) => {
  if (type === "agent") return <Bot className={className} />;
  if (type === "skill") return <Boxes className={className} />;
  if (type === "rag_query") return <Database className={className} />;
  if (type === "mcp_tool") return <Wrench className={className} />;
  if (type === "condition") return <Split className={className} />;
  if (type === "human_approval") return <ShieldCheck className={className} />;
  if (type === "parallel") return <GitFork className={className} />;
  if (type === "end") return <CheckCircle2 className={className} />;
  return <Circle className={className} />;
};

const createDefaultDefinition = (): WorkflowDefinition => ({
  nodes: [
    { id: "start", type: "start", label: "开始", position: { x: 40, y: 190 }, config: {}, input_mapping: {} },
    {
      id: "review_agent",
      type: "agent",
      label: "PR Review Agent",
      position: { x: 270, y: 175 },
      config: { agent_type: "reviewer" },
      input_mapping: { diff_text: "{{inputs.diff_text}}" },
    },
    { id: "end", type: "end", label: "完成", position: { x: 540, y: 190 }, config: {}, input_mapping: {} },
  ],
  edges: [
    { id: "edge_start", source: "start", target: "review_agent", label: "开始" },
    { id: "edge_end", source: "review_agent", target: "end", label: "输出" },
  ],
  metadata: {},
});

const cloneDefinition = (definition: WorkflowDefinition): WorkflowDefinition => JSON.parse(JSON.stringify(definition)) as WorkflowDefinition;

const nodeStatusStyle = (status?: string) => {
  if (status === "completed") return "bg-emerald-50 text-emerald-700 ring-emerald-200";
  if (status === "waiting_approval") return "bg-amber-50 text-amber-700 ring-amber-200";
  if (status === "failed") return "bg-rose-50 text-rose-700 ring-rose-200";
  return "bg-zinc-50 text-zinc-500 ring-zinc-200";
};

const configText = (node: WorkflowNode, key: string) => String(node.config[key] ?? "");

const computeTopologicalLayers = (definition: WorkflowDefinition): string[][] => {
  const nodeIds = new Set(definition.nodes.map((node) => node.id));
  const incoming = new Map<string, string[]>(definition.nodes.map((node) => [node.id, []]));
  const outgoing = new Map<string, string[]>(definition.nodes.map((node) => [node.id, []]));
  definition.edges.forEach((edge) => {
    if (!nodeIds.has(edge.source) || !nodeIds.has(edge.target)) return;
    incoming.get(edge.target)?.push(edge.source);
    outgoing.get(edge.source)?.push(edge.target);
  });
  const remaining = new Set(nodeIds);
  const layers: string[][] = [];
  while (remaining.size > 0) {
    const layer = definition.nodes
      .map((node) => node.id)
      .filter((id) => remaining.has(id) && (incoming.get(id) ?? []).every((source) => !remaining.has(source)));
    if (layer.length === 0) {
      layers.push(definition.nodes.map((node) => node.id).filter((id) => remaining.has(id)));
      break;
    }
    layers.push(layer);
    layer.forEach((id) => remaining.delete(id));
  }
  return layers;
};

const outputPaths = (value: unknown, prefix = "", depth = 0): string[] => {
  if (!value || typeof value !== "object" || Array.isArray(value) || depth > 2) return prefix ? [prefix] : [];
  return Object.entries(value as Record<string, unknown>).flatMap(([key, child]) => {
    const path = prefix ? `${prefix}.${key}` : key;
    if (child && typeof child === "object" && !Array.isArray(child) && depth < 2) {
      return [path, ...outputPaths(child, path, depth + 1)];
    }
    return [path];
  });
};

const commonNodeOutputPaths = (node: WorkflowNode): string[] => {
  const agentType = String(node.config.agent_type ?? "");
  if (node.id === "review_pr" || (node.type === "agent" && ["reviewer", "pr_reviewer", "code_reviewer", "security_reviewer"].includes(agentType))) {
    return ["risk_score", "verdict", "summary"];
  }
  if (node.id === "scan_repo" || (node.type === "agent" && ["analyzer", "architect", "project_analyzer"].includes(agentType))) {
    return ["summary.risk_score", "summary", "content"];
  }
  if (node.id === "rag_norms" || node.type === "rag_query") return ["results"];
  if (node.type === "agent") return ["content", "trace_id"];
  return ["output", "summary"];
};

const availableUpstreamVariables = (
  definition: WorkflowDefinition,
  run: WorkflowRunRecord | null,
  scopeId: string | null,
  includeScope: boolean,
): string[] => {
  const variables = new Set(["{{inputs.diff_text}}", "{{inputs.query}}", "{{inputs.score}}"]);
  if (!scopeId) return Array.from(variables);
  const upstream = new Set<string>();
  const visit = (nodeId: string) => {
    definition.edges.filter((edge) => edge.target === nodeId).forEach((edge) => {
      if (upstream.has(edge.source)) return;
      upstream.add(edge.source);
      visit(edge.source);
    });
  };
  if (includeScope) upstream.add(scopeId);
  visit(scopeId);
  definition.nodes.filter((node) => upstream.has(node.id)).forEach((node) => {
    const paths = new Set(commonNodeOutputPaths(node));
    outputPaths(run?.outputs[node.id]).forEach((path) => paths.add(path));
    paths.forEach((path) => variables.add(`{{${node.id}.${path}}}`));
  });
  return Array.from(variables);
};

const conditionValue = (raw: string): string => {
  const value = raw.trim();
  if (!value) return '""';
  if (/^-?\d+(\.\d+)?$/.test(value) || ["true", "false", "null"].includes(value)) return value;
  if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) return value;
  return JSON.stringify(value);
};

export const WorkflowCanvasPage: React.FC<WorkflowCanvasPageProps> = ({ onRefreshStatus }) => {
  const [workflows, setWorkflows] = useState<WorkflowRecord[]>([]);
  const [workflowId, setWorkflowId] = useState("");
  const [name, setName] = useState("Untitled Workflow");
  const [definition, setDefinition] = useState<WorkflowDefinition>(createDefaultDefinition);
  const [skills, setSkills] = useState<SkillRecord[]>([]);
  const [mcpServers, setMcpServers] = useState<McpServer[]>([]);
  const [selection, setSelection] = useState<CanvasSelection>({ kind: "node", id: "review_agent" });
  const [connectionMode, setConnectionMode] = useState(false);
  const [connectionSource, setConnectionSource] = useState<string | null>(null);
  const [validation, setValidation] = useState<WorkflowRecord["validation"] | null>(null);
  const [jsonOpen, setJsonOpen] = useState(false);
  const [jsonText, setJsonText] = useState("");
  const [runInputs, setRunInputs] = useState('{\n  "diff_text": "",\n  "query": "architecture overview"\n}');
  const [run, setRun] = useState<WorkflowRunRecord | null>(null);
  const [runPanelTab, setRunPanelTab] = useState<RunPanelTab>("outputs");
  const [reviewer, setReviewer] = useState("tech-lead");
  const [approvalComment, setApprovalComment] = useState("");
  const [conditionVariable, setConditionVariable] = useState("{{inputs.score}}");
  const [conditionOperator, setConditionOperator] = useState<ConditionOperator>(">=");
  const [conditionTarget, setConditionTarget] = useState("0.4");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const dragRef = useRef<DragState | null>(null);

  const loadLatestRun = async (id: string) => {
    const runs = await api.listWorkflowRuns(id);
    const latest = runs[0];
    if (latest?.status === "waiting_approval") {
      const task = await api.getTask(latest.task_id);
      setRun({ ...latest, task, status: task.status });
    } else {
      setRun(latest ?? null);
    }
  };

  const openWorkflow = (workflow: WorkflowRecord) => {
    setWorkflowId(workflow.id);
    setName(workflow.name);
    setDefinition(cloneDefinition(workflow.definition));
    setValidation(workflow.validation);
    setSelection(null);
    setRun(null);
    setConnectionSource(null);
    void loadLatestRun(workflow.id).catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "运行记录加载失败"));
  };

  useEffect(() => {
    Promise.all([api.listWorkflows(), api.listSkills(), api.listMcpServers().catch(() => [])])
      .then(([workflowList, skillList, serverList]) => {
        setWorkflows(workflowList);
        setSkills(skillList);
        setMcpServers(serverList);
        if (workflowList[0]) openWorkflow(workflowList[0]);
      })
      .catch((reason: unknown) => setError(reason instanceof Error ? reason.message : "Workflow 加载失败"));
  }, []);

  useEffect(() => {
    setJsonText(JSON.stringify(definition, null, 2));
  }, [definition, jsonOpen]);

  useEffect(() => {
    setConditionVariable("{{inputs.score}}");
    setConditionOperator(">=");
    setConditionTarget("0.4");
  }, [selection?.kind, selection?.id]);

  const selectedNode = selection?.kind === "node" ? definition.nodes.find((node) => node.id === selection.id) ?? null : null;
  const selectedEdge = selection?.kind === "edge" ? definition.edges.find((edge) => edge.id === selection.id) ?? null : null;
  const variableScopeId = selectedNode?.id ?? selectedEdge?.source ?? null;
  const upstreamVariables = useMemo(
    () => availableUpstreamVariables(definition, run, variableScopeId, Boolean(selectedEdge)),
    [definition, run, variableScopeId, Boolean(selectedEdge)],
  );
  const selectedMcpServer = selectedNode?.type === "mcp_tool"
    ? mcpServers.find((server) => server.id === configText(selectedNode, "server_id"))
    : undefined;
  const hasTakenEdges = Boolean(run?.taken_edges?.length);
  const takenEdges = new Set(run?.taken_edges ?? []);
  const canvasWidth = Math.max(1100, ...definition.nodes.map((node) => node.position.x + 250));
  const canvasHeight = Math.max(480, ...definition.nodes.map((node) => node.position.y + 180));
  const compilePreview = validation?.compile_preview;

  const updateNode = (id: string, update: (node: WorkflowNode) => WorkflowNode) => {
    setDefinition((current) => ({ ...current, nodes: current.nodes.map((node) => (node.id === id ? update(node) : node)) }));
    setValidation(null);
  };

  const updateSelectedConfig = (key: string, value: string) => {
    if (!selectedNode) return;
    updateNode(selectedNode.id, (node) => ({ ...node, config: { ...node.config, [key]: value } }));
  };

  const updateEdge = (id: string, patch: Partial<WorkflowEdge>) => {
    setDefinition((current) => ({ ...current, edges: current.edges.map((edge) => (edge.id === id ? { ...edge, ...patch } : edge)) }));
    setValidation(null);
  };

  const newWorkflow = () => {
    setWorkflowId("");
    setName("Untitled Workflow");
    setDefinition(createDefaultDefinition());
    setSelection({ kind: "node", id: "review_agent" });
    setValidation(null);
    setRun(null);
    setNotice(null);
    setError(null);
  };

  const addNode = (type: Exclude<WorkflowNode["type"], "start">) => {
    const id = `${type}_${Date.now().toString(36)}`;
    const index = definition.nodes.length;
    const config: Record<string, unknown> = type === "agent"
      ? { agent_type: "reviewer" }
      : type === "skill"
        ? { skill_code: skills[0]?.skill_code ?? "" }
        : type === "rag_query"
          ? { collection: "default", query: "{{inputs.query}}" }
          : type === "mcp_tool"
            ? { server_id: mcpServers[0]?.id ?? "", tool_name: mcpServers[0]?.tools[0]?.tool_name ?? "" }
            : type === "condition"
              ? { expression: "{{inputs.score}} >= 0.4" }
              : type === "human_approval"
                ? { reason: "请审核此节点的执行结果" }
                : {};
    const node: WorkflowNode = {
      id,
      type,
      label: `${nodeLabels[type]} ${index}`,
      position: { x: 60 + (index % 4) * 190, y: 60 + (Math.floor(index / 4) % 3) * 125 },
      config,
      input_mapping: {},
      output_mapping: {},
    };
    setDefinition((current) => ({ ...current, nodes: [...current.nodes, node] }));
    setSelection({ kind: "node", id });
    setValidation(null);
  };

  const handleNodeClick = (node: WorkflowNode) => {
    if (!connectionMode) {
      setSelection({ kind: "node", id: node.id });
      return;
    }
    if (!connectionSource) {
      setConnectionSource(node.id);
      setSelection({ kind: "node", id: node.id });
      return;
    }
    if (connectionSource === node.id) {
      setConnectionSource(null);
      return;
    }
    const exists = definition.edges.some((edge) => edge.source === connectionSource && edge.target === node.id);
    if (!exists) {
      const edge: WorkflowEdge = {
        id: `edge_${Date.now().toString(36)}`,
        source: connectionSource,
        target: node.id,
        label: "",
        condition: "",
      };
      setDefinition((current) => ({ ...current, edges: [...current.edges, edge] }));
      setSelection({ kind: "edge", id: edge.id });
      setValidation(null);
    }
    setConnectionSource(null);
  };

  const handlePointerDown = (event: React.PointerEvent<HTMLDivElement>, node: WorkflowNode) => {
    if (connectionMode || event.button !== 0) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    dragRef.current = { id: node.id, startX: event.clientX, startY: event.clientY, originX: node.position.x, originY: node.position.y };
    setSelection({ kind: "node", id: node.id });
  };

  const handlePointerMove = (event: React.PointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag) return;
    const x = Math.max(0, drag.originX + event.clientX - drag.startX);
    const y = Math.max(0, drag.originY + event.clientY - drag.startY);
    updateNode(drag.id, (node) => ({ ...node, position: { x, y } }));
  };

  const handlePointerUp = (event: React.PointerEvent<HTMLDivElement>) => {
    dragRef.current = null;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  };

  const deleteSelection = () => {
    if (!selection) return;
    if (selection.kind === "edge") {
      setDefinition((current) => ({ ...current, edges: current.edges.filter((edge) => edge.id !== selection.id) }));
    } else {
      setDefinition((current) => ({
        ...current,
        nodes: current.nodes.filter((node) => node.id !== selection.id),
        edges: current.edges.filter((edge) => edge.source !== selection.id && edge.target !== selection.id),
      }));
    }
    setSelection(null);
    setValidation(null);
  };

  const validate = async () => {
    setBusy(true);
    setError(null);
    try {
      const result = await api.validateWorkflow(definition);
      setValidation(result);
      setNotice(result.valid ? `DAG 校验通过 · ${result.node_count ?? definition.nodes.length} 个节点` : "DAG 校验未通过，请查看错误");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "DAG 校验失败");
    } finally {
      setBusy(false);
    }
  };

  const autoLayout = async () => {
    setBusy(true);
    setError(null);
    try {
      const result = await api.validateWorkflow(definition);
      setValidation(result);
      const previewLayers = result.compile_preview?.topological_layers ?? [];
      const previewNodeCount = previewLayers.reduce((total, layer) => total + layer.length, 0);
      const layers = previewNodeCount === definition.nodes.length ? previewLayers : computeTopologicalLayers(definition);
      const positions = new Map<string, { x: number; y: number }>();
      layers.forEach((layer, layerIndex) => layer.forEach((nodeId, rowIndex) => {
        positions.set(nodeId, { x: layerIndex * 230 + 48, y: rowIndex * 130 + 48 });
      }));
      setDefinition((current) => ({
        ...current,
        nodes: current.nodes.map((node) => ({ ...node, position: positions.get(node.id) ?? node.position })),
      }));
      setNotice(result.valid ? `已按 ${layers.length} 个拓扑层自动整理布局` : "已整理可用拓扑层；DAG 仍有校验错误，请检查提示");
    } catch (reason) {
      const layers = computeTopologicalLayers(definition);
      const positions = new Map<string, { x: number; y: number }>();
      layers.forEach((layer, layerIndex) => layer.forEach((nodeId, rowIndex) => positions.set(nodeId, { x: layerIndex * 230 + 48, y: rowIndex * 130 + 48 })));
      setDefinition((current) => ({ ...current, nodes: current.nodes.map((node) => ({ ...node, position: positions.get(node.id) ?? node.position })) }));
      setError(reason instanceof Error ? `${reason.message} · 已使用本地拓扑布局` : "校验服务不可用，已使用本地拓扑布局");
    } finally {
      setBusy(false);
    }
  };

  const generateConditionBranches = () => {
    if (!selectedNode || selectedNode.type !== "condition") return;
    const stamp = Date.now().toString(36);
    const outgoing = definition.edges.filter((edge) => edge.source === selectedNode.id);
    const expression = configText(selectedNode, "expression") || "{{inputs.score}} >= 0.4";
    const newNodes: WorkflowNode[] = [];
    const newEdges: WorkflowEdge[] = [];
    const trueEdge = outgoing[0];
    const falseEdge = outgoing[1];
    const trueTarget = trueEdge?.target ?? `agent_true_${stamp}`;
    const falseTarget = falseEdge?.target ?? `agent_else_${stamp}`;
    if (!trueEdge) newNodes.push({ id: trueTarget, type: "agent", label: "True Branch", position: { x: selectedNode.position.x + 230, y: selectedNode.position.y }, config: { agent_type: "reviewer" }, input_mapping: {}, output_mapping: {} });
    if (!falseEdge) newNodes.push({ id: falseTarget, type: "agent", label: "False / Else Branch", position: { x: selectedNode.position.x + 230, y: selectedNode.position.y + 130 }, config: { agent_type: "reporter" }, input_mapping: {}, output_mapping: {} });
    if (!trueEdge) newEdges.push({ id: `edge_true_${stamp}`, source: selectedNode.id, target: trueTarget, label: "True", condition: expression });
    if (!falseEdge) newEdges.push({ id: `edge_else_${stamp}`, source: selectedNode.id, target: falseTarget, label: "False", condition: "else" });
    const trueEdgeId = trueEdge?.id ?? `edge_true_${stamp}`;
    setDefinition((current) => ({
      ...current,
      nodes: [...current.nodes, ...newNodes],
      edges: [
        ...current.edges.map((edge) => {
          if (trueEdge && edge.id === trueEdge.id) return { ...edge, label: "True", condition: expression };
          if (falseEdge && edge.id === falseEdge.id) return { ...edge, label: "False", condition: "else" };
          return edge;
        }),
        ...newEdges,
      ],
    }));
    setSelection({ kind: "edge", id: trueEdgeId });
    setValidation(null);
    setNotice("已生成 True 条件分支与 else 回退分支");
  };

  const addParallelBranch = () => {
    if (!selectedNode || selectedNode.type !== "parallel") return;
    const stamp = Date.now().toString(36);
    const branchId = `agent_parallel_${stamp}`;
    const branchIndex = definition.edges.filter((edge) => edge.source === selectedNode.id).length;
    const node: WorkflowNode = {
      id: branchId,
      type: "agent",
      label: `Parallel Branch ${branchIndex + 1}`,
      position: { x: selectedNode.position.x + 230, y: selectedNode.position.y + branchIndex * 130 },
      config: { agent_type: "analyzer" },
      input_mapping: {},
      output_mapping: {},
    };
    const edge: WorkflowEdge = { id: `edge_parallel_${stamp}`, source: selectedNode.id, target: branchId, label: `branch ${branchIndex + 1}` };
    setDefinition((current) => ({ ...current, nodes: [...current.nodes, node], edges: [...current.edges, edge] }));
    setSelection({ kind: "node", id: branchId });
    setValidation(null);
    setNotice("已添加并行分支节点与连线");
  };

  const persistWorkflow = async () => {
    const body = { name: name.trim(), description: "Created in DevStudio visual canvas", definition };
    const saved = workflowId ? await api.updateWorkflow(workflowId, body) : await api.createWorkflow(body);
    setWorkflowId(saved.id);
    setName(saved.name);
    setDefinition(cloneDefinition(saved.definition));
    setValidation(saved.validation);
    setWorkflows((current) => {
      const exists = current.some((workflow) => workflow.id === saved.id);
      return exists ? current.map((workflow) => (workflow.id === saved.id ? saved : workflow)) : [saved, ...current];
    });
    onRefreshStatus();
    return saved;
  };

  const save = async () => {
    if (!name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const saved = await persistWorkflow();
      setNotice(`Workflow 已保存 · v${saved.version}`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Workflow 保存失败");
    } finally {
      setBusy(false);
    }
  };

  const execute = async () => {
    if (!name.trim()) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const inputs = JSON.parse(runInputs) as Record<string, unknown>;
      if (!inputs || Array.isArray(inputs) || typeof inputs !== "object") throw new Error("运行输入必须是 JSON 对象");
      const saved = await persistWorkflow();
      if (!saved.validation.valid) throw new Error(saved.validation.errors.join("；") || "请先修复 DAG 校验错误");
      const nextRun = await api.executeWorkflow(saved.id, { inputs, actor: "developer" });
      setRun(nextRun);
      setRunPanelTab("outputs");
      setNotice(`Workflow 运行已启动 · ${nextRun.status}`);
      onRefreshStatus();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Workflow 运行失败");
    } finally {
      setBusy(false);
    }
  };

  const approveRun = async () => {
    if (!run) return;
    setBusy(true);
    setError(null);
    try {
      await api.decideApproval(run.task_id, {
        approval_id: run.task?.approvals?.find(a => a.status === "pending")?.id,
        decision: "approved", reviewer, comment: approvalComment,
      });
      await loadLatestRun(run.workflow_id);
      setApprovalComment("");
      setNotice("审批通过，Workflow 已恢复执行");
      onRefreshStatus();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Workflow 审批失败");
    } finally {
      setBusy(false);
    }
  };

  const applyJson = () => {
    try {
      const parsed = JSON.parse(jsonText) as WorkflowDefinition;
      if (!Array.isArray(parsed.nodes) || !Array.isArray(parsed.edges)) throw new Error("JSON 必须包含 nodes 与 edges 数组");
      setDefinition(parsed);
      setSelection(null);
      setValidation(null);
      setNotice("JSON 定义已应用到画布");
      setError(null);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "JSON 格式无效");
    }
  };

  const updateMapping = (field: "input_mapping" | "output_mapping", oldKey: string, nextKey: string, value?: string) => {
    if (!selectedNode) return;
    updateNode(selectedNode.id, (node) => ({
      ...node,
      [field]: Object.fromEntries(
        Object.entries(node[field] ?? {}).map(([key, currentValue]) => [key === oldKey ? nextKey : key, value !== undefined ? value : currentValue]),
      ),
    }));
  };

  const removeMapping = (field: "input_mapping" | "output_mapping", key: string) => {
    if (!selectedNode) return;
    updateNode(selectedNode.id, (node) => ({ ...node, [field]: Object.fromEntries(Object.entries(node[field] ?? {}).filter(([currentKey]) => currentKey !== key)) }));
  };

  const appendInputVariable = (variable: string) => {
    if (!selectedNode) return;
    updateNode(selectedNode.id, (node) => ({
      ...node,
      input_mapping: { ...node.input_mapping, [`input_${Object.keys(node.input_mapping ?? {}).length + 1}`]: variable },
    }));
  };

  const buildCondition = (mode: "replace" | "and" | "or", currentExpression: string, apply: (expression: string) => void) => {
    const next = conditionOperator === "default/else"
      ? "else"
      : `${conditionVariable} ${conditionOperator} ${conditionValue(conditionTarget)}`;
    if (mode === "replace" || !currentExpression.trim() || next === "else") {
      apply(next);
      return;
    }
    apply(`${currentExpression.trim()} ${mode === "and" ? "&&" : "||"} ${next}`);
  };

  const renderConditionBuilder = (currentExpression: string, apply: (expression: string) => void) => (
    <div className="rounded-xl border border-amber-100 bg-amber-50/40 p-2.5">
      <div className="mb-2 text-[11px] font-semibold text-amber-800">可视化条件构建器</div>
      <div className="space-y-2">
        <select aria-label="条件变量" className="input-field !bg-white !py-1.5 font-mono text-[10px]" value={conditionVariable} disabled={conditionOperator === "default/else"} onChange={(event) => setConditionVariable(event.target.value)}>
          {upstreamVariables.map((variable) => <option key={variable} value={variable}>{variable}</option>)}
        </select>
        <div className="flex gap-2">
          <select aria-label="条件运算符" className="input-field !w-28 !bg-white !py-1.5 font-mono text-[10px]" value={conditionOperator} onChange={(event) => setConditionOperator(event.target.value as ConditionOperator)}>
            {([">=", ">", "==", "!=", "<", "<=", "contains", "default/else"] as ConditionOperator[]).map((operator) => <option key={operator} value={operator}>{operator}</option>)}
          </select>
          <input className="input-field min-w-0 flex-1 !bg-white !py-1.5 font-mono text-[10px]" value={conditionTarget} disabled={conditionOperator === "default/else"} onChange={(event) => setConditionTarget(event.target.value)} placeholder="目标值" />
        </div>
        <div className="grid grid-cols-3 gap-1">
          <button type="button" className="rounded-md border border-amber-200 bg-white px-1.5 py-1.5 text-[10px] text-amber-700 hover:bg-amber-50" onClick={() => buildCondition("replace", currentExpression, apply)}>生成</button>
          <button type="button" className="rounded-md border border-amber-200 bg-white px-1.5 py-1.5 text-[10px] text-amber-700 hover:bg-amber-50" onClick={() => buildCondition("and", currentExpression, apply)}>追加 AND</button>
          <button type="button" className="rounded-md border border-amber-200 bg-white px-1.5 py-1.5 text-[10px] text-amber-700 hover:bg-amber-50" onClick={() => buildCondition("or", currentExpression, apply)}>追加 OR</button>
        </div>
      </div>
    </div>
  );

  const renderNodeConfig = (node: WorkflowNode) => {
    if (node.type === "agent") {
      return <div><label className="mb-1 block text-xs text-zinc-500">agent_type</label><select aria-label="agent_type" className="input-field" value={configText(node, "agent_type")} onChange={(event) => updateSelectedConfig("agent_type", event.target.value)}><option value="reviewer">reviewer</option><option value="analyzer">analyzer</option><option value="coach">coach</option><option value="planner">planner</option><option value="reporter">reporter</option><option value="custom">custom</option><optgroup label="Legacy aliases"><option value="pr_reviewer">pr_reviewer</option><option value="architect">architect</option><option value="learning_coach">learning_coach</option><option value="security_reviewer">security_reviewer</option></optgroup></select></div>;
    }
    if (node.type === "skill") {
      return <div><label className="mb-1 block text-xs text-zinc-500">skill_code</label><select aria-label="skill_code" className="input-field" value={configText(node, "skill_code")} onChange={(event) => updateSelectedConfig("skill_code", event.target.value)}><option value="">选择 Skill</option>{skills.map((skill) => <option key={skill.skill_code} value={skill.skill_code}>{skill.name} · {skill.version}</option>)}</select></div>;
    }
    if (node.type === "rag_query") {
      return <><div><label className="mb-1 block text-xs text-zinc-500">collection</label><input className="input-field" value={configText(node, "collection")} onChange={(event) => updateSelectedConfig("collection", event.target.value)} /></div><div><label className="mb-1 block text-xs text-zinc-500">query</label><textarea className="input-field font-mono text-xs" rows={3} value={configText(node, "query")} onChange={(event) => updateSelectedConfig("query", event.target.value)} /></div></>;
    }
    if (node.type === "mcp_tool") {
      const serverId = configText(node, "server_id");
      const toolName = configText(node, "tool_name");
      return <>
        <div><label className="mb-1 block text-xs text-zinc-500">MCP Server</label><select aria-label="MCP Server" className="input-field font-mono text-xs" value={serverId} onChange={(event) => updateNode(node.id, (current) => ({ ...current, config: { ...current.config, server_id: event.target.value, tool_name: "" } }))}><option value="">选择 MCP Server</option>{serverId && !mcpServers.some((server) => server.id === serverId) && <option value={serverId}>{serverId} · unavailable</option>}{mcpServers.map((server) => <option key={server.id} value={server.id}>{server.name} · {server.id}</option>)}</select></div>
        <div><label className="mb-1 block text-xs text-zinc-500">Tool</label><select aria-label="Tool" className="input-field font-mono text-xs" value={toolName} disabled={!selectedMcpServer} onChange={(event) => updateSelectedConfig("tool_name", event.target.value)}><option value="">选择 Tool</option>{toolName && !selectedMcpServer?.tools.some((tool) => tool.tool_name === toolName) && <option value={toolName}>{toolName} · unavailable</option>}{selectedMcpServer?.tools.map((tool) => <option key={tool.id} value={tool.tool_name}>{tool.tool_name}{tool.enabled ? "" : " · disabled"}</option>)}</select></div>
      </>;
    }
    if (node.type === "condition") {
      return <><div><label className="mb-1 block text-xs text-zinc-500">expression</label><textarea className="input-field font-mono text-xs" rows={3} value={configText(node, "expression")} onChange={(event) => updateSelectedConfig("expression", event.target.value)} placeholder="{{review_pr.risk_score}} >= 0.4" /></div>{renderConditionBuilder(configText(node, "expression"), (expression) => updateSelectedConfig("expression", expression))}</>;
    }
    if (node.type === "human_approval") {
      return <div><label className="mb-1 block text-xs text-zinc-500">reason</label><textarea aria-label="审批原因" className="input-field" rows={3} value={configText(node, "reason")} onChange={(event) => updateSelectedConfig("reason", event.target.value)} /></div>;
    }
    return <div className="rounded-lg bg-zinc-50 p-3 text-xs text-zinc-500">此节点类型无额外配置。</div>;
  };

  const renderMappingEditor = (field: "input_mapping" | "output_mapping") => {
    if (!selectedNode) return null;
    const mapping = selectedNode[field] ?? {};
    const isInput = field === "input_mapping";
    return <div className="border-t border-zinc-100 pt-3">
      <div className="mb-1 flex items-center justify-between"><label className="text-xs font-medium text-zinc-600">{field}</label><button type="button" className="text-xs text-brand-600" onClick={() => updateNode(selectedNode.id, (node) => ({ ...node, [field]: { ...node[field], [`${isInput ? "input" : "output"}_${Object.keys(node[field] ?? {}).length + 1}`]: isInput ? "{{node.field}}" : "summary" } }))}>+ 添加</button></div>
      <p className="mb-2 text-[10px] leading-relaxed text-zinc-400">{isInput ? "目标输入字段 ← 上游模板变量" : "目标字段名 ← 源输出路径，支持 summary.risk_score"}</p>
      {isInput && <div className="mb-2 rounded-lg bg-zinc-50 p-2"><div className="mb-1.5 text-[10px] font-medium text-zinc-500">上游变量快捷芯片 · 点击追加</div><div className="flex max-h-24 flex-wrap gap-1 overflow-y-auto">{upstreamVariables.map((variable) => <button type="button" key={variable} className="max-w-full truncate rounded-full border border-zinc-200 bg-white px-2 py-1 font-mono text-[9px] text-zinc-600 hover:border-brand-200 hover:text-brand-700" title={`追加 ${variable}`} onClick={() => appendInputVariable(variable)}>{variable}</button>)}</div></div>}
      <div className="space-y-2">
        {Object.entries(mapping).map(([key, value]) => <div key={key} className="space-y-1 rounded-lg bg-zinc-50 p-2"><div className="flex gap-1"><input aria-label={`${isInput ? "输入" : "输出"}映射键 ${key}`} className="input-field !px-2 !py-1 font-mono text-[10px]" value={key} onChange={(event) => updateMapping(field, key, event.target.value)} /><button type="button" aria-label={`删除映射 ${key}`} className="text-zinc-400 hover:text-rose-500" onClick={() => removeMapping(field, key)}><Trash2 className="h-3 w-3" /></button></div><input aria-label={`${isInput ? "输入" : "输出"}映射值 ${key}`} className="input-field !px-2 !py-1 font-mono text-[10px]" value={value} onChange={(event) => updateMapping(field, key, key, event.target.value)} placeholder={isInput ? "{{node.field}}" : "summary.risk_score"} /></div>)}
        {Object.keys(mapping).length === 0 && <div className="text-[11px] text-zinc-400">{isInput ? <>支持 {"{{node.field}}"} 与 {"{{inputs.field}}"} 模板</> : "添加输出字段映射，支持嵌套源路径"}</div>}
      </div>
    </div>;
  };

  return (
    <div className="space-y-4">
      {error && <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">{error}</div>}
      {notice && <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{notice}</div>}

      <div className="surface-card divide-y divide-zinc-100">
      <div className="flex flex-wrap items-center gap-2 p-3">
        <select aria-label="选择工作流" className="input-field !w-48 max-sm:!w-full" value={workflowId} onChange={(event) => { const workflow = workflows.find((item) => item.id === event.target.value); if (workflow) openWorkflow(workflow); }}>
          {!workflowId && <option value="">未保存的 Workflow</option>}
          {workflows.map((workflow) => <option key={workflow.id} value={workflow.id}>{workflow.name} · v{workflow.version}</option>)}
        </select>
        <button type="button" className="btn-secondary" onClick={newWorkflow}><Plus className="h-4 w-4" />新建 Workflow</button>
        <input aria-label="工作流名称" className="input-field min-w-44 flex-1" value={name} onChange={(event) => setName(event.target.value)} placeholder="Workflow name" />
        <button type="button" className={`btn-ghost ${jsonOpen ? "!border-brand-200 !bg-brand-50 !text-brand-700" : ""}`} onClick={() => setJsonOpen((open) => !open)}><Braces className="h-4 w-4" />JSON</button>
        <button type="button" className="btn-ghost" disabled={busy} onClick={() => void autoLayout()}><LayoutGrid className="h-4 w-4" />整理布局</button>
        <button type="button" className="btn-ghost" disabled={busy} onClick={() => void validate()}><CheckCircle2 className="h-4 w-4" />校验 DAG</button>
        <button type="button" className="btn-secondary" disabled={busy || !name.trim()} onClick={() => void save()}><Save className="h-4 w-4" />保存</button>
        <button type="button" className="btn-primary" disabled={busy || !name.trim()} onClick={() => void execute()}>{busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />}运行 Workflow</button>
      </div>

      <div className="flex flex-wrap items-center gap-1.5 p-3">
        <span className="mr-1 text-xs font-medium text-zinc-500">添加节点</span>
        {paletteTypes.map((type) => <button type="button" key={type} className="rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 text-xs text-zinc-600 hover:border-brand-200 hover:bg-brand-50 hover:text-brand-700 pressable" onClick={() => addNode(type)}><Plus className="mr-1 inline h-3 w-3" />{type}</button>)}
        <span className="mx-2 h-5 w-px bg-zinc-200" />
        <button type="button" className={`btn-secondary ${connectionMode ? "!border-brand-300 !bg-brand-50 !text-brand-700" : ""}`} onClick={() => { setConnectionMode((mode) => !mode); setConnectionSource(null); }}><Link2 className="h-3.5 w-3.5" />连线模式 {connectionMode ? "开启" : "关闭"}</button>
        {connectionMode && <span className="text-xs text-brand-600">{connectionSource ? `源节点 ${connectionSource} → 请选择目标节点` : "点击源节点，再点击目标节点"}</span>}
        {validation && <span className={`ml-auto text-xs font-medium ${validation.valid ? "text-emerald-700" : "text-rose-700"}`}>{validation.valid ? "DAG 校验通过" : validation.errors.join(" · ")}</span>}
      </div>

      {compilePreview && <div className="flex flex-wrap items-center gap-1.5 px-3 py-2">
        <span className="mr-1 text-[10px] font-semibold uppercase tracking-wider text-zinc-400">编译预览</span>
        <span className="rounded-full bg-zinc-100 px-2 py-1 text-[10px] text-zinc-600">拓扑层 {compilePreview.topological_layers.length}</span>
        <span className="rounded-full bg-indigo-50 px-2 py-1 text-[10px] text-indigo-700">并行组 {compilePreview.parallel_groups.length}</span>
        <span className="rounded-full bg-amber-50 px-2 py-1 text-[10px] text-amber-700">条件路由 {compilePreview.conditional_routers.length}</span>
        {compilePreview.template_warnings.map((warning, index) => <span key={`${warning}-${index}`} className="rounded-full bg-amber-50 px-2 py-1 text-[10px] text-amber-700 ring-1 ring-inset ring-amber-200" title={warning}>template warning · {warning}</span>)}
      </div>}

      </div>

      {jsonOpen && (
        <div className="surface-card p-4">
          <div className="mb-2 flex items-center justify-between"><span className="text-xs font-semibold text-zinc-700">WorkflowDefinition JSON</span><button type="button" className="btn-secondary !py-1" onClick={applyJson}>应用到画布</button></div>
          <textarea aria-label="工作流定义 JSON" className="input-field h-64 font-mono text-xs" value={jsonText} onChange={(event) => setJsonText(event.target.value)} spellCheck={false} />
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        <div tabIndex={0} role="region" aria-label="工作流画布" className="relative h-[480px] overflow-auto rounded-xl border border-zinc-200/80 bg-zinc-50 xl:col-span-9">
          {hasTakenEdges && <div className="pointer-events-none sticky left-3 top-3 z-20 float-right mr-3 flex gap-2 rounded-lg border border-zinc-200 bg-white/95 px-2.5 py-1.5 text-[9px] shadow-sm backdrop-blur"><span className="flex items-center gap-1 text-emerald-700"><span className="h-0.5 w-4 bg-emerald-500" />已执行路径</span><span className="flex items-center gap-1 text-zinc-400"><span className="w-4 border-t border-dashed border-zinc-300" />未命中分支</span></div>}
          <div className="relative" style={{ width: canvasWidth, height: canvasHeight, backgroundImage: "radial-gradient(circle, #d4d4d8 1px, transparent 1px)", backgroundSize: "20px 20px" }}>
            <svg className="pointer-events-none absolute inset-0 h-full w-full" viewBox={`0 0 ${canvasWidth} ${canvasHeight}`}>
              <defs>
                <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#a1a1aa" /></marker>
                <marker id="arrow-selected" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="var(--accent)" /></marker>
                <marker id="arrow-taken" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#10b981" /></marker>
                <marker id="arrow-muted" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#d4d4d8" /></marker>
              </defs>
              {definition.edges.map((edge) => {
                const source = definition.nodes.find((node) => node.id === edge.source);
                const target = definition.nodes.find((node) => node.id === edge.target);
                if (!source || !target) return null;
                const x1 = source.position.x + 156;
                const y1 = source.position.y + 34;
                const x2 = target.position.x;
                const y2 = target.position.y + 34;
                const bend = Math.max(55, Math.abs(x2 - x1) * 0.45);
                const path = `M ${x1} ${y1} C ${x1 + bend} ${y1}, ${x2 - bend} ${y2}, ${x2} ${y2}`;
                const selected = selection?.kind === "edge" && selection.id === edge.id;
                const taken = takenEdges.has(edge.id);
                const stroke = hasTakenEdges ? (taken ? (selected ? "var(--accent)" : "#10b981") : "#d4d4d8") : (selected ? "var(--accent)" : "#a1a1aa");
                const marker = hasTakenEdges ? (taken ? (selected ? "arrow-selected" : "arrow-taken") : "arrow-muted") : (selected ? "arrow-selected" : "arrow");
                const label = edge.label || edge.condition;
                return (
                  <g key={edge.id} className="pointer-events-auto cursor-pointer" onClick={(event) => { event.stopPropagation(); setSelection({ kind: "edge", id: edge.id }); }}>
                    <path d={path} fill="none" stroke="transparent" strokeWidth="16" />
                    <path d={path} fill="none" stroke={stroke} strokeWidth={hasTakenEdges ? (taken ? 2.6 : 1.7) : (selected ? 2.5 : 1.7)} strokeDasharray={hasTakenEdges && !taken ? "5 4" : undefined} markerEnd={`url(#${marker})`} className="transition-colors" />
                    {label && <g transform={`translate(${(x1 + x2) / 2 - 55} ${(y1 + y2) / 2 - 12})`}><rect width="110" height="23" rx="11.5" fill={selected ? "var(--tint)" : "#ffffff"} stroke={selected ? "#c1b4ff" : (hasTakenEdges && taken ? "#a7f3d0" : "#e4e4e7")} /><text x="55" y="15" textAnchor="middle" fontSize="10" fill={selected ? "var(--accent)" : (hasTakenEdges && taken ? "#047857" : "#71717a")}>{label.length > 22 ? `${label.slice(0, 22)}…` : label}</text></g>}
                  </g>
                );
              })}
            </svg>

            {definition.nodes.map((node) => {
              const selected = selection?.kind === "node" && selection.id === node.id;
              const status = run?.node_statuses[node.id];
              const semantics = nodeSemantics[node.type];
              return (
                <div
                  key={node.id}
                  className={`absolute w-[156px] cursor-grab select-none rounded-xl border bg-white p-3 shadow-sm transition-shadow active:cursor-grabbing ${selected ? "border-brand-400 shadow-brand-100 ring-2 ring-brand-100" : connectionSource === node.id ? "border-brand-400 ring-2 ring-brand-100" : "border-zinc-200 hover:shadow-md"}`}
                  style={{ left: node.position.x, top: node.position.y }}
                  onPointerDown={(event) => handlePointerDown(event, node)}
                  onPointerMove={handlePointerMove}
                  onPointerUp={handlePointerUp}
                  onPointerCancel={handlePointerUp}
                  onClick={() => handleNodeClick(node)}
                >
                  <div className={`-mx-3 -mt-3 mb-2 h-1 rounded-t-xl ${semantics.accent}`} />
                  <div className="flex items-center justify-between gap-2"><span className={`rounded px-1.5 py-0.5 font-mono text-[9px] uppercase ${semantics.badge}`}>{node.type}</span><NodeTypeIcon type={node.type} className={`h-3.5 w-3.5 ${selected ? "text-brand-500" : semantics.icon}`} /></div>
                  <div className="mt-1.5 truncate text-xs font-semibold text-zinc-900">{node.label}</div>
                  <div className="mt-1 truncate font-mono text-[9px] text-zinc-400">{node.id}</div>
                  {node.type === "skill" && configText(node, "skill_code") && <div className="mt-1.5 truncate rounded bg-brand-50 px-1.5 py-0.5 font-mono text-[9px] text-brand-700">{configText(node, "skill_code")}</div>}
                  {node.type === "mcp_tool" && configText(node, "tool_name") && <div className="mt-1.5 truncate rounded bg-emerald-50 px-1.5 py-0.5 font-mono text-[9px] text-emerald-700">{configText(node, "tool_name")}</div>}
                  {status && <span className={`mt-2 inline-block rounded-full px-1.5 py-0.5 text-[9px] font-medium ring-1 ring-inset ${nodeStatusStyle(status)}`}>{status}</span>}
                </div>
              );
            })}
          </div>
        </div>

        <aside className="surface-card h-[480px] overflow-y-auto p-4 xl:col-span-3">
          {!selectedNode && !selectedEdge && <div className="flex h-full flex-col items-center justify-center text-center text-sm text-zinc-400"><GitBranch className="mb-3 h-8 w-8 text-zinc-200" />选择节点或连线以编辑配置</div>}
          {selectedNode && (
            <div className="space-y-4">
              <div><div className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">Node Inspector</div><div className="mt-1 font-mono text-xs text-brand-600">{selectedNode.id}</div></div>
              <div><label className="mb-1 block text-xs text-zinc-500">label</label><input aria-label="节点名称" className="input-field" value={selectedNode.label} onChange={(event) => updateNode(selectedNode.id, (node) => ({ ...node, label: event.target.value }))} /></div>
              {selectedNode.type === "condition" && <button type="button" className="btn-secondary w-full !border-amber-200 !bg-amber-50 !text-amber-700" onClick={generateConditionBranches}><GitBranch className="h-3.5 w-3.5" />+ 生成 True/False 分支</button>}
              {selectedNode.type === "parallel" && <button type="button" className="btn-secondary w-full !border-indigo-200 !bg-indigo-50 !text-indigo-700" onClick={addParallelBranch}><GitFork className="h-3.5 w-3.5" />+ 添加并行分支节点</button>}
              {renderNodeConfig(selectedNode)}
              {renderMappingEditor("input_mapping")}
              {renderMappingEditor("output_mapping")}
              <button type="button" className="btn-secondary w-full !border-rose-200 !text-rose-600" onClick={deleteSelection}><Trash2 className="h-3.5 w-3.5" />Delete Node</button>
            </div>
          )}
          {selectedEdge && (
            <div className="space-y-4">
              <div><div className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">Edge Inspector</div><div className="mt-2 flex items-center gap-2 font-mono text-xs text-zinc-700"><span className="truncate">{selectedEdge.source}</span><ArrowRight className="h-3 w-3 text-brand-500" /><span className="truncate">{selectedEdge.target}</span></div></div>
              <div><label className="mb-1 block text-xs text-zinc-500">label</label><input aria-label="连线名称" className="input-field" value={selectedEdge.label ?? ""} onChange={(event) => updateEdge(selectedEdge.id, { label: event.target.value })} /></div>
              <div><label className="mb-1 block text-xs text-zinc-500">condition expression</label><textarea aria-label="连线条件" className="input-field font-mono text-xs" rows={5} value={selectedEdge.condition ?? ""} onChange={(event) => updateEdge(selectedEdge.id, { condition: event.target.value })} placeholder="{{review_pr.risk_score}} >= 0.4" /></div>
              {renderConditionBuilder(selectedEdge.condition ?? "", (condition) => updateEdge(selectedEdge.id, { condition }))}
              <button type="button" className="btn-secondary w-full !border-rose-200 !text-rose-600" onClick={deleteSelection}><Trash2 className="h-3.5 w-3.5" />Delete Edge</button>
            </div>
          )}
        </aside>
      </div>

      <div className="surface-card p-4">
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          <div className="lg:col-span-4"><label htmlFor="workflow-inputs" className="mb-1.5 block text-xs font-medium text-zinc-600">Run Inputs JSON</label><textarea id="workflow-inputs" className="input-field h-32 font-mono text-xs" value={runInputs} onChange={(event) => setRunInputs(event.target.value)} spellCheck={false} /></div>
          <div className="lg:col-span-8">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2"><div className="flex rounded-lg bg-zinc-100 p-0.5"><button type="button" className={`rounded-md px-2.5 py-1.5 text-[10px] font-medium ${runPanelTab === "outputs" ? "bg-white text-zinc-800 shadow-sm" : "text-zinc-500"}`} onClick={() => setRunPanelTab("outputs")}>节点输出 (Outputs)</button><button type="button" className={`rounded-md px-2.5 py-1.5 text-[10px] font-medium ${runPanelTab === "traces" ? "bg-white text-zinc-800 shadow-sm" : "text-zinc-500"}`} onClick={() => setRunPanelTab("traces")}>I/O 映射追踪 (I/O Traces)</button></div>{run && <span className={`rounded-full px-2 py-1 text-[10px] font-medium ring-1 ring-inset ${nodeStatusStyle(run.status)}`}>{run.status} · {run.id}</span>}</div>
            {!run && <div className="flex h-28 items-center justify-center rounded-xl border border-dashed border-zinc-200 text-xs text-zinc-400">保存并运行后显示节点输出与 I/O 映射追踪</div>}
            {run && (
              <div className="space-y-3">
                {run.status === "waiting_approval" && <div className="rounded-xl border border-amber-200 bg-amber-50 p-3"><div className="mb-2 flex items-center gap-2 text-xs font-semibold text-amber-900"><ShieldCheck className="h-4 w-4" />人工审批门禁</div><div className="flex flex-wrap gap-2"><input className="input-field !w-36 !bg-white !py-1.5" value={reviewer} onChange={(event) => setReviewer(event.target.value)} /><input className="input-field min-w-44 flex-1 !bg-white !py-1.5" value={approvalComment} onChange={(event) => setApprovalComment(event.target.value)} placeholder="审批意见" /><button type="button" className="btn-primary !bg-emerald-600 hover:!bg-emerald-700" disabled={busy} onClick={() => void approveRun()}>批准并恢复 Workflow 执行</button></div></div>}
                {runPanelTab === "outputs" && <div className="grid max-h-56 grid-cols-1 gap-2 overflow-y-auto md:grid-cols-2">
                  {Object.entries(run.outputs).map(([nodeId, output]) => <div key={nodeId} className="rounded-lg border border-zinc-100 bg-zinc-50 p-2"><div className="mb-1 flex items-center justify-between"><span className="font-mono text-[10px] font-medium text-zinc-700">{nodeId}</span><span className={`rounded px-1.5 py-0.5 text-[9px] ${nodeStatusStyle(run.node_statuses[nodeId])}`}>{run.node_statuses[nodeId] ?? "pending"}</span></div><pre className="max-h-28 overflow-auto whitespace-pre-wrap break-words font-mono text-[10px] text-zinc-500">{JSON.stringify(output, null, 2)}</pre></div>)}
                  {Object.keys(run.outputs).length === 0 && <div className="text-xs text-zinc-400">尚无节点输出</div>}
                </div>}
                {runPanelTab === "traces" && <div className="space-y-2">
                  <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-zinc-100 bg-zinc-50 p-2"><span className="mr-1 text-[10px] font-medium text-zinc-500">taken_edges</span>{(run.taken_edges ?? []).map((edgeId) => <span key={edgeId} className="rounded-full bg-emerald-50 px-2 py-1 font-mono text-[9px] text-emerald-700 ring-1 ring-inset ring-emerald-200">{edgeId}</span>)}{(run.taken_edges ?? []).length === 0 && <span className="text-[10px] text-zinc-400">暂无已执行连线</span>}</div>
                  <div className="grid max-h-56 grid-cols-1 gap-2 overflow-y-auto md:grid-cols-2">{Object.entries(run.io_traces ?? {}).map(([nodeId, trace]) => <div key={nodeId} className="rounded-lg border border-zinc-100 bg-zinc-50 p-2.5"><div className="mb-2 flex items-center justify-between"><span className="font-mono text-[10px] font-semibold text-zinc-700">{nodeId}</span><span className={`rounded px-1.5 py-0.5 text-[9px] ${nodeStatusStyle(run.node_statuses[nodeId])}`}>{run.node_statuses[nodeId] ?? "pending"}</span></div><div className="space-y-2"><div><div className="mb-1 text-[9px] font-semibold uppercase text-zinc-400">resolved_inputs</div><pre className="max-h-24 overflow-auto whitespace-pre-wrap break-words rounded bg-white p-2 font-mono text-[9px] text-zinc-500">{JSON.stringify(trace.resolved_inputs, null, 2)}</pre></div><div><div className="mb-1 text-[9px] font-semibold uppercase text-zinc-400">output_mapping</div><pre className="max-h-24 overflow-auto whitespace-pre-wrap break-words rounded bg-white p-2 font-mono text-[9px] text-zinc-500">{JSON.stringify(trace.output_mapping, null, 2)}</pre></div><div className="flex flex-wrap gap-1"><span className="text-[9px] text-zinc-400">output_keys</span>{trace.output_keys.map((key) => <span key={key} className="rounded bg-brand-50 px-1.5 py-0.5 font-mono text-[9px] text-brand-700">{key}</span>)}</div><div className="flex flex-wrap gap-1"><span className="text-[9px] text-zinc-400">raw_output_keys</span>{trace.raw_output_keys.map((key) => <span key={key} className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-[9px] text-zinc-500">{key}</span>)}</div></div></div>)}{Object.keys(run.io_traces ?? {}).length === 0 && <div className="text-xs text-zinc-400">尚无 I/O 映射追踪</div>}</div>
                </div>}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
