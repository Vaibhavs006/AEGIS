/// <reference types="vitest/config" />
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const backend = env.VITE_BACKEND_URL || "http://localhost:8000";
  return {
    plugins: [react()],
    server: {
      port: 5173,
      strictPort: true,
      proxy: {
        // SSE passes through unbuffered; long timeouts keep the event stream open.
        "/api": { target: backend, changeOrigin: true, timeout: 0, proxyTimeout: 0 },
      },
    },
    build: { chunkSizeWarningLimit: 5000 },
    test: { environment: "node", include: ["src/**/*.test.ts"] },
  };
});
