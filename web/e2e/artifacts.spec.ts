import { expect, test, type Locator, type Page } from "@playwright/test";
import type { HarnessArtifact, TaskRecord } from "../src/types/api";

const report: HarnessArtifact = {
  id: "report", task_id: "test-task", title: "代码/审查", artifact_type: "pr_review_report",
  content_format: "markdown", metadata: { revision: 2 }, created_at: "2026-01-01T00:00:00Z",
  content: [
    "# 审查记录", "", "## 风险发现", "- **模块**: `app/config.py`", "- <img src=x onerror=alert(1)>",
    "### 修复示例", "```python", "print('ok')", "```", "x".repeat(450),
  ].join("\n"),
};
const output: HarnessArtifact = {
  ...report, id: "output", title: "工作流输出", artifact_type: "workflow_output",
  content_format: "json", content: '{"result":"通过","source": 2}',
};

async function openReports(page: Page, artifacts: HarnessArtifact[]) {
  const task: TaskRecord = {
    id: report.task_id, title: "测试任务", actor: "developer", status: "completed", workflow_type: "pr_review",
    context: {}, input: {}, state: {}, checkpoint: {}, artifacts, created_at: report.created_at, updated_at: report.created_at,
  };
  await page.route("**/api/tasks?background=true", route => route.fulfill({ json: task, status: 202 }));
  await page.goto("/");
  await expect(page.getByLabel("目标项目")).not.toHaveValue("");
  await page.getByRole("button", { name: "填入高风险示例" }).click();
  await page.getByRole("button", { name: "开始审查" }).click();
  await expect(page.getByRole("article")).toHaveCount(artifacts.length);
}

async function expectDownload(card: Locator, filename: string, content: string) {
  const pending = card.page().waitForEvent("download");
  await card.getByRole("button", { name: /下载/ }).click();
  const download = await pending;
  expect(download.suggestedFilename()).toBe(filename);
  const stream = await download.createReadStream();
  stream.setEncoding("utf8");
  let text = "";
  for await (const chunk of stream) text += chunk;
  expect(text).toBe(content);
}

test("report previews are inert and export the original body or full artifact", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: async (text: string) => sessionStorage.setItem("copied", text) },
    });
  });
  await openReports(page, [report, output]);
  const card = page.getByRole("article", { name: report.title });
  const data = page.getByRole("article", { name: output.title });
  await expect(card.getByRole("heading", { name: "风险发现" })).toBeVisible();
  await expect(card.getByRole("listitem")).toHaveCount(2);
  await expect(card.locator("li code")).toHaveText("app/config.py");
  await expect(card.locator("pre code")).toHaveText("print('ok')");
  await expect(card.locator("img")).toHaveCount(0);
  await expect(card.getByText(/<img src=x/)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await card.getByRole("button", { name: "复制产物" }).click();
  await expect(card.getByText("已复制")).toBeVisible();
  expect(await page.evaluate(() => sessionStorage.getItem("copied"))).toBe(report.content);
  await expectDownload(card, "代码_审查.md", report.content);
  await expectDownload(data, "工作流输出.json", output.content);

  const mode = page.getByRole("group", { name: "产物视图" });
  await mode.getByRole("button", { name: "JSON" }).click();
  const full = JSON.stringify(output, null, 2);
  await expect(data.locator("pre")).toHaveText(full);
  await data.getByRole("button", { name: "复制产物" }).click();
  await expect(data.getByText("已复制")).toBeVisible();
  expect(await page.evaluate(() => sessionStorage.getItem("copied"))).toBe(full);
  await expectDownload(data, "工作流输出.json", full);
  await mode.getByRole("button", { name: "正文" }).click();
  await expect(card.getByRole("listitem")).toHaveCount(2);
});

test("clipboard failure leaves the full long report available to download", async ({ page }) => {
  await page.addInitScript(() => Object.defineProperty(navigator, "clipboard", { value: undefined }));
  const longReport = { ...report, content: "- 模块说明\n".repeat(1000) + "报告末尾" };
  await openReports(page, [longReport]);
  const card = page.getByRole("article");
  await expect(card.getByRole("region")).toContainText("报告末尾");
  await card.getByRole("button", { name: "复制产物" }).click();
  await expect(card.getByRole("alert")).toContainText("无法访问剪贴板");
  await expectDownload(card, "代码_审查.md", longReport.content);
});
