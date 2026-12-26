

# DevStudio 中文说明

DevStudio 是一个面向**软件项目理解与研发治理**的开源多 Agent 工作台。它帮助研发团队更快看懂陌生系统、在代码合并前发现变更风险，并持续治理架构漂移与技术债。

产品围绕三个实际业务工作流展开：

- **PR 变更风险审查**：分析 Pull Request 的影响范围、调用链风险和测试缺口，辅助审核并生成可审计的决策报告。
- **项目入职与架构学习**：把陌生仓库转化为架构导览、模块说明、学习计划和交互式项目陪练，帮助新人更快进入项目。
- **架构与技术债治理**：定期发现模块耦合、依赖风险、架构漂移和规范偏离，形成可执行的治理建议。

三个场景共享同一套项目上下文和治理能力，因此审核结论、架构决策和团队规范可以持续复用，而不是散落在不同的对话中。

它不是代码编写 IDE，核心目标是让研发过程更容易理解、审计、评估和持续改进。

## 项目亮点

- **多 Agent 协作而非单次 Prompt**：通过 LangGraph 编排 Planner、项目分析、代码审查、RAG、监督和报告节点。
- **Harness Runtime 运行时治理**：统一任务上下文、事件时间线、产物、策略、人工审核、持久化与恢复执行。
- **真正可执行的可视化 Workflow**：前端拖拽画布会编译成 LangGraph 工作流执行，而不只是展示图。
- **LLM 可观测与可治理**：可查看 Prompt 版本、调用 Trace、token/cost、fallback、A/B Test，以及按 Agent 配置模型。
- **安全可治理的 Skill 插件体系**：Skill 有契约校验、权限分级、严格审批、版本快照、依赖检测、测试用例和执行日志。
- **插件市场与外部兼容**：支持内置包、本地路径、URL、GitHub 风格来源，以及外部 `SKILL.md` 自动转换。
- **Docker 代码型 Skill 沙箱**：第三方代码可以在禁网、只读、限时限资源的临时容器中运行。
- **受控长期记忆**：对话先经 LLM/规则提取为候选记忆，再通过质量评分、冲突检测、人工确认、生命周期策略和 scope 权限边界沉淀到 RAG。
- **遗忘衰减而非无限累积**：稳定规则长期保留；普通偏好进入 90 天复核，到期后标记为 `expired` 并退出检索，但保留审计记录，可由用户刷新、更新或删除，避免陈旧偏好和过时决策持续干扰 Agent。
- **RAG 治理与可评测**：知识库支持增量索引、文档版本化、ACL 权限过滤、BM25/向量混合检索、可选 LLM Rerank 和 Chunk Gold Set。
- **简洁灵动的响应式工作台**：浅色侧栏和白色工作区，主色为蓝色。首页先选项目和任务，再输入并运行；最近任务列在下方。任务页先给出结论和下一步操作，事件记录按需展开。提供 Ctrl / Command + K 快速导航和移动端菜单，并尊重系统的减少动态效果设置。

## 构建和验证安装包

在源码根目录使用 Python 3.11 及以上版本、uv、Node.js（推荐 22.12 及以上版本）和 npm 执行 `uv build`。构建过程在临时目录使用 `web/package-lock.json` 安装前端依赖并编译页面。生成的 wheel 和 sdist 都包含页面、内置资源包、默认 Gold Set 和 MCP 示例服务。安装这两种发行包时无需 Node.js。包内的 cl100k_base 分词表在加载时校验 SHA-256，安装好依赖后可以在空缓存、无网络环境下使用本地模型启动。

在独立虚拟环境中分别验证两种产物，示例适用于 Linux 和 macOS。

```bash
set -e
uv build
for artifact in dist/*.whl dist/*.tar.gz; do
    uv run --isolated --no-project --with "$artifact" python -I scripts/check_installed.py
done
```

安装后，从要注册的可写项目目录运行 `python -I -m uvicorn app.main:app --host 127.0.0.1`，访问 `http://127.0.0.1:8000/`。首次启动会把当前目录注册为工作区，默认数据库位于 `./data/devstudio.db`，可通过 `DEVSTUDIO_DB_PATH` 指定绝对路径。源码和可编辑安装仍以仓库根目录为工作区，前端开发沿用 `web/` 下的 npm 命令。

## 接入 Moonshot

在项目根目录的本机 `.env` 中设置 `DEVSTUDIO_LLM_BASE_URL=https://api.moonshot.cn/v1`、`DEVSTUDIO_LLM_DEFAULT_MODEL=kimi-k2.6` 和 `DEVSTUDIO_LLM_API_KEY`。长报告可设置 `DEVSTUDIO_LLM_TIMEOUT_SECONDS=120`。语义向量服务使用独立的 `DEVSTUDIO_EMBEDDING_*` 配置。请勿将密钥写入模板、前端或版本库。

已有 SQLite 数据库会保留各 Agent 的模型选择。启用项目虚拟环境，在根目录运行 `python scripts/sync_default_model.py` 预览仍符合出厂设置的条目。备份数据库、确认清单后运行 `python scripts/sync_default_model.py --apply`，再重启服务。已改过模型、提示词标识、采样参数或回退配置的条目不会被覆盖。

运行任务后，在调用记录中检查 `model` 和 `fallback_used`，确认线上模型是否实际完成请求。

## 业务工作流

DevStudio 的目标不是只生成一次性的项目摘要，而是把项目理解转化为可以重复执行、审核和追踪的研发动作。

| 工作流 | 输入 | 输出 | 业务价值 |
| --- | --- | --- | --- |
| PR 变更风险审查 | 仓库、分支或 Pull Request Diff | 影响范围、调用链风险、问题发现、测试缺口和审核结论 | 在合并前发现回归风险，为审核者提供可追溯的证据。 |
| 项目入职与架构学习 | 项目仓库和开发者学习目标 | 架构导览、模块手册、学习计划和追问陪练 | 缩短新人熟悉项目的时间，减少重复讲解成本。 |
| 架构与技术债治理 | 项目快照、团队规范和历史报告 | 架构漂移、依赖风险、技术债优先级和治理动作 | 让架构质量可见，并支持持续改进而不是问题爆发后再处理。 |

三个工作流共用项目上下文、受控 RAG、长期记忆、Skill、MCP 工具和人工审核。团队可以先启用一个场景，再逐步扩展到其他研发治理流程。


## 核心能力

| 模块 | 能力 |
| --- | --- |
| 项目分析 | 扫描目录、识别技术栈、归纳模块职责、风险和治理建议。 |
| 代码审查 | 结合规则、调用链与 LLM 语义审查，输出问题和测试建议。 |
| RAG 知识加工 | 受治理的项目知识库，支持增量索引、文档版本化、文档级 ACL、BM25/向量混合检索、可选 LLM Rerank；默认 SQLite，可扩展 pgvector。 |
| 长期记忆 | LLM/规则候选提取、确认入库、冲突替换、质量评分、90 天复核、过期审计与用户/项目/团队隔离。 |
| 学习陪练 | 基于项目上下文生成学习计划和追问。 |
| 多 Agent 协作 | Planner、Analyzer、Reviewer、RAG、Supervisor、Reporter 组成协作图。 |
| Workflow | 拖拽、连线、配置、校验、保存并执行 Workflow JSON。 |
| 人工审核 | 支持节点级通过/拒绝、checkpoint/resume、重试与恢复事件展示。 |
| MCP | 支持 Server 配置、工具发现、启停、审批、测试调用和日志追踪。 |
| Benchmark | 覆盖 LLM、RAG、Workflow、MCP、多 Agent 协作的指标评估，RAG 支持 Chunk Gold Set、Recall@K、Precision@K 和 MRR。 |

## RAG 治理与评测

RAG 不再只是“切片后能检索”，而是按项目知识库治理的方式设计：

| 能力 | 说明 |
| --- | --- |
| 增量索引 | 基于文档内容 hash 判断变化，未变化文件跳过，变化文件生成新版本。 |
| 文档版本化 | 默认只检索当前版本，旧版本保留 `valid_to`，便于追溯。 |
| 混合检索 | SQLite 按访问权限与版本筛选，再用 RRF 融合 BM25 和向量检索结果。pgvector 也支持混合检索。 |
| 代码检索 | 召回扩展候选后按路径、驼峰标识符、缩写和类方法匹配重排。优先展示不同文件的片段，同一文件的其余片段可补齐结果。该步骤无需模型调用或重建向量索引，原始 RRF 分数保留以便诊断。 |
| 可选 Rerank | 设置 `DEVSTUDIO_RAG_RERANKER=llm` 后启用 LLM Reranker，失败时保留本地代码重排顺序。 |
| 文档级 ACL | 支持按 principal 限制文档可见性，查询和文档列表都会按 actor 过滤。 |
| Chunk Gold Set | Benchmark 可维护期望 chunk，计算 Chunk Hit、Recall@K、Precision@K 和 MRR。 |
| Gold Set UI | Benchmark 页面支持新增、删除、加载 Gold Set，并直接用于 RAG Benchmark。 |

### 文档切分

RAG 入库采用按类型切分，并用 `tiktoken`（`cl100k_base`）统一限制 token 数和设置 overlap：Markdown 保留标题路径；Python 按 AST 类/方法边界切分；Java、TypeScript/TSX 按声明边界切分；其他文本递归兜底。child 块关联 parent 上下文；非代码文本以本地 token-hash 句间相似度启发式标记语义边界。切片元数据存于 `rag_chunk.metadata_json`，向量存于 PostgreSQL/pgvector 的 `rag_chunk.embedding vector(n)`。未配置可用 embedding API 时使用本地 hash fallback。

切分 Gold Set 位于 `tests/data/rag_chunking_gold.json`，覆盖 Markdown、Java、Python 和部署文本，当前 Recall@3 为 1.00。真实 PostgreSQL 集成测试命令：`$env:DEVSTUDIO_TEST_PGVECTOR='1'; .\.venv\Scripts\python.exe -m pytest tests\test_rag_postgres_integration.py -q`。测试使用随机 collection 并在结束时清理。最近验证：集成测试通过，全量测试 14 项通过。

这让知识库从“能查”升级为“可版本化、可授权、可评测、可持续优化”。

## Skill 插件体系

Skill 是可复用能力，例如代码审查、RAG 加工、学习陪练、安全扫描或 Workflow 执行。它可以在 Skills 页面单独测试，也可以加入可视化 Workflow。

已实现的治理能力：

- **契约校验**：安装和预览时校验 `input_schema`、`output_schema`、`permissions`、`execution_type`，避免格式错误的包进入运行时。
- **权限风险分级**：使用 `safe`、`project-read`、`llm`、`workflow-write`、`network`、`filesystem` 标识访问能力和风险级别。
- **严格审批**：审批键为 `skill_code + agent_code`。手动测试和工作流执行分别审批，互不放行。
- **版本与回滚**：安装升级会保留版本快照，可对比和回滚。
- **依赖声明**：Skill 可声明依赖的 MCP 工具、RAG collection、Prompt 版本和 LLM 模型，运行前会检查缺失项。
- **测试用例**：插件包可携带测试用例，安装后可一键运行并记录结果。
- **可信来源**：记录来源 URL、作者、manifest SHA-256 签名校验、安装次数和本地校验状态。
- **Workflow 输入输出映射**：前序节点输出可映射到 Skill 节点输入，让 Skill 参与复杂工作流。

### Prompt Skill 与代码型 Skill

如果外部来源没有 `plugin.json`，但包含 `SKILL.md`，系统会将其识别为 **Prompt Skill**：只读取其中的指令文本并交给 LLM，不执行第三方代码。

**代码型 Skill** 则带有可执行入口，例如 Python 文件。它能力更强，但必须通过权限审批和沙箱限制后执行。

### Docker 沙箱

当 `.env` 中设置 `DEVSTUDIO_SKILL_SANDBOX=docker` 后，代码型 Skill 会在临时 Docker 容器中执行，并使用以下限制：

- 禁止网络访问。
- 容器根文件系统只读，Skill 包只读挂载。
- 限制内存、CPU、进程数和执行超时。
- 移除 Linux capabilities，禁止提升权限。
- 执行结束自动删除容器，同时保留调用结果和失败日志。

Docker 沙箱是隔离层，不代表插件天然可信。安装前仍应检查来源、manifest、权限和代码内容。

## 插件市场

Marketplace 支持安装和管理 `skill_pack`、`rag_pack`、`mcp_pack`、`prompt_pack`、`workflow_pack`、`benchmark_pack` 等资源包。

支持的来源：内置资源包、本地目录或 `plugin.json`、URL/GitHub 风格地址，以及外部 `SKILL.md`。安装后可查看已安装资源、来源与信任信息、Skill 列表、权限审批、测试调用、添加到 Workflow 和卸载状态。

### 审批如何隔离

```text
审批键 = skill_code + agent_code
```

| Agent code | 使用场景 |
| --- | --- |
| `skill_console` | 在 Skills 页面手动点击测试调用。 |
| `workflow_runner` | 在可视化 Workflow 中自动执行。 |

因此，批准 `skill_console` 不等于批准 `workflow_runner`。Skill 必须在实际运行身份下单独获得批准。

```

## 项目结构

```text
DevStudio/
  app/
    agents/              # 项目分析、代码审查、RAG、学习、报告逻辑
    api/                 # FastAPI 路由
    graphs/              # LangGraph 图与 Workflow 编译器
    harness/             # 上下文、事件、策略、产物、审核/恢复运行时
    marketplace/         # 资源包预览、安装、可信信息、SKILL.md 兼容层
    persistence/         # 任务、治理、RAG、Trace 持久化
    providers/           # LLM、MCP、RAG Provider
    skills/              # Registry、契约、版本、依赖、沙箱运行时
  web/                   # React 工作台
  scripts/               # MCP 启动和测试脚本
  docs/                  # 设计和实现说明
```

## 后续计划

已具备、不必再当作缺口的能力：沙箱状态与自检、插件发布示例、后端集成测试、画布分支与输入映射。

本轮之后仍待排期：

- 分支比较的独立界面。
- 跨快照的架构漂移对比。
- 入职报告与陪练问答的联动。
- 任务启动改为真正异步，并支持可续传的事件流。当前 `POST /api/tasks` 同步返回，界面区分执行中和事后事件回放。
- 持续集成与发布验证。

