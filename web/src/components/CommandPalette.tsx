import React, { useEffect, useMemo, useRef, useState } from "react";
import { Command, Search, CornerDownLeft, X } from "lucide-react";
import type { BusinessWorkflowType, PageId } from "../types/api";

export interface PaletteCommand {
  id: string;
  label: string;
  group: string;
  hint: string;
  page: PageId;
  workflow?: BusinessWorkflowType;
}

const COMMANDS: PaletteCommand[] = [
  { id: "wf-pr", label: "PR 变更风险审查", group: "业务工作流", hint: "分析 Diff、调用链与测试缺口", page: "workspace", workflow: "pr_review" },
  { id: "wf-onb", label: "项目入职与架构学习", group: "业务工作流", hint: "架构导览、模块手册与项目陪练", page: "workspace", workflow: "onboarding" },
  { id: "wf-gov", label: "架构与技术债治理", group: "业务工作流", hint: "依赖耦合、循环依赖与架构漂移", page: "workspace", workflow: "architecture_governance" },
  { id: "nav-tasks", label: "任务动态与人工审核", group: "工作空间", hint: "事件时间线、审批、Checkpoint 恢复", page: "tasks" },
  { id: "nav-canvas", label: "可视化 Workflow 画布", group: "工作空间", hint: "拖拽编排并编译执行 LangGraph", page: "workflows" },
  { id: "nav-rag", label: "RAG 知识库治理", group: "能力管理", hint: "增量索引、版本化、ACL 与混合检索", page: "rag" },
  { id: "nav-mem", label: "长期记忆与 90 天衰减", group: "能力管理", hint: "候选确认、冲突替换与过期审计", page: "memory" },
  { id: "nav-skills", label: "Skill 插件与 Docker 沙箱", group: "能力管理", hint: "隔离审批、测试用例与版本回滚", page: "skills" },
  { id: "nav-mkt", label: "插件市场", group: "能力管理", hint: "6 类资源包与 SKILL.md 兼容安装", page: "marketplace" },
  { id: "nav-mcp", label: "MCP 工具管理", group: "能力管理", hint: "Server 发现、工具审批与调用日志", page: "mcp" },
  { id: "nav-llm", label: "模型设置与 LLM 可观测", group: "能力管理", hint: "OpenAI、Anthropic、Prompt 版本、回退与调用记录", page: "llm" },
  { id: "nav-bmk", label: "Benchmark 评测中心", group: "能力管理", hint: "Gold Set、Recall@K / Precision@K / MRR", page: "benchmark" },
];

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
  onNavigate: (page: PageId, workflow?: BusinessWorkflowType) => void;
}

export const CommandPalette: React.FC<CommandPaletteProps> = ({ open, onClose, onNavigate }) => {
  const [query, setQuery] = useState("");
  const [selectedIdx, setSelectedIdx] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return COMMANDS;
    return COMMANDS.filter(
      (c) =>
        c.label.toLowerCase().includes(q) ||
        c.hint.toLowerCase().includes(q) ||
        c.group.toLowerCase().includes(q) ||
        c.page.includes(q)
    );
  }, [query]);

  useEffect(() => {
    if (open) {
      setQuery("");
      setSelectedIdx(0);
      setTimeout(() => inputRef.current?.focus(), 20);
    }
  }, [open]);

  useEffect(() => {
    setSelectedIdx(0);
  }, [query]);

  if (!open) return null;

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setSelectedIdx((prev) => (prev + 1) % Math.max(1, filtered.length));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setSelectedIdx((prev) => (prev - 1 + Math.max(1, filtered.length)) % Math.max(1, filtered.length));
    } else if (e.key === "Enter" && filtered[selectedIdx]) {
      e.preventDefault();
      const target = filtered[selectedIdx];
      onNavigate(target.page, target.workflow);
      onClose();
    } else if (e.key === "Escape") {
      e.preventDefault();
      onClose();
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-zinc-950/35 px-4 pt-20 backdrop-blur-[2px]"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="快速导航"
    >
      <div
        className="w-full max-w-xl overflow-hidden rounded-2xl border border-zinc-200 bg-white shadow-2xl"
        onClick={(e) => e.stopPropagation()}
        onKeyDown={handleKeyDown}
      >
        <div className="flex items-center gap-2.5 border-b border-zinc-100 px-4 py-3">
          <Search className="h-4 w-4 text-zinc-400" />
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="快速跳转工作流、页面或治理模块..."
            className="w-full bg-transparent text-sm text-zinc-900 placeholder:text-zinc-400 focus:outline-none"
          />
          <button
            type="button"
            onClick={onClose}
            className="rounded-md p-1 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-600"
            aria-label="关闭"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="max-h-80 overflow-y-auto p-2">
          {filtered.length === 0 ? (
            <div className="py-10 text-center text-sm text-zinc-400">未找到匹配的导航项</div>
          ) : (
            filtered.map((item, idx) => {
              const active = idx === selectedIdx;
              return (
                <button
                  key={item.id}
                  type="button"
                  onMouseEnter={() => setSelectedIdx(idx)}
                  onClick={() => {
                    onNavigate(item.page, item.workflow);
                    onClose();
                  }}
                  className={`flex w-full items-center justify-between rounded-xl px-3 py-2.5 text-left transition-colors pressable ${
                    active ? "bg-brand-50 text-zinc-950" : "text-zinc-700 hover:bg-zinc-50"
                  }`}
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="text-sm font-medium">{item.label}</span>
                      <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-[11px] text-zinc-500">
                        {item.group}
                      </span>
                    </div>
                    <p className="mt-0.5 text-xs text-zinc-500">{item.hint}</p>
                  </div>
                  {active && <CornerDownLeft className="h-3.5 w-3.5 text-brand-500 shrink-0" />}
                </button>
              );
            })
          )}
        </div>

        <div className="flex items-center justify-between border-t border-zinc-100 bg-zinc-50/70 px-4 py-2 text-[11px] text-zinc-500">
          <div className="flex items-center gap-3">
            <span>↑↓ 选择</span>
            <span>Enter 跳转</span>
            <span>Esc 关闭</span>
          </div>
          <span className="inline-flex items-center gap-1 font-mono">
            <Command className="h-3 w-3" />K
          </span>
        </div>
      </div>
    </div>
  );
};
