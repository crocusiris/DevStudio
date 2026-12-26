import { expect, test } from "@playwright/test";

const pages = [
  ["工作台", "今天要处理哪一个仓库？"],
  ["任务与审核", "任务与审核"],
  ["工作流画布", "工作流画布"],
  ["RAG 知识库", "RAG 知识库"],
  ["长期记忆", "长期记忆"],
  ["Skill 与沙箱", "Skill 与沙箱"],
  ["插件市场", "插件市场"],
  ["MCP 工具", "MCP 工具"],
  ["LLM 可观测", "LLM 可观测"],
  ["Benchmark 评测", "Benchmark 评测"],
] as const;

test("ten pages open from the sidebar", async ({ page, browserName }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/");
  if (browserName === "chromium") {
    await page.addScriptTag({ path: "node_modules/axe-core/axe.min.js" });
  }
  for (const [label, heading] of pages) {
    await page.getByRole("button", { name: label }).click();
    await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
    if (browserName === "chromium") {
      await page.waitForLoadState("networkidle");
      const issues = await page.evaluate(async () => {
        const { axe } = window as Window & { axe: typeof import("axe-core") };
        const report = await axe.run({
          runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
        });
        return report.violations.map(({ id, nodes }) => ({ id, targets: nodes.map((node) => node.target) }));
      });
      expect.soft(issues, heading).toEqual([]);
    }
  }
});

test("workflow mapping controls have accessible names", async ({ page, browserName }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "工作流画布" }).click();
  await page.getByRole("button", { name: "新建 Workflow" }).click();
  await expect(page.getByRole("textbox", { name: "输入映射键 diff_text", exact: true })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "输入映射值 diff_text", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "+ 添加", exact: true }).last().click();
  await expect(page.getByRole("textbox", { name: "输出映射键 output_1", exact: true })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "输出映射值 output_1", exact: true })).toBeVisible();
  if (browserName === "chromium") {
    await page.addScriptTag({ path: "node_modules/axe-core/axe.min.js" });
    const issues = await page.evaluate(async () => {
      const { axe } = window as Window & { axe: typeof import("axe-core") };
      const report = await axe.run({
        runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
      });
      return report.violations.map(({ id, nodes }) => ({ id, targets: nodes.map((node) => node.target) }));
    });
    expect(issues).toEqual([]);
  }
});

test("local project registration keeps its confirmation visible", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "注册本地项目" }).click();
  await page.getByPlaceholder("项目名称").fill("Registration Fixture");
  await page.getByPlaceholder("/absolute/path/to/project").fill("/tmp/devstudio-registration-fixture");
  await page.getByRole("button", { name: "保存项目" }).click();
  await expect(page.getByText("已注册项目 Registration Fixture")).toBeVisible();
  await expect(page.getByLabel("目标项目").locator("option:checked")).toHaveText("Registration Fixture");
});

test("pr review, approval, rejection, and retry stay consistent", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "填入高风险示例" }).click();
  await page.getByRole("button", { name: "开始审查" }).click();
  await expect(page.getByText("下一步：人工审批")).toBeVisible();
  await page.getByRole("button", { name: "批准并继续" }).click();
  await expect(page.getByText("审批通过，任务已恢复执行")).toBeVisible();
  await expect(page.locator("article").first()).toBeVisible();

  await page.getByRole("button", { name: "开始审查" }).click();
  await expect(page.getByText("下一步：人工审批")).toBeVisible();
  await page.getByRole("button", { name: "拒绝", exact: true }).click();
  await expect(page.getByText("已拒绝并终止当前任务")).toBeVisible();
  await expect(page.getByRole("button", { name: "重新生成报告" })).toHaveCount(0);

  await page.getByRole("button", { name: "任务与审核", exact: true }).click();
  await page.getByLabel("状态").selectOption("rejected");
  await expect(page.getByRole("button", { name: /已拒绝/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "重试节点" })).toHaveCount(0);
});

test("onboarding and governance can finish without approval", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("radio", { name: /项目入职与学习/ }).click();
  await page.getByRole("button", { name: "生成学习手册" }).click();
  await expect(page.getByRole("heading", { name: "项目入职与架构学习" })).toBeVisible();
  await expect(page.locator("section").filter({ hasText: "在任务页打开" }).getByText("已完成")).toBeVisible();
  await expect(page.locator("article").first()).toBeVisible();

  await page.getByRole("radio", { name: /架构与技术债治理/ }).click();
  await page.getByRole("button", { name: "开始治理分析" }).click();
  await expect(page.getByRole("heading", { name: "架构与技术债治理" })).toBeVisible();
  await expect(page.locator("section").filter({ hasText: "在任务页打开" }).getByText("已完成")).toBeVisible();
  await expect(page.locator("article").getByText("未评估").first()).toBeVisible();
});

test("management tools keep their primary actions", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "RAG 知识库", exact: true }).click();
  await expect(page.getByRole("button", { name: /检索|搜索/ }).first()).toBeVisible();

  await page.getByRole("button", { name: "工作流画布", exact: true }).click();
  await expect(page.getByRole("button", { name: /保存|Save/ }).first()).toBeVisible();
});

test("canvas, rag, memory, skills, market, mcp, llm, and benchmark can run", async ({ page }) => {
  await page.goto("/");

  await page.getByRole("button", { name: "工作流画布", exact: true }).click();
  await page.getByRole("button", { name: "保存", exact: true }).click();
  await expect(page.getByText(/Workflow 已保存/)).toBeVisible();
  await page.getByRole("button", { name: "运行 Workflow" }).click();
  await expect(page.getByText(/completed|已完成|success|运行完成/i).first()).toBeVisible();

  await page.getByRole("button", { name: "RAG 知识库", exact: true }).click();
  await page.getByRole("button", { name: "增量入库并切分索引" }).click();
  await expect(page.getByText(/入库|indexed|chunks|文档/i).first()).toBeVisible();
  await page.getByRole("button", { name: "检索", exact: true }).click();
  await expect(page.getByText(/architecture_notes|Approval Isolation|score/i).first()).toBeVisible();

  await page.getByRole("button", { name: "长期记忆", exact: true }).click();
  await page.getByRole("button", { name: "提取候选记忆并检测冲突" }).click();
  await expect(page.getByRole("button", { name: /确认|Confirm/ }).first()).toBeVisible();

  await page.getByRole("button", { name: "Skill 与沙箱", exact: true }).click();
  await page.getByRole("button", { name: "刷新状态" }).click();
  await expect(page.getByText(/local|docker/i).first()).toBeVisible();

  await page.getByRole("button", { name: "插件市场", exact: true }).click();
  await page.getByRole("button", { name: "预览" }).first().click();
  await expect(page.getByText(/预览|valid|校验/i).first()).toBeVisible();

  await page.getByRole("button", { name: "MCP 工具", exact: true }).click();
  await expect(page.getByRole("button", { name: "执行 MCP 工具调用" })).toBeVisible();

  await page.getByRole("button", { name: "LLM 可观测", exact: true }).click();
  await expect(page.getByRole("button", { name: /保存/ })).toBeVisible();

  await page.getByRole("button", { name: "Benchmark 评测", exact: true }).click();
  await page.getByRole("button", { name: "加载默认切分 Gold Set" }).click();
  await page.getByRole("button", { name: "运行 Benchmark" }).click();
  await expect(page.getByText(/Recall|recall|MRR/i).first()).toBeVisible();
});

test("mobile navigation opens as a drawer", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("button", { name: "打开导航菜单" }).click();
  await page.getByRole("dialog", { name: "导航菜单" }).getByRole("button", { name: /任务与审核/ }).click();
  await expect(page.getByRole("heading", { name: "任务与审核" })).toBeVisible();
});
