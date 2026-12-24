import { expect, test } from "@playwright/test";
import type { ConfigEnv, UserConfig } from "vite";
import viteConfig from "../vite.config";

async function resolveConfig(): Promise<UserConfig> {
  return await (viteConfig as (env: ConfigEnv) => UserConfig | Promise<UserConfig>)({
    command: "serve",
    mode: "test",
    isSsrBuild: false,
    isPreview: false,
  });
}

test("vite proxy prefers DEVSTUDIO and falls back to DEV_AGENT", async () => {
  const names = ["DEVSTUDIO_PROXY_TARGET", "DEV_AGENT_PROXY_TARGET"] as const;
  const previous = names.map((name) => process.env[name]);
  try {
    delete process.env.DEVSTUDIO_PROXY_TARGET;
    process.env.DEV_AGENT_PROXY_TARGET = "http://legacy-backend:8000";
    let config = await resolveConfig();
    expect(config.server?.proxy?.["/api"]).toMatchObject({ target: "http://legacy-backend:8000" });

    process.env.DEVSTUDIO_PROXY_TARGET = "http://new-backend:8000";
    config = await resolveConfig();
    expect(config.server?.proxy?.["/api"]).toMatchObject({ target: "http://new-backend:8000" });
  } finally {
    names.forEach((name, index) => {
      const value = previous[index];
      if (value === undefined) delete process.env[name];
      else process.env[name] = value;
    });
  }
});
