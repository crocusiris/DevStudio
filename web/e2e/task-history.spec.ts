import { expect, test, type Page } from "@playwright/test";
import type { TaskRecord } from "../src/types/api";

const created = "2026-01-02T08:00:00Z";
function task(index: number): TaskRecord {
  const id = `tsk_${index}`;
  const waiting = index >= 41;
  return {
    id, title: `审查批次 ${index}`, project_id: "alpha", actor: "Lin", workflow_type: "pr_review",
    status: waiting ? "waiting_approval" : "completed", created_at: created, updated_at: created,
    context: {}, input: {}, state: {}, checkpoint: {},
    approvals: waiting ? [{
      id: `gate_${index}`, task_id: id, node_name: "approval_gate", status: "pending",
      created_at: created, reason: `核对记录 ${index}`, requested_payload: {},
    }] : [],
  };
}

async function history(page: Page) {
  const tasks = Array.from({ length: 65 }, (_, index) => task(index + 1));
  const projects = [{ id: "alpha", name: "主仓库" }, { id: "beta", name: "文档仓库" }];
  await page.route("**/api/projects", route => route.fulfill({ json: projects }));
  await page.route(/\/api\/tasks\/tsk_\d+$/, route => route.fulfill({
    json: tasks.find(item => route.request().url().endsWith("/" + item.id)),
  }));
  await page.route("**/api/tasks/page?*", route => {
    const params = new URL(route.request().url()).searchParams;
    const limit = Number(params.get("limit"));
    const scope = tasks.filter(item => (!params.has("project_id") || item.project_id === params.get("project_id"))
      && (!params.has("workflow_type") || item.workflow_type === params.get("workflow_type"))
      && item.title.includes(params.get("q") ?? ""));
    const matches = scope.filter(item => !params.has("status") || params.get("status") === item.status);
    const anchor = matches.findIndex(item => item.id === params.get("anchor_id"));
    const offset = anchor >= 0 ? Math.floor(anchor / limit) * limit : Number(params.get("offset"));
    const pending = scope.filter(item => item.status === "waiting_approval").reverse();
    return route.fulfill({ json: {
      total: matches.length, limit, offset, items: matches.slice(offset, offset + limit),
      pending_count: pending.length, pending: pending.slice(0, 4).map(item => ({
        ...item.approvals![0], title: item.title, project_id: item.project_id,
      })),
    } });
  });
  return tasks;
}

const list = (page: Page) => page.getByRole("region", { name: "任务列表" });
const detail = (page: Page) => page.getByRole("region", { name: "任务详情" });

test("workspace review drafts belong to the pending approval", async ({ page }) => {
  let next = 41;
  await page.route("**/api/tasks?background=true", route => route.fulfill({ status: 202, json: task(next++) }));
  await page.goto("/");
  await expect(page.getByLabel("目标项目")).not.toHaveValue("");
  await page.getByRole("button", { name: "填入高风险示例" }).click();
  const start = page.getByRole("button", { name: "开始审查" });
  await start.click();
  await expect(page.getByText("核对记录 41")).toBeVisible();
  await page.getByLabel("审核意见").fill("仅适用于上一条任务");
  await start.click();
  await expect(page.getByText("核对记录 42")).toBeVisible();
  await expect(page.getByLabel("审核意见")).toHaveValue("");
});

test("workspace scopes recent tasks and locates a task beyond the first 50 records", async ({ page }) => {
  const tasks = await history(page);
  await page.route(/\/api\/tasks\?summary=true/, route => {
    const params = new URL(route.request().url()).searchParams;
    expect(params.get("limit")).toBe("6");
    const project = params.get("project_id");
    const title = project === "" ? "目录任务" : "文档任务";
    return route.fulfill({ json: project === "alpha" ? [tasks[64]] : [{ ...task(1), title }] });
  });
  await page.goto("/");
  const target = page.getByLabel("目标项目");
  await expect(page.getByText("审查批次 65")).toBeVisible();
  await target.selectOption("beta");
  await expect(page.getByText("文档任务")).toBeVisible();
  await expect(page.getByText("审查批次 65")).toHaveCount(0);
  await target.selectOption("");
  await expect(page.getByText("目录任务")).toBeVisible();
  await page.getByRole("button", { name: "查看全部", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "项目", exact: true })).toHaveValue("");
  await page.getByRole("button", { name: "工作台", exact: true }).click();
  await expect(page.getByText("目录任务")).toBeVisible();
  await target.selectOption("alpha");
  await page.getByRole("button", { name: /审查批次 65/ }).click();
  await expect(page.getByRole("combobox", { name: "项目", exact: true })).toHaveValue("alpha");
  await expect(detail(page).getByText("tsk_65")).toBeVisible();
  await expect(list(page).getByText("4 / 4")).toBeVisible();
  await list(page).getByRole("button", { name: "上一页" }).click();
  await expect(detail(page).getByText("tsk_41")).toBeVisible();
  await list(page).getByRole("button", { name: "下一页" }).click();
  await expect(detail(page).getByText("tsk_61")).toBeVisible();
  await page.getByRole("searchbox", { name: "搜索任务" }).fill("批次 1");
  await expect(list(page).getByText("共 11 条")).toBeVisible();
  await page.getByRole("combobox", { name: "工作流", exact: true }).selectOption("onboarding");
  await expect(list(page).getByText("没有符合筛选条件的任务")).toBeVisible();
  await list(page).getByRole("button", { name: "清空筛选" }).click();
  await expect(list(page).getByText("共 65 条")).toBeVisible();
  await expect(page.getByRole("combobox", { name: "项目", exact: true })).toHaveValue("all");
});

test("approval preview can switch status filters and jump to the matching page on mobile", async ({ page }) => {
  const tasks = await history(page);
  await page.goto("/");
  await page.getByRole("button", { name: "任务与审核", exact: true }).click();
  await page.setViewportSize({ width: 375, height: 812 });
  await page.getByLabel("状态").selectOption("completed");
  await expect(list(page).getByText("共 40 条")).toBeVisible();
  const preview = page.getByRole("region", { name: "待处理审批" });
  await expect(preview.getByText("25 个审批等待处理")).toBeVisible();
  await preview.getByRole("button", { name: /审查批次 65/ }).click();
  await expect(page.getByLabel("状态")).toHaveValue("waiting_approval");
  await expect(list(page).getByText("2 / 2")).toBeVisible();
  await expect(detail(page).getByText("核对记录 65")).toBeVisible();
  await detail(page).getByLabel("审批意见").fill("只属于 65");
  await list(page).getByRole("button", { name: /审查批次 63/ }).click();
  await expect(detail(page).getByLabel("审批意见")).toHaveValue("");
  expect(await page.locator("main").evaluate(node => node.scrollWidth - node.clientWidth)).toBe(0);
  tasks[62].actor = "另一位发起人";
  await page.getByRole("button", { name: "刷新任务" }).click();
  await expect(detail(page).getByText(/另一位发起人/)).toBeVisible();
});

test("a late approval reconciles the reopened task and never reuses a previous review", async ({ page }) => {
  const tasks = await history(page);
  let release!: () => void;
  const allowDecision = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/tasks/tsk_41/approval", async route => {
    expect(route.request().postDataJSON()).toMatchObject({ approval_id: "gate_41", comment: "已核对", decision: "approved" });
    await allowDecision;
    tasks[40] = { ...tasks[40], status: "completed", approvals: [] };
    await route.fulfill({ json: tasks[40] });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "任务与审核", exact: true }).click();
  await page.getByRole("button", { name: "查看全部待审批" }).click();
  await expect(list(page).getByText("共 25 条")).toBeVisible();
  await page.getByLabel("状态").selectOption("all");
  await expect(list(page).getByText("共 65 条")).toBeVisible();
  for (const n of [21, 41]) {
    await list(page).getByRole("button", { name: "下一页" }).click();
    await expect(detail(page).getByText(`tsk_${n}`)).toBeVisible();
  }
  await detail(page).getByLabel("审批意见").fill("已核对");
  const decision = page.waitForRequest("**/api/tasks/tsk_41/approval");
  await detail(page).getByRole("button", { name: "批准并恢复" }).click();
  await decision;
  await list(page).getByRole("button", { name: /审查批次 42/ }).click();
  await expect(detail(page).getByText("tsk_42")).toBeVisible();
  await list(page).getByRole("button", { name: /审查批次 41/ }).click();
  await expect(detail(page).getByText("核对记录 41")).toBeVisible();
  release();
  await expect(detail(page).getByText("已完成")).toBeVisible();
  await expect(detail(page).getByRole("button", { name: "批准并恢复" })).toHaveCount(0);
});

test("a stale approval link never opens a different pending decision", async ({ page }) => {
  const tasks = await history(page);
  await page.goto("/");
  await page.getByRole("button", { name: "任务与审核", exact: true }).click();
  const preview = page.getByRole("region", { name: "待处理审批" });
  await expect(preview.getByText("审查批次 65")).toBeVisible();
  tasks[64].status = "completed";
  await preview.getByRole("button", { name: /审查批次 65/ }).click();
  await expect(list(page).getByText("共 24 条")).toBeVisible();
  await expect(detail(page).getByText(/所选任务已不在/)).toBeVisible();
  await expect(detail(page).getByRole("button", { name: "批准并恢复" })).toHaveCount(0);
});

test("real task approval leaves a filtered queue and reopens the saved report", async ({ page, request }) => {
  const title = "审核历史回归 " + Date.now();
  const response = await request.post("/api/tasks", { data: {
    workflow_type: "pr_review", title, require_approval: true,
    diff_text: "diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-print(1)\n+print(2)",
  } });
  expect(response.ok()).toBeTruthy();
  const record = await response.json();
  expect(record.status).toBe("waiting_approval");
  await page.goto("/");
  const tasksButton = page.getByRole("button", { name: "任务与审核", exact: true });
  await expect(tasksButton).toHaveAccessibleDescription(/\d+ 个待审批/);
  await tasksButton.click();
  await page.getByRole("searchbox", { name: "搜索任务" }).fill(title);
  await expect(list(page).getByText("共 1 条")).toBeVisible();
  await page.getByRole("button", { name: "查看全部待审批" }).click();
  await expect(detail(page).getByText(record.id)).toBeVisible();
  await detail(page).getByLabel("审批意见").fill("可以生成报告");
  await detail(page).getByRole("button", { name: "批准并恢复" }).click();
  await expect(list(page).getByText("共 0 条")).toBeVisible();
  await detail(page).getByRole("button", { name: "查看更新后的任务" }).click();
  await expect(detail(page).getByText(record.id)).toBeVisible();
  await expect(detail(page).getByRole("button", { name: "下载 .md" })).toBeVisible();
  const saved = await (await request.get("/api/tasks/" + record.id)).json();
  expect(saved.approvals[0]).toMatchObject({ status: "approved", comment: "可以生成报告" });
});
