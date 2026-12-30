import { useEffect, useRef, useState } from "react";
import {
  AudioLines, Bell, Blocks, BookOpen, Boxes, Brain, ChartNoAxesCombined, ChevronRight, ClipboardList,
  Cpu, LayoutDashboard, Menu, PanelLeft, Plug, Search, Server, Workflow, X, type LucideIcon,
} from "lucide-react";
import type { PageId, SystemStatus } from "../types/api";

interface NavItem {
  id: PageId;
  label: string;
  icon: LucideIcon;
}

const groups: { label: string; items: NavItem[] }[] = [
  { label: "工作空间", items: [
    { id: "workspace", label: "工作台", icon: LayoutDashboard },
    { id: "tasks", label: "任务与审核", icon: ClipboardList },
    { id: "workflows", label: "工作流画布", icon: Workflow },
  ] },
  { label: "知识与扩展", items: [
    { id: "rag", label: "RAG 知识库", icon: BookOpen },
    { id: "memory", label: "长期记忆", icon: Brain },
    { id: "skills", label: "Skill 与沙箱", icon: Boxes },
    { id: "marketplace", label: "插件市场", icon: Blocks },
    { id: "mcp", label: "MCP 工具", icon: Plug },
  ] },
  { label: "模型与评测", items: [
    { id: "llm", label: "模型设置", icon: Cpu },
    { id: "benchmark", label: "Benchmark 评测", icon: ChartNoAxesCombined },
  ] },
];

interface LayoutProps {
  activePage: PageId;
  onSelectPage: (page: PageId) => void;
  onOpenPalette: () => void;
  status: SystemStatus | null;
  offline: boolean;
  children: React.ReactNode;
}

export function Layout({ activePage, onSelectPage, onOpenPalette, status, offline, children }: LayoutProps) {
  const drawer = useRef<HTMLDialogElement>(null);
  const main = useRef<HTMLElement>(null);
  const [compact, setCompact] = useState(false);
  const current = groups.find(group => group.items.some(item => item.id === activePage));
  const title = current?.items.find(item => item.id === activePage)?.label;
  const waiting = status?.counts.pending_approvals ?? 0;
  useEffect(() => {
    main.current?.scrollTo(0, 0);
    document.title = title + " · DevStudio";
  }, [activePage, title]);

  const rail = (small: boolean) => (
    <div className="flex h-full flex-col px-3">
      <div className="flex h-[72px] shrink-0 items-center gap-2 px-2">
        <img src="/devstudio.svg" alt={small ? "DevStudio" : ""} width="36" height="36" />
        {!small && <span className="wordmark">DevStudio</span>}
        <button aria-label="关闭菜单" className="btn-ghost ml-auto !p-1 lg:hidden" onClick={() => drawer.current?.close()}><X size={18}/></button>
      </div>
      <div className="min-h-0 flex-1 space-y-6 overflow-y-auto pb-4 pt-3">
        {groups.map(group => (
          <nav aria-label={group.label} key={group.label} className="space-y-1">
            {small ? <hr className="mx-2 !mb-3 border-zinc-200" /> :
              <div className="px-3 pb-1.5 text-xs font-medium tracking-wider text-zinc-500">{group.label}</div>}
            {group.items.map(({ id, icon: Icon, label }) => (
              <div key={id} className="relative">
                <button className="rail-link" title={small ? label : undefined} aria-label={label}
                  aria-description={id === "tasks" && waiting > 0 ? `${waiting} 个待审批` : undefined}
                  aria-current={activePage === id ? "page" : undefined}
                  onClick={() => { drawer.current?.close(); onSelectPage(id); }}>
                  <Icon size={18} aria-hidden />
                  {!small && label}
                </button>
                {!small && id === "tasks" && waiting > 0 &&
                  <span aria-hidden="true" className="pointer-events-none absolute right-3 top-1/2 -translate-y-1/2 rounded-md bg-brand-100 px-1.5 text-xs font-medium leading-5 text-brand-700">{waiting}</span>}
              </div>
            ))}
          </nav>
        ))}
      </div>
      <div className="flex items-center gap-3 border-t border-zinc-200 px-2 py-5 text-xs">
        <span className="relative grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-zinc-200 bg-zinc-50 text-zinc-600">
          <Server size={17}/>
          <span className={"absolute -right-0.5 -top-0.5 h-2.5 w-2.5 rounded-full ring-2 ring-white " + (offline ? "bg-rose-600" : status?.pgvector_degraded ? "bg-amber-500" : status ? "bg-emerald-500" : "bg-zinc-400")} />
        </span>
        <div className={small ? "sr-only" : ""}>
          <div className="flex items-center gap-2 text-[13px] font-semibold">
            {offline ? "服务不可用" : status?.pgvector_degraded ? "向量库降级" : status ? "运行正常" : "连接中"}
            {status && !offline && <AudioLines size={15} className="text-zinc-400"/>}
          </div>
          {status && !offline && <div className="mt-0.5 text-zinc-500">{status.db_backend} · {status.sandbox.configured_mode} 沙箱</div>}
        </div>
      </div>
    </div>
  );
  return (
    <div className="flex h-dvh">
      <aside className={`hidden shrink-0 border-r border-zinc-200 bg-white lg:block ${compact ? "w-[78px]" : "w-[220px] xl:w-[232px]"}`}>{rail(compact)}</aside>
      <dialog className="m-0 h-dvh max-h-none w-72 max-w-[90vw] bg-white text-zinc-900" ref={drawer} aria-label="导航菜单"
        onClick={e => { if (e.target === e.currentTarget) drawer.current?.close(); }}>{rail(false)}</dialog>
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <header className="flex h-[60px] shrink-0 items-center gap-2 border-b border-zinc-200 bg-white px-3 sm:px-6">
          <button className="btn-ghost !p-2 lg:hidden" aria-label="打开导航菜单" onClick={() => drawer.current?.showModal()}><Menu size={21}/></button>
          <div className="flex items-center gap-1.5 lg:hidden"><img src="/devstudio.svg" width="29" height="29" alt=""/><span className="wordmark !text-lg">DevStudio</span></div>
          <div className="hidden items-center gap-2 text-sm lg:flex">
            <button className="btn-ghost !p-1.5" aria-label={compact ? "展开侧栏" : "收起侧栏"} onClick={() => setCompact(value => !value)}><PanelLeft size={18}/></button>
            <span className="mx-2 h-4 border-r border-zinc-200"/>
            <span className="text-zinc-500">{current?.label}</span>
            <ChevronRight size={14} className="text-zinc-400"/><span className="font-medium">{title}</span>
          </div>
          <button className="ml-auto flex items-center gap-2 rounded-lg p-2 text-[13px] text-zinc-500 hover:bg-zinc-100 sm:w-56 sm:border sm:border-zinc-200 sm:bg-zinc-50 sm:px-3 sm:py-1.5"
            aria-keyshortcuts="Control+k Meta+k" onClick={onOpenPalette}>
            <Search size={16}/><span className="sr-only sm:not-sr-only">搜索或跳转</span>
            <kbd className="ml-auto hidden rounded border border-zinc-200 bg-white px-1.5 font-sans text-[11px] leading-5 sm:inline">{navigator.platform.includes("Mac") ? "⌘ K" : "Ctrl K"}</kbd>
          </button>
          <span className="mx-2 h-5 border-r border-zinc-200"/>
          <button className="btn-ghost relative !p-2" aria-label={`审核通知，${waiting} 个待审批`} title="查看审核通知" onClick={() => onSelectPage("tasks")}>
            <Bell size={18}/>{waiting > 0 && <span className="absolute right-1.5 top-1 h-2 w-2 rounded-full bg-brand-500 ring-2 ring-white"/>}
          </button>
        </header>
        <main ref={main} className="min-h-0 flex-1 overflow-auto px-4 py-6 sm:px-7 lg:px-9 lg:py-8 xl:px-12">
          <div className={activePage === "workspace" ? "mx-auto max-w-[1160px]" : "mx-auto max-w-[1440px]"}>
            {activePage !== "workspace" && <h1 className="mb-6 text-[26px] font-bold tracking-tight">{title}</h1>}
            {children}
          </div>
        </main>
      </div>
    </div>
  );
}
