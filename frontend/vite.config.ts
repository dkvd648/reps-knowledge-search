import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// Same .env as the API, so VITE_API_URL stays pointed at this backend.
const envDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

// Optional dev proxy: set DEV_API_PROXY=https://host to reach a remote API from localhost
// without changing backend CORS. Point VITE_API_URL at http://localhost:5173/remote-api.
const PROXY_PREFIX = "/remote-api";

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, envDir, "");
  const target = env.DEV_API_PROXY;
  return {
    envDir,
    plugins: [react()],
    // Emit every asset as a file. Inlined data: fonts would be blocked by the CSP (font-src 'self').
    build: { assetsInlineLimit: 0 },
    server: {
      host: "0.0.0.0",
      port: 5173,
      proxy: target
        ? {
            [PROXY_PREFIX]: {
              target,
              changeOrigin: true,
              rewrite: (path: string) => path.slice(PROXY_PREFIX.length),
            },
          }
        : undefined,
    },
  };
});
