import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const legacyEnv = loadEnv(mode, ".", "DEV_AGENT_");
  const env = loadEnv(mode, ".", "DEVSTUDIO_");
  return {
    plugins: [react()],
    server: {
      port: 5173,
      proxy: {
        "/api": {
          target: env.DEVSTUDIO_PROXY_TARGET || legacyEnv.DEV_AGENT_PROXY_TARGET || "http://127.0.0.1:8000",
          changeOrigin: true,
        },
      },
    },
  };
});
