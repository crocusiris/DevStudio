import { useCallback, useEffect, useState } from "react";
import { api } from "./api/client";
import { CommandPalette } from "./components/CommandPalette";
import { Layout } from "./components/Layout";
import { BenchmarkPage } from "./pages/BenchmarkPage";
import { LlmPage } from "./pages/LlmPage";
import { MarketplacePage } from "./pages/MarketplacePage";
import { McpPage } from "./pages/McpPage";
import { MemoryPage } from "./pages/MemoryPage";
import { RagPage } from "./pages/RagPage";
import { SkillsPage } from "./pages/SkillsPage";
import { TasksPage } from "./pages/TasksPage";
import { WorkflowCanvasPage } from "./pages/WorkflowCanvasPage";
import { WorkspacePage } from "./pages/WorkspacePage";
import type { BusinessWorkflowType, PageId, SystemStatus } from "./types/api";

export default function App() {
  const [activePage, setActivePage] = useState<PageId>("workspace");
  const [activeWorkflow, setActiveWorkflow] = useState<BusinessWorkflowType>("pr_review");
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
            onRefreshStatus={refreshStatus}
          />
        );
      case "tasks":
        return <TasksPage onRefreshStatus={refreshStatus} />;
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
        onSelectPage={setActivePage}
        onOpenPalette={() => setPaletteOpen(true)}
        status={status}
      >
        {statusError && (
          <div className="mb-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700">
            {statusError}
          </div>
        )}
        {page}
      </Layout>
      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} onNavigate={navigate} />
    </>
  );
}
