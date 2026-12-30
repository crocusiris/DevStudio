import { expect, test, type Page } from "@playwright/test";
import type { HarnessEvent, TaskRecord } from "../src/types/api";

const running: TaskRecord = {
  id: "task-stream", title: "实时审查", actor: "developer", status: "running", workflow_type: "pr_review",
  context: {}, input: {}, state: {}, checkpoint: {}, events: [], approvals: [], artifacts: [],
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
};

function event(seq: number, role: string, payload: HarnessEvent["payload"], type = "agent_message"): HarnessEvent {
  return {
    id: "event-" + seq, task_id: running.id, actor: role, node_name: role, seq, event_type: type,
    payload: { round: 1, role, ...payload }, created_at: running.created_at,
  };
}

const history = [
  event(1, "planner", { kind: "plan", summary: "先检查变更", recipients: ["reviewer"],
    assignments: [{ role: "reviewer", goal: "排查调用方" }] }),
  event(2, "reviewer", { tool: "change_impact", summary: "找到两个调用方" }, "agent_tool"),
  event(3, "supervisor", { kind: "challenge", summary: "请复查测试覆盖情况", recipients: ["reviewer"] }),
  event(4, "reviewer", { kind: "opinion", round: 2, recipients: ["supervisor"], source: "model", model: "example",
    summary: "已复查调用路径。" + "说明".repeat(130) + "全文结尾" }),
];
const collaboration = (page: Page) => page.getByRole("region", { name: "智能体协作" });

test("streamed handoffs survive replay, stale snapshots and reload without a second POST", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  let posts = 0;
  let done = false;
  await page.route("**/api/tasks?background=true", async route => {
    posts++;
    await route.fulfill({ json: running, status: 202 });
  });
  await page.route("**/api/tasks/task-stream", route => route.fulfill({ json: done
    ? { ...running, status: "completed", events: history }
    : { ...running, events: history.slice(0, 1) } }));
  await page.route("**/api/tasks/task-stream/events/stream", route => route.fulfill({
    contentType: "text/event-stream",
    body: [history[0], history[0], ...history.slice(1), { ...history[3], seq: 5, task_id: "other" }]
      .map(item => "data: " + JSON.stringify(item) + "\n\n").join(""),
  }));
  await page.goto("/");
  await expect(page.getByLabel("目标项目")).not.toHaveValue("");
  await page.getByRole("button", { name: "填入高风险示例" }).click();
  await page.getByRole("button", { name: "开始审查" }).click();
  const panel = collaboration(page);
  await expect(panel.getByText("复核意见")).toBeVisible();
  await expect(panel.getByText("提出质疑")).toBeVisible();
  await expect(page.getByRole("button", { name: "执行中…" })).toBeDisabled();
  await panel.getByRole("button", { name: "展开全文" }).click();
  await expect(panel.getByText(/全文结尾/)).toBeVisible();
  await panel.getByRole("button", { name: "查看更早的 2 条记录" }).click();
  await expect(panel.getByText(/排查调用方/)).toBeVisible();
  await expect(panel.getByText("工具 · 变更影响")).toBeVisible();
  await expect(panel.getByText("复核意见")).toHaveCount(1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await page.reload();
  await expect(panel.getByText("复核意见")).toBeVisible();
  done = true;
  await expect(page.getByRole("button", { name: "重新生成报告" })).toBeVisible();
  expect(posts).toBe(1);
});

test("task details ignore late responses after switching and poll if the stream fails", async ({ page }) => {
  const legacy = { ...running, id: "old", title: "早期任务", status: "completed" };
  let finish = false;
  await page.route("**/api/tasks/page?*", route => route.fulfill({
    json: { items: [running, legacy], limit: 20, offset: 0, total: 2, pending_count: 0, pending: [] },
  }));
  await page.route("**/api/tasks/old", route => route.fulfill({ json: legacy }));
  await page.route("**/api/tasks/task-stream", route => route.fulfill({
    json: finish ? { ...running, status: "completed", events: history } : { ...running, events: history.slice(0, 1) },
  }));
  await page.route("**/api/tasks/task-stream/events/stream", route => route.abort());
  await page.goto("/");
  await page.getByRole("button", { name: "任务与审核", exact: true }).click();
  const panel = collaboration(page);
  await expect(panel.getByText("先检查变更")).toBeVisible();
  await page.getByRole("button", { name: /早期任务/ }).click();
  await expect(page.getByRole("heading", { name: "早期任务" })).toBeVisible();
  await expect(panel).toHaveCount(0);
  await page.getByRole("button", { name: /实时审查/ }).click();
  await expect(panel.getByText("先检查变更")).toBeVisible();
  finish = true;
  await expect(panel.getByText("复核意见")).toBeVisible();
  await expect(page.getByRole("button", { name: "重试节点" })).toBeVisible();
});
