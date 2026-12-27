# 模型接入与迁移

DevStudio 默认使用 `local-heuristic-v1`，在本地运行规则和模板。远程调用可能包含 Diff、代码片段和检索到的文档。启用前确认这些内容可以交给所选服务处理。工作台按本地可信环境设计，请只在受信任的网络中开放。

## 只使用一个服务

在后端启动目录的 `.env` 中选择下列一组，填写密钥和模型 ID 后重启。未设置 `DEVSTUDIO_LLM_PROVIDER` 时采用 `openai`，旧版 `DEV_AGENT_*` 环境变量仍可使用。同名的 `DEVSTUDIO_*` 设置优先。

**OpenAI Chat Completions**

```dotenv
DEVSTUDIO_LLM_PROVIDER=openai
DEVSTUDIO_LLM_BASE_URL=https://api.openai.com/v1
DEVSTUDIO_LLM_API_KEY=
DEVSTUDIO_LLM_DEFAULT_MODEL=<模型ID>
```

使用 Moonshot 的旧部署可以继续保留 `https://api.moonshot.cn/v1` 和原有模型。只有 OpenAI 格式下的 `kimi-k2.6` 会使用原有的即时模式参数。

**Anthropic Messages**

```dotenv
DEVSTUDIO_LLM_PROVIDER=anthropic
DEVSTUDIO_LLM_BASE_URL=https://api.anthropic.com/v1
DEVSTUDIO_LLM_API_KEY=
DEVSTUDIO_LLM_DEFAULT_MODEL=<模型ID>
DEVSTUDIO_ANTHROPIC_VERSION=2023-06-01
```

切换单连接时一并检查协议、地址、密钥和模型 ID。未填地址时会选用对应官方地址。兼容网关请填写带版本的服务前缀，例如 `https://gateway.example.com/tenant/v1`。只填域名时自动补 `/v1`。如果旧网关从根路径提供服务，请直接填写完整端点，例如 `https://gateway.example.com/chat/completions`。请勿把密钥放进 URL。

| 协议 | 请求 | 文本提取 |
| --- | --- | --- |
| [OpenAI](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) | `POST /chat/completions`，Bearer 鉴权，指令随消息发送 | `choices[0].message.content` |
| [Anthropic](https://platform.claude.com/docs/en/api/messages/create) | `POST /messages`，`x-api-key`、`anthropic-version`，顶层 `system` 和 `max_tokens` | 按顺序拼接 `content` 中的 `text` 块，跳过思考和工具块 |

当前接入范围是非流式文本生成。Anthropic 请求省略采样参数以兼容不同[接口版本](https://platform.claude.com/docs/en/api/versioning)。向量服务独立使用 `DEVSTUDIO_EMBEDDING_*`，未配置时使用本地哈希向量。

## 同时使用两种协议

```dotenv
DEVSTUDIO_OPENAI_API_KEY=
DEVSTUDIO_OPENAI_BASE_URL=https://api.openai.com/v1
DEVSTUDIO_ANTHROPIC_API_KEY=
DEVSTUDIO_ANTHROPIC_BASE_URL=https://api.anthropic.com/v1
DEVSTUDIO_LLM_PROVIDER=openai
DEVSTUDIO_LLM_DEFAULT_MODEL=local-heuristic-v1
DEVSTUDIO_LLM_FALLBACK_MODEL=local-heuristic-v1
```

- **连接选择**　每种协议的独立地址与密钥成组生效。只要其中一项已填写，这个协议就不会再读取单连接的地址或密钥。单连接只对默认协议生效。这样可避免把旧密钥发送给新网关。
- **主模型**　在「模型设置 → 模型路由」选择 Agent 和协议，填写原始模型 ID。保存后从该 Agent 的下一次调用生效。勾选「跟随后端默认协议」会保存不带前缀的 ID。
- **回退与实验**　回退模型按顺序用逗号分隔，B 组模型填一个 ID。写成 `openai:模型ID` 或 `anthropic:模型ID` 可固定协议，前缀不会发给上游。无前缀的远程 ID 使用 `DEVSTUDIO_LLM_PROVIDER`。本地模型直接填 `local-heuristic-v1`。如果所有远程请求均失败，系统最终会尝试本地规则。
- **确认是否接通**　「已配置密钥」只表示后端读取到了密钥。点击「测试连接」会发送一条固定短消息，可能产生少量费用。真实任务请到「调用记录」查看实际模型，展开「回退」可见请求模型和失败原因。

## 从已初始化的数据库切换

已有 Agent 的主模型、回退链和 A/B 配置保存在 SQLite。更改默认协议会影响没有前缀的远程模型；更改默认模型不会覆盖已保存的路由。如果已有 Kimi 记录，切换服务后也需要为相应 Agent 更新模型 ID。

也可以用脚本只替换仍保持出厂配置的本地主模型。先将 `DEVSTUDIO_LLM_DEFAULT_MODEL` 改为期望的目标，运行预览，核对数据库与匹配清单。停止服务并完成备份后再应用。

```bash
uv run --no-sync python scripts/sync_default_model.py
uv run --no-sync python scripts/sync_default_model.py --apply
```

脚本不会重写已有的回退链或自定义配置。重启后在界面核对路由。

## 排查连接

| 现象 | 先检查 |
| --- | --- |
| 提示缺少密钥 | 协议对应的环境变量是否已填写，是否意外设置了独立地址并覆盖了单连接 |
| HTTP 401 或 403 | 密钥与网关是否匹配，当前账号是否可用该模型 |
| HTTP 404 或 400 | 网关前缀、协议、模型 ID 和服务端接受的请求参数 |
| 超时 | 服务与代理是否可达，长报告可将 `DEVSTUDIO_LLM_TIMEOUT_SECONDS` 提高到 `120` |
| 任务完成但结果是本地分析 | 检查该 Agent 的已保存主模型和调用记录中的回退原因 |
