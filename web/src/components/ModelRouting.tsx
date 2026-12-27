import { useState } from "react";
import { Check, CircleHelp, Cpu, Loader2, PlugZap, Save } from "lucide-react";
import { api } from "../api/client";
import type { LlmAgentConfig, LlmProtocol, LlmProviders } from "../types/api";

const agents: Record<string, string> = {
  planner: "任务规划", analyzer: "项目分析", coach: "学习陪练", memory: "记忆提取", rag: "知识检索",
  reporter: "报告生成", reranker: "检索重排", reviewer: "代码审查", skill_runner: "技能执行", supervisor: "流程监督",
};
const protocols = {
  local: "本地分析",
  openai: "OpenAI",
  anthropic: "Anthropic",
} as const;
type Route = keyof typeof protocols;

function parseRoute(model: string, defaultProvider: LlmProtocol) {
  if (model.startsWith("local-heuristic")) return { protocol: "local" as const, model, explicit: false };
  for (const protocol of ["openai", "anthropic"] as const) {
    if (model.startsWith(protocol + ":")) return { protocol, model: model.slice(protocol.length + 1), explicit: true };
  }
  return { protocol: defaultProvider, model, explicit: false };
}

interface RouteProps {
  configs: LlmAgentConfig[];
  providers: LlmProviders;
  onSaved: (config: LlmAgentConfig) => void;
}

export function ModelRouting({ configs, providers, onSaved }: RouteProps) {
  const [agent, setAgent] = useState("reviewer");
  const current = configs.find(c => c.agent_code === agent) ?? configs[0];
  if (!current) return <p>暂无 Agent 配置。</p>;
  return (
    <div className="grid items-start gap-5 lg:grid-cols-[238px_1fr]">
      <section className="surface-card hidden p-2.5 lg:block">
        <h2 className="mb-2 flex items-center gap-2 border-b border-zinc-100 px-2.5 pb-3 pt-1.5 text-sm font-semibold">
          <Cpu size={16} className="text-brand-600"/>选择 Agent
        </h2>
        {configs.map(c => (
          <button key={c.agent_code} type="button" onClick={() => setAgent(c.agent_code)} aria-pressed={current === c}
            className="flex w-full items-center justify-between gap-2 rounded-lg px-3 py-3 text-[13px] text-zinc-700 hover:bg-zinc-50 aria-pressed:bg-brand-50 aria-pressed:font-semibold aria-pressed:text-brand-700">
            {agents[c.agent_code] ?? c.agent_code}
            <span className="truncate text-xs font-normal">{c.agent_code}</span>
          </button>
        ))}
      </section>
      <label className="text-sm lg:hidden">选择 Agent
        <select className="input-field mt-1.5" value={current.agent_code} onChange={e => setAgent(e.target.value)}>
          {configs.map(c => <option key={c.agent_code} value={c.agent_code}>{agents[c.agent_code]} · {c.agent_code}</option>)}
        </select>
      </label>
      <RouteEditor key={current.agent_code} config={current} providers={providers} onSaved={onSaved}/>
    </div>
  );
}

function RouteEditor({ config, providers, onSaved }: Omit<RouteProps, "configs"> & { config: LlmAgentConfig }) {
  const saved = parseRoute(config.primary_model, providers.default_provider);
  const [protocol, setProtocol] = useState<Route>(saved.protocol);
  const [model, setModel] = useState(saved.model);
  const [followDefault, setFollowDefault] = useState(!saved.explicit && saved.protocol !== "local");
  const [fallbacks, setFallbacks] = useState(config.fallback_models.join(", "));
  const [ab, setAb] = useState(config.ab_enabled);
  const [variant, setVariant] = useState(config.ab_variant_model);
  const [ratio, setRatio] = useState(config.ab_traffic_ratio);
  const [pending, setPending] = useState<"save" | "test" | null>(null);
  const [message, setMessage] = useState<{ error: boolean; text: string } | null>(null);
  const local = protocol === "local";
  const route = local || followDefault ? model.trim() : protocol + ":" + model.trim();
  const valid = model.trim() && (local || !/^(local-heuristic|openai:|anthropic:)/.test(model.trim()));

  const chooseProtocol = (value: Route) => {
    setProtocol(value);
    setModel(value === saved.protocol ? saved.model : value === "local" ? "local-heuristic-v1" : "");
    setFollowDefault(value === saved.protocol && !saved.explicit && value !== "local");
    setMessage(null);
  };

  const submit = async (action: "save" | "test") => {
    if (!valid || pending) return;
    setPending(action);
    setMessage(null);
    try {
      if (action === "test") {
        const result = await api.testLlmModel(route);
        setMessage({ error: false, text: `${result.model} 测试成功 · ${result.latency_ms} ms，未使用回退模型。` });
      } else {
        const result = await api.updateLlmConfig(config.agent_code, {
          primary_model: route,
          fallback_models: fallbacks.split(/[,，]/).map(s => s.trim()).filter(Boolean),
          temperature: config.temperature,
          max_tokens: config.max_tokens,
          prompt_code: config.prompt_code,
          ab_enabled: ab,
          ab_variant_model: variant.trim(),
          ab_traffic_ratio: ratio,
        });
        onSaved(result);
        setMessage({ error: false, text: `已保存 ${config.agent_code} 的模型路由，下次调用生效。` });
      }
    } catch (e) {
      setMessage({ error: true, text: e instanceof Error ? e.message : "操作失败" });
    } finally {
      setPending(null);
    }
  };

  return (
    <form className="surface-card p-5 sm:p-6" onSubmit={e => { e.preventDefault(); void submit("save"); }}
      onChange={() => setMessage(null)}>
      <fieldset disabled={!!pending} className="min-w-0 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold">{agents[config.agent_code] ?? config.agent_code}<span className="ml-2 font-mono text-xs font-normal text-zinc-500">{config.agent_code}</span></h2>
          <span className="break-all text-xs text-zinc-500">当前模型 · {config.primary_model}</span>
        </div>
        <div role="radiogroup" aria-label="接口格式" className="grid gap-2 sm:grid-cols-3">
          {(Object.keys(protocols) as Route[]).map(key => {
            const provider = key === "local" ? null : providers.providers[key];
            return (
              <label key={key} className="min-w-0 cursor-pointer rounded-xl border border-zinc-200 p-3 hover:border-brand-300 has-[:focus-visible]:ring-2 has-[:checked]:border-brand-500 has-[:checked]:bg-brand-50">
                <input type="radio" name="protocol" className="sr-only" checked={protocol === key} onChange={() => chooseProtocol(key)}/>
                <span className="flex items-center justify-between gap-1 text-sm font-semibold">
                  {protocols[key]}
                  {protocol === key && <Check size={16} className="text-brand-600"/>}
                </span>
                <span className="mt-1 block truncate text-xs text-zinc-500">{provider ? provider.host || "请检查服务地址" : "离线规则引擎"}</span>
                <span className={`mt-2 block text-xs ${provider && !provider.key_configured ? "text-zinc-500" : "text-emerald-700"}`}>
                  {provider ? provider.key_configured ? "已配置密钥" : "未配置密钥" : "无需密钥"}
                </span>
              </label>
            );
          })}
        </div>
        <div>
          <div className="flex flex-wrap items-end gap-2">
            <label className="min-w-40 flex-1 text-sm font-medium">主模型
              {local ?
                <select className="input-field mt-1.5 font-mono text-[13px]" value={model} onChange={e => setModel(e.target.value)}>
                  {Array.from(new Set(["local-heuristic-v1", "local-heuristic-v2", saved.model])).filter(m => m.startsWith("local-heuristic")).map(m => <option key={m}>{m}</option>)}
                </select> :
                <input className="input-field mt-1.5 font-mono text-[13px]" placeholder="输入服务商提供的模型 ID" value={model} required onChange={e => setModel(e.target.value)}/>}
            </label>
            <button type="button" disabled={!valid} className="btn-secondary h-[38px]" onClick={() => void submit("test")}>
              {pending === "test" ? <Loader2 size={15} className="animate-spin"/> : <PlugZap size={15}/>}测试连接
            </button>
          </div>
          {!local && <div className="mt-2 space-y-2 text-xs leading-5 text-zinc-500">
            {!valid && !!model && <p className="text-rose-700">请输入远程模型 ID，无需协议前缀。</p>}
            {protocol === providers.default_provider && <label className="flex items-center gap-2"><input type="checkbox" checked={followDefault} onChange={e => setFollowDefault(e.target.checked)}/>跟随后端默认协议（当前为 {protocols[protocol]}）</label>}
            <p>测试只发送固定短消息，可能产生费用。{!providers.providers[protocol].key_configured && "请先在后端配置密钥，缺少密钥时任务将尝试回退。"}</p>
          </div>}
        </div>
        <label className="block text-sm font-medium">回退模型
          <input className="input-field mt-1.5 font-mono text-[13px]" value={fallbacks} onChange={e => setFallbacks(e.target.value)}/>
          <span className="mt-1.5 block text-xs font-normal leading-5 text-zinc-500">按顺序尝试，用逗号分隔。可用 openai:模型ID 和 anthropic:模型ID，最后自动尝试本地分析。</span>
        </label>
        <div className="rounded-xl border border-zinc-200 bg-zinc-50 p-3.5">
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={ab} onChange={e => setAb(e.target.checked)}/>启用 A/B 分流实验</label>
          {ab && <div className="mt-3 grid gap-3 text-xs sm:grid-cols-2">
            <label>B 组模型<input required className="input-field mt-1" placeholder="协议:模型ID" value={variant} onChange={e => setVariant(e.target.value)}/></label>
            <label>B 组流量比例（0–1）<input type="number" className="input-field mt-1" min={0} max={1} step="any" required value={ratio} onChange={e => setRatio(Number(e.target.value))}/></label>
          </div>}
        </div>
        <details className="text-xs leading-6 text-zinc-600" open={!local && !providers.providers[protocol].key_configured}>
          <summary className="cursor-pointer font-medium text-brand-700"><CircleHelp size={14} className="mr-1 inline"/>如何配置服务地址和密钥？</summary>
          <p className="mt-2">修改后端根目录的 .env，填写需要的连接并重启服务。第三方网关可替换对应地址。</p>
          <pre className="my-2 overflow-auto rounded-lg bg-zinc-50 p-3" tabIndex={0}>{`DEVSTUDIO_OPENAI_BASE_URL=https://api.openai.com/v1
DEVSTUDIO_OPENAI_API_KEY=
DEVSTUDIO_ANTHROPIC_BASE_URL=https://api.anthropic.com/v1
DEVSTUDIO_ANTHROPIC_API_KEY=`}</pre>
          <p>单连接可沿用 DEVSTUDIO_LLM_API_KEY 和 DEVSTUDIO_LLM_BASE_URL。独立配置会整组覆盖对应的单连接。</p>
        </details>
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-zinc-100 pt-4">
          {message && <p className={`break-all text-sm ${message.error ? "text-rose-700" : "text-emerald-700"}`} role={message.error ? "alert" : "status"}>{message.text}</p>}
          <button type="submit" className="btn-primary ml-auto" disabled={!valid || (ab && !variant.trim())}><Save size={15}/>保存路由</button>
        </div>
      </fieldset>
    </form>
  );
}
