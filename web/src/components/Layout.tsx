import React, { useState } from "react";
import {
  Activity,
  BarChart3,
  BookOpen,
  Brain,
  Cpu,
  GitBranch,
  Layers,
  Menu,
  Package,
  Plug,
  Search,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import type { PageId, SystemStatus } from "../types/api";

interface NavItem {
  id: PageId;
  label: string;
  icon: React.FC<{ className?: string }>;
  badgeKey?: "pending_approvals";
}

const WORKSPACE_NAV: NavItem[] = [
  { id: "workspace", label: "研发工作台", icon: Layers },
  { id: "tasks", label: "任务与审核", icon: Activity, badgeKey: "pending_approvals" },
  { id: "workflows", label: "可视化 Workflow", icon: GitBranch },
];

const CAPABILITIES_NAV: NavItem[] = [
  { id: "rag", label: "RAG 知识库", icon: BookOpen },
  { id: "memory", label: "长期记忆", icon: Brain },
  { id: "skills", label: "Skill 与沙箱", icon: ShieldCheck },
  { id: "marketplace", label: "插件市场", icon: Package },
  { id: "mcp", label: "MCP 工具", icon: Plug },
  { id: "llm", label: "LLM 可观测", icon: Cpu },
  { id: "benchmark", label: "Benchmark 评测", icon: BarChart3 },
];

const PAGE_TITLES: Record<PageId, { title: string; subtitle: string }> = {
  workspace: { title: "研发工作台", subtitle: "PR 变更风险审查 · 项目入职学习 · 架构与技术债治理" },
  tasks: { title: "任务动态与人工审核", subtitle: "Harness 运行时时间线、产物归档、节点级审批与恢复" },
  workflows: { title: "可视化 Workflow 画布", subtitle: "拖拽编排并编译为 LangGraph 工作流执行" },
  rag: { title: "RAG 知识库治理", subtitle: "增量索引、文档版本化、文档级 ACL 与混合检索" },
  memory: { title: "受控长期记忆", subtitle: "候选提取、冲突检测、人工确认与 90 天复核衰减" },
  skills: { title: "Skill 插件与沙箱", subtitle: "契约校验、严格身份审批隔离、版本回滚与 Docker 沙箱" },
  marketplace: { title: "插件市场", subtitle: "6 类内置资源包、外部来源校验与 SKILL.md 自动转换" },
  mcp: { title: "MCP 工具治理", subtitle: "Server 配置、工具发现、审批控制与测试调用追踪" },
  llm: { title: "LLM 可观测与配置", subtitle: "Prompt 版本管理、按 Agent 路由、Fallback 与 A/B Test" },
  benchmark: { title: "Benchmark 评测中心", subtitle: "Chunk Gold Set 管理与多维系统评测指标" },
};

interface LayoutProps {
  activePage: PageId;
  onSelectPage: (page: PageId) => void;
  onOpenPalette: () => void;
  status: SystemStatus | null;
  children: React.ReactNode;
}

export const Layout: React.FC<LayoutProps> = ({
  activePage,
  onSelectPage,
  onOpenPalette,
  status,
  children,
}) => {
  const [mobileOpen, setMobileOpen] = useState(false);

  const renderNavGroup = (title: string, items: NavItem[]) => (
    <div className="mb-5">
      <div className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
        {title}
      </div>
      <nav className="space-y-0.5">
        {items.map((item) => {
          const Icon = item.icon;
          const active = activePage === item.id;
          const badgeVal =
            item.badgeKey === "pending_approvals" ? status?.counts.pending_approvals ?? 0 : 0;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                onSelectPage(item.id);
                setMobileOpen(false);
              }}
              className={`group flex w-full items-center justify-between rounded-lg px-3 py-2 text-sm font-medium transition-colors pressable ${
                active
                  ? "bg-orange-50 text-orange-700 ring-1 ring-inset ring-orange-200/80"
                  : "text-zinc-600 hover:bg-zinc-100/80 hover:text-zinc-900"
              }`}
            >
              <span className="flex items-center gap-2.5 truncate">
                <Icon
                  className={`h-4 w-4 shrink-0 ${
                    active ? "text-orange-500" : "text-zinc-400 group-hover:text-zinc-600"
                  }`}
                />
                <span className="truncate">{item.label}</span>
              </span>
              {badgeVal > 0 && (
                <span className="rounded-full bg-orange-500 px-1.5 py-0.5 text-[10px] font-semibold text-white">
                  {badgeVal}
                </span>
              )}
            </button>
          );
        })}
      </nav>
    </div>
  );

  const sidebarBody = (
    <div className="flex h-full flex-col bg-white border-r border-zinc-200/80">
      <div className="flex items-center justify-between px-4 py-4 border-b border-zinc-100">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-zinc-900 text-white shadow-sm">
            <Sparkles className="h-4 w-4 text-orange-400" />
          </div>
          <div>
            <div className="text-sm font-semibold tracking-tight text-zinc-950">DevStudio</div>
            <div className="text-[11px] text-zinc-400">研发理解与治理工作台</div>
          </div>
        </div>
        <button
          type="button"
          onClick={() => setMobileOpen(false)}
          className="rounded-md p-1 text-zinc-400 hover:bg-zinc-100 lg:hidden"
          aria-label="关闭菜单"
        >
          <X className="h-4 w-4" />
        </button>
      </div>

      <div className="px-3 pt-3 pb-2">
        <button
          type="button"
          onClick={onOpenPalette}
          className="flex w-full items-center justify-between rounded-lg border border-zinc-200/90 bg-zinc-50/70 px-3 py-1.5 text-xs text-zinc-500 hover:border-zinc-300 hover:bg-zinc-100/70 pressable"
        >
          <span className="flex items-center gap-2">
            <Search className="h-3.5 w-3.5 text-zinc-400" />
            快速导航...
          </span>
          <kbd className="rounded border border-zinc-200 bg-white px-1.5 py-0.5 font-mono text-[10px] text-zinc-500">
            ⌘K
          </kbd>
        </button>
      </div>

      <div className="flex-1 overflow-y-auto px-2.5 py-2">
        {renderNavGroup("工作空间", WORKSPACE_NAV)}
        {renderNavGroup("能力管理", CAPABILITIES_NAV)}
      </div>

      <div className="border-t border-zinc-100 px-4 py-3 text-[11px] text-zinc-500 space-y-1">
        <div className="flex items-center justify-between">
          <span>存储后端</span>
          <span className="font-mono text-zinc-700">{status?.db_backend ?? "sqlite"}</span>
        </div>
        <div className="flex items-center justify-between">
          <span>Skill 沙箱</span>
          <span
            className={`font-mono ${
              status?.sandbox.configured_mode === "docker" ? "text-orange-600 font-medium" : "text-zinc-700"
            }`}
          >
            {status?.sandbox.configured_mode ?? "local"}
          </span>
        </div>
      </div>
    </div>
  );

  const meta = PAGE_TITLES[activePage];

  return (
    <div className="flex h-screen w-full overflow-hidden bg-[#F7F7F8]">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:block lg:w-60 lg:shrink-0">{sidebarBody}</aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div className="fixed inset-0 bg-zinc-950/30" onClick={() => setMobileOpen(false)} />
          <div className="relative z-50 w-64 max-w-[80vw]">{sidebarBody}</div>
        </div>
      )}

      {/* Main content area */}
      <div className="flex flex-1 flex-col min-w-0 overflow-hidden">
        <header className="flex h-14 shrink-0 items-center justify-between border-b border-zinc-200/80 bg-white/90 px-4 lg:px-6 backdrop-blur-sm">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="rounded-lg border border-zinc-200 p-1.5 text-zinc-600 hover:bg-zinc-50 lg:hidden pressable"
              aria-label="打开导航菜单"
            >
              <Menu className="h-4 w-4" />
            </button>
            <div className="min-w-0">
              <h1 className="truncate text-sm font-semibold text-zinc-950">{meta.title}</h1>
              <p className="hidden truncate text-xs text-zinc-500 sm:block">{meta.subtitle}</p>
            </div>
          </div>

          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={onOpenPalette}
              className="hidden sm:inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 bg-zinc-50 px-2.5 py-1 text-xs text-zinc-600 hover:bg-zinc-100 pressable"
            >
              <Search className="h-3.5 w-3.5 text-zinc-400" />
              <span>Ctrl / ⌘ + K</span>
            </button>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-[11px] font-medium text-emerald-700">
              <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
              {status ? `运行中 · ${status.counts.skills} Skills` : "连接中..."}
            </span>
          </div>
        </header>

        <main className="flex-1 overflow-y-auto p-4 lg:p-6">
          <div className="mx-auto max-w-[1440px]">{children}</div>
        </main>
      </div>
    </div>
  );
};
