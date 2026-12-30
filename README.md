<div align="center">
  <img src="web/public/devstudio.svg" alt="DevStudio 标志" width="112" height="112" />
  <h1>DevStudio</h1>
  <p><strong>面向本地代码仓库的多智能体开发工作台</strong></p>
  <p>
    <a href="https://github.com/crocusiris/DevStudio/actions/workflows/minimum.yml"><img src="https://img.shields.io/github/actions/workflow/status/crocusiris/DevStudio/minimum.yml?branch=main&amp;label=CI&amp;style=flat-square&amp;logo=github&amp;logoColor=white" alt="持续集成状态" /></a>
    <a href="pyproject.toml"><img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&amp;logo=python&amp;logoColor=white" alt="Python 3.11 及以上" /></a>
    <a href="web/package.json"><img src="https://img.shields.io/badge/React-18-087EA4?style=flat-square&amp;logo=react&amp;logoColor=white" alt="React 18" /></a>
    <a href="#系统架构"><img src="https://img.shields.io/badge/FastAPI-LangGraph-008479?style=flat-square&amp;logo=fastapi&amp;logoColor=white" alt="FastAPI 和 LangGraph" /></a>
    <a href="#模型接入"><img src="https://img.shields.io/badge/OpenAI-Anthropic-6747D9?style=flat-square" alt="兼容 OpenAI 和 Anthropic 接口" /></a>
  </p>
  <hr />
</div>

**合并 PR 前，查清影响范围和测试缺口。**

把一段 Diff 交给 DevStudio，它会追踪调用关系、检索团队规范，并在发现硬编码密钥等严重风险时暂停审查，等待人工审批。你也可以用同一个仓库为新成员生成学习手册，或找出值得优先重构的模块。默认在本地运行，无需模型密钥。

[快速开始](#快速开始) · [核心功能](#核心功能) · [多智能体协作](#多智能体协作) · [系统架构](#系统架构) · [使用示例](#使用示例) · [模型接入](#模型接入) · [文档](#文档)

## 核心功能

| 功&nbsp;能 | 可以做什么 | 详&nbsp;情 |
| --- | --- | --- |
| **PR 审查** | 粘贴 Diff 或比较分支，查看受影响的调用方、风险依据和补测建议。 | [审查示例](#审查高风险变更) |
| **项目入门** | 按学习目标和经验生成模块导览与分阶段计划，向项目陪练追问代码细节。 | [接口示例](#生成学习手册) |
| **架构治理** | 检查循环依赖和模块耦合，按优先级列出技术债和改进建议。 | [治理示例](#排查循环依赖) |
| **协作复核** | 实时查看角色分工、工具依据和复核意见，断线重连后继续跟踪进度。 | [协作示例](#多智能体协作) |
| **流程编排** | 在画布上配置条件分支、并行任务和人工审批，批准后从检查点继续。 | [执行机制](docs/workflow_runtime.md) |
| **项目知识** | 按权限检索代码与文档，查看引用来源，确认后将团队约定写入记忆。 | [知识管理](docs/rag_governance.md) |
| **模型路由** | 为各个智能体选择本地规则、OpenAI 或 Anthropic，设置备用模型和 A/B 实验。 | [接入指南](docs/model-routing.md) |
| **工具扩展** | 接入 MCP 工具、导入 `SKILL.md` 或安装插件，分别授权手动测试和工作流调用。 | [插件开发](docs/plugin_contributing.md) |
| **效果评测** | 比较检索命中率，查看报告收录的意见数、复核次数和工具调用次数。 | [评测接口](docs/API_SPEC.md#10-benchmark-suite) |

## 多智能体协作

**如果一段改动把密钥写进了代码，哪些调用方会受影响？**

在工作台运行[高风险示例](#审查高风险变更)，可以看到智能体如何一起回答这个问题。

1. **分工**　任务规划根据审查目标安排角色和顺序。有团队规范时，可以先检索约定，再交给代码审查角色核对。
2. **取证**　代码审查角色标出风险，变更影响工具列出潜在调用方和测试缺口。后续角色会收到上游意见和工具依据。
3. **复核**　流程监督提出质疑，指定一个角色补查一次。仍有分歧或触发强制审批时，任务暂停，等人工确认后再生成报告。

![高风险示例的协作记录，展示任务分派、变更影响、监督质疑和第二轮复核意见](docs/assets/agent-collaboration.png)

项目入职和架构治理也支持这套协作流程。默认使用本地规则。要让模型安排分工和决定是否补查，可在 **模型设置 → 模型路由** 中为 **任务规划** 和 **流程监督** 分别选择模型。详见[角色分工、工具权限和实时事件接口](docs/agent-collaboration.md)。

## 系统架构

<p align="center">
  <img src="docs/assets/architecture.svg" width="900" alt="工作台和外部应用通过 FastAPI 提交任务，LangGraph 编排工作流，Harness 管理审批与恢复，底层共用模型、知识库、工具和存储。" />
</p>

工作台和脚本使用同一套 [HTTP 接口](docs/API_SPEC.md)。LangGraph 负责编排内置任务和画布上定义的工作流。Harness 记录每一步的事件、审批决定和产物，客户端可通过 SSE 实时查看进度。默认使用 SQLite，向量检索可选用 pgvector。详见[架构说明](docs/architecture.md)。

## 快速开始

默认使用本地规则和 SQLite，**无需模型密钥或 Docker**。准备好 [uv](https://docs.astral.sh/uv/)、[Node.js](https://nodejs.org/) 22.12+ 和 npm。后端支持 Python 3.11 及以上版本，以下命令使用 3.12。

### 安装依赖并构建工作台

```bash
git clone https://github.com/crocusiris/DevStudio.git
cd DevStudio
uv venv --python 3.12
uv pip install -r pyproject.toml --extra dev
npm --prefix web ci
npm --prefix web run build
```

### 启动服务

```bash
uv run --no-sync python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

打开 [http://127.0.0.1:8000](http://127.0.0.1:8000)。首次从源码启动时，DevStudio 会自动注册自己的仓库，可以直接试用下面的示例。要换成自己的仓库，点击 **注册本地项目**，填写后端所在机器上的项目路径。

## 使用示例

### 审查高风险变更

1. 在工作台选择 **PR 变更风险审查**，点击 **填入高风险示例**。原本从环境变量读取的密钥被直接写进了代码。
2. 点击 **开始审查**。在 [智能体协作](docs/agent-collaboration.md) 面板查看分工、调用方和复核意见。硬编码密钥会触发严重风险规则，即使未勾选人工审批，任务也会暂停。
3. 在 **任务与审核** 查看触发审批的原因。选择 **批准并恢复** 生成报告，或选择 **拒绝** 结束任务。审批只控制这次分析，不会合并分支。
4. 在 **报告与产物** 阅读、复制或下载报告。**正文** 保留原始 Markdown、JSON 或纯文本，切到 **JSON** 可导出含元数据的完整产物。

![DevStudio 工作台中的高风险示例，展示变更行、文件路径和近期任务](docs/assets/workbench.png)

要审查自己的改动，可用 **分支对比** 比较两个本地分支或提交，底层执行 `git diff base...target`。未提交的改动可以直接粘贴，或通过 **导入文件** 载入 `.diff`、`.patch` 文件。

### 查找历史任务

工作台显示当前项目最近 6 条任务。点击 **查看全部** 会沿用该项目，从侧栏进入 **任务与审核** 可跨项目查找。支持按标题、任务 ID 或发起人搜索，再按项目、状态和工作流筛选，每页 20 条。

待审批区列出最近 4 条审批。点击条目可直接定位任务，点击 **查看全部待审批** 可逐页处理。任务获批并移出队列后，选择 **查看更新后的任务** 即可查看最新进展和报告。

### 生成学习手册

在 **项目入职与学习** 中填写学习目标，选择经验阶段，点击 **生成学习手册**。也可以在另一个终端用同一套接口发起任务。

```bash
curl -fsS http://127.0.0.1:8000/api/tasks \
  -H 'Content-Type: application/json' \
  -d '{
    "workflow_type": "onboarding",
    "learning_goal": "弄清一次代码审查从提交 Diff 到生成报告会经过哪些模块"
  }'
```

返回的 `id` 是任务编号。任务完成后，`status` 为 `completed`，`artifacts[0].content` 是 Markdown 格式的学习手册。用 `GET /api/tasks/{id}` 可再次查看报告和执行记录。

### 排查循环依赖

选择 **架构与技术债治理**，在 **关注点** 中填入 `循环依赖, 模块耦合`，点击 **开始治理分析**。报告会列出循环依赖数和按优先级排列的治理建议。要定位具体的依赖路径，可从 `GET /api/tasks/{id}` 返回的 `state.analysis.dependency_graph.cycles` 查看每个环涉及的模块。

## 模型接入

DevStudio 支持 **OpenAI Chat Completions** 和 **Anthropic Messages** 两种非流式文本接口，可连接官方服务或兼容网关。使用 Moonshot 等兼容 Chat Completions 的服务时，选择 OpenAI 格式。

在仓库根目录的 `.env` 中填写需要的连接。只用一种协议时，保留对应的两行即可。密钥只填在后端，使用网关时替换对应的服务地址。

```dotenv
DEVSTUDIO_OPENAI_BASE_URL=https://api.openai.com/v1
DEVSTUDIO_OPENAI_API_KEY=

DEVSTUDIO_ANTHROPIC_BASE_URL=https://api.anthropic.com/v1
DEVSTUDIO_ANTHROPIC_API_KEY=
```

重启后端，进入 **模型设置 → 模型路由**。选中 **代码审查**（`reviewer`），选择协议并填入服务商提供的模型 ID，点击 **测试连接**，成功后 **保存路由**。下次审查后，可在 **调用记录** 核对实际使用的模型和回退原因。

> 测试连接只发送固定短消息。实际任务可能将 Diff、代码片段和检索到的文档发送给所选服务，请先确认项目允许共享这些内容。

<details>
<summary>查看模型设置界面与跨协议回退示例</summary>

![按智能体配置协议、主模型、回退模型和分流实验](docs/assets/model-routing.png)

例如，主模型选择 Anthropic，在 **回退模型** 中填写 `openai:模型ID`。将 `模型ID` 换成备用模型的真实 ID。两个服务都不可用时，系统会尝试本地规则。

已有路由保存在数据库中，修改 `DEVSTUDIO_LLM_DEFAULT_MODEL` 不会覆盖它们。单连接配置、旧版迁移和常见问题见[模型接入与迁移](docs/model-routing.md)及[环境变量模板](.env.example)。

</details>

## 开发与验证

后端运行时，另开终端执行 `npm --prefix web run dev`，打开 [前端开发页](http://localhost:5173) 即可使用热更新。修改前端后，重新运行 `npm --prefix web run build` 更新后端提供的静态页面。

```bash
uv run --no-sync python -m pytest -q
npm --prefix web run build
cd web
npx playwright install chromium
DEVSTUDIO_PYTHON="$PWD/../.venv/bin/python" npm run test:e2e
```

<details>
<summary>构建并验证 Python 发行包</summary>

在仓库根目录执行以下命令。构建时需要 Node.js。发行包已包含工作台、内置插件、分词表、评测集和 MCP 示例服务。

```bash
set -e
uv build
for artifact in dist/*.whl dist/*.tar.gz; do
  uv run --isolated --no-project --with "$artifact" python -I scripts/check_installed.py
done
```

安装后，在要注册的可写项目目录运行 `python -I -m uvicorn app.main:app --host 127.0.0.1`。数据库默认位于 `./data/devstudio.db`，可用 `DEVSTUDIO_DB_PATH` 指定绝对路径。升级前请备份数据库。

</details>

## 文档

| 主&nbsp;题 | 相关文档 |
| --- | --- |
| 系统设计 | [架构概览](docs/architecture.md) · [模块契约](docs/CONTRACTS.md) · [界面设计](DESIGN.md) |
| 任务与集成 | [智能体协作](docs/agent-collaboration.md) · [HTTP 与 SSE 接口](docs/API_SPEC.md) · [工作流、审批与恢复](docs/workflow_runtime.md) |
| 模型与知识库 | [模型接入与迁移](docs/model-routing.md) · [环境变量](.env.example) · [检索、记忆与评测](docs/rag_governance.md) |
| 扩展开发 | [插件开发](docs/plugin_contributing.md) · [发布示例](docs/plugin_publishing_example/README.md) · [技能沙箱](docs/skill_sandbox.md) |

欢迎在 [GitHub Issues](https://github.com/crocusiris/DevStudio/issues) 反馈问题或提出建议。报告问题时请附上复现步骤和脱敏后的日志。
