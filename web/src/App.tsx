import { Suspense, lazy, useCallback, useEffect, useState } from "react";
import { readRunningTask } from "./hooks/useLiveTask";
import { api } from "./api/client";
import { CommandPalette } from "./components/CommandPalette";
import { Layout } from "./components/Layout";
import { WorkspacePage } from "./pages/WorkspacePage";
import type { BusinessWorkflowType, PageId, SystemStatus } from "./types/api";

const TasksPage = lazy(() => import("./pages/TasksPage").then((mod) => ({ default: mod.TasksPage })));
const WorkflowCanvasPage = lazy(() => import("./pages/WorkflowCanvasPage").then((mod) => ({ default: mod.WorkflowCanvasPage })));
const RagPage = lazy(() => import("./pages/RagPage").then((mod) => ({ default: mod.RagPage })));
const MemoryPage = lazy(() => import("./pages/MemoryPage").then((mod) => ({ default: mod.MemoryPage })));
const SkillsPage = lazy(() => import("./pages/SkillsPage").then((mod) => ({ default: mod.SkillsPage })));
const MarketplacePage = lazy(() => import("./pages/MarketplacePage").then((mod) => ({ default: mod.MarketplacePage })));
const McpPage = lazy(() => import("./pages/McpPage").then((mod) => ({ default: mod.McpPage })));
const LlmPage = lazy(() => import("./pages/LlmPage").then((mod) => ({ default: mod.LlmPage })));
const BenchmarkPage = lazy(() => import("./pages/BenchmarkPage").then((mod) => ({ default: mod.BenchmarkPage })));

export default function App() {
  const [savedTask] = useState(readRunningTask);
  const [activePage, setActivePage] = useState<PageId>("workspace");
  const [activeWorkflow, setActiveWorkflow] = useState<BusinessWorkflowType>(savedTask?.workflow ?? "pr_review");
  const [taskLink, setTaskLink] = useState<{ initialId?: string; initialProjectId: string } | null>(null);
  const [projectId, setProjectId] = useState(savedTask?.projectId);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);

  const refreshStatus = useCallback(async () => {
    try {
      setStatus(await api.getSystemStatus());
      setStatusError(null);
    } catch (error) {
      setStatusError(error instanceof Error ? error.message : "无法获取系统状态");
    }
  }, []);

  useEffect(() => {
    void refreshStatus();
  }, [refreshStatus]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen((open) => !open);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, []);

  const navigate = (page: PageId, workflow?: BusinessWorkflowType) => {
    setTaskLink(null);
    setActivePage(page);
    if (workflow) setActiveWorkflow(workflow);
  };

  const page = (() => {
    switch (activePage) {
      case "workspace":
        return (
          <WorkspacePage
            activeWorkflow={activeWorkflow}
            onWorkflowChange={setActiveWorkflow}
            projectId={projectId}
            onProjectChange={setProjectId}
            onOpenTasks={(id) => {
              setTaskLink({ initialId: id, initialProjectId: projectId ?? "" });
              setActivePage("tasks");
            }}
            onRefreshStatus={refreshStatus}
          />
        );
      case "tasks":
        return <TasksPage key={taskLink ? "workspace" : "all"} {...taskLink} onRefreshStatus={refreshStatus} />;
      case "workflows":
        return <WorkflowCanvasPage onRefreshStatus={refreshStatus} />;
      case "rag":
        return <RagPage />;
      case "memory":
        return <MemoryPage />;
      case "skills":
        return <SkillsPage onRefreshStatus={refreshStatus} />;
      case "marketplace":
        return <MarketplacePage onRefreshStatus={refreshStatus} />;
      case "mcp":
        return <McpPage />;
      case "llm":
        return <LlmPage />;
      case "benchmark":
        return <BenchmarkPage />;
    }
  })();

  return (
    <>
      <Layout
        activePage={activePage}
        onSelectPage={navigate}
        offline={!!statusError}
        onOpenPalette={() => setPaletteOpen(true)}
        status={status}
      >
        {statusError && (
          <div className="mb-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700" role="alert">
            {statusError}{" "}
            <button type="button" className="underline" onClick={() => void refreshStatus()}>
              重新连接
            </button>
          </div>
        )}
        <Suspense fallback={<p className="text-sm text-zinc-500">正在打开页面</p>}>{page}</Suspense>
      </Layout>
      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} onNavigate={navigate} />
    </>
  );
}
