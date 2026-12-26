import { useEffect, useRef } from "react";
import { BarChart3, BookOpen, Brain, Cpu, GitBranch, History, LayoutDashboard, Menu, Package, Plug, Search, ShieldCheck, X, type LucideIcon } from "lucide-react";
import type { PageId, SystemStatus } from "../types/api";

interface NavItem {
  id: PageId;
  label: string;
  icon: LucideIcon;
  badgeKey?: "pending_approvals";
}

const WORKSPACE_NAV: NavItem[] = [
  { id: "workspace", label: "工作台", icon: LayoutDashboard },
  { id: "tasks", label: "任务与审核", icon: History, badgeKey: "pending_approvals" },
  { id: "workflows", label: "工作流画布", icon: GitBranch },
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
  const title = [...WORKSPACE_NAV, ...CAPABILITIES_NAV].find(item => item.id === activePage)?.label;
  useEffect(() => {
    main.current?.scrollTo(0, 0);
    document.title = title + ' · DevStudio';
  }, [activePage, title]);

  const group = (label: string, items: NavItem[]) => (
    <nav aria-label={label} className="space-y-1">
      {items.map(({ id, icon: Icon, label, badgeKey }) => (
        <button key={id} className="rail-link" aria-current={activePage === id ? 'page' : undefined}
          onClick={() => { drawer.current?.close(); onSelectPage(id); }}>
          <Icon size={18} aria-hidden />{label}
          {badgeKey && !!status?.counts[badgeKey] && <span className="ml-auto rounded-full bg-brand-600 px-2 text-xs leading-5 text-white">{status.counts[badgeKey]}</span>}
        </button>
      ))}
    </nav>
  );
  const rail = (
    <div className="flex h-full flex-col px-4">
      <div className="flex items-center gap-2.5 px-3 py-7 text-[22px] font-semibold tracking-tight">
        <img src="/devstudio.svg" alt="" width="30" height="30" />DevStudio
        <button aria-label="关闭菜单" className="btn-ghost ml-auto !p-1 lg:hidden" onClick={() => drawer.current?.close()}><X size={18}/></button>
      </div>
      <button className="mb-5 flex items-center gap-2 rounded-xl bg-white/80 px-3 py-2.5 text-sm text-zinc-500 hover:bg-white" onClick={() => { drawer.current?.close(); onOpenPalette(); }}>
        <Search size={17} />快速导航 <kbd className="ml-auto rounded-md border border-zinc-200 px-1.5 text-xs leading-5">{navigator.platform.includes('Mac') ? '⌘ K' : 'Ctrl K'}</kbd>
      </button>
      <div className="min-h-0 flex-1 overflow-y-auto pb-4">
        {group('工作空间', WORKSPACE_NAV)}
        <div className="mb-2 mt-7 px-4 text-xs font-medium text-zinc-500">能力管理</div>
        {group('能力管理', CAPABILITIES_NAV)}
      </div>
      <div className="flex items-center gap-2 border-t border-zinc-200 px-3 py-5 text-xs text-zinc-600">
        <span className={'h-2 w-2 rounded-full ' + (offline ? 'bg-rose-600' : status?.pgvector_degraded ? 'bg-amber-500' : status ? 'bg-emerald-600' : 'bg-zinc-400')} />
        {offline ? '服务不可用' : status?.pgvector_degraded ? '向量库降级' : status ? '运行正常' : '连接中'}
        {status && !offline && <span className="ml-auto text-zinc-500" title={'存储 / 沙箱'}>{status.db_backend} · {status.sandbox.configured_mode}</span>}
      </div>
    </div>
  );
  return (
    <div className="flex h-dvh bg-[var(--shell)] lg:py-3 lg:pr-3">
      <aside className="hidden w-[234px] shrink-0 lg:block">{rail}</aside>
      <dialog className="m-0 h-dvh max-h-none w-72 max-w-[90vw] bg-[var(--shell)] text-zinc-900 backdrop:bg-zinc-950/25" ref={drawer} aria-label="导航菜单" onClick={e => { if(e.target === e.currentTarget) drawer.current?.close(); }}>{rail}</dialog>
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden bg-white lg:rounded-3xl">
        <header className="flex items-center gap-2 border-b border-zinc-100 px-3 py-2 lg:hidden">
          <button className="btn-ghost !p-2" aria-label="打开导航菜单" onClick={() => drawer.current?.showModal()}><Menu size={21}/></button>
          <img src="/devstudio.svg" width="23" height="23" alt=""/><span className="text-lg font-semibold tracking-tight">DevStudio</span>
          <button className="btn-ghost ml-auto !p-2" aria-label="快速导航" onClick={onOpenPalette}><Search size={19}/></button>
        </header>
        <main ref={main} className="min-h-0 flex-1 overflow-auto px-4 py-6 sm:p-8 lg:p-10">
          <div className={activePage === 'workspace' ? 'mx-auto max-w-[960px] lg:pt-5' : 'mx-auto max-w-[1440px]'}>
            {activePage !== 'workspace' && <h1 className="mb-6 text-2xl font-semibold tracking-tight">{title}</h1>}
            {children}
          </div>
        </main>
      </div>
    </div>
  );
}
