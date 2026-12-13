/// <reference types="vitest/config" />
import { fileURLToPath } from "node:url";

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Where the dev server forwards API calls. Local: the API on your PC.
// In Docker Compose the web container sets this to http://api:8000.
const apiTarget = process.env.API_PROXY_TARGET ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    // "@/lib/utils" means "src/lib/utils" (same alias as tsconfig "paths").
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  server: {
    port: 5173,
    // Same-origin requests in development, so no CORS setup is needed.
    // The browser calls /api/auth/register; Vite strips /api and forwards
    // /auth/register to FastAPI (paths as in blueprint §12.2). The /api prefix
    // keeps API calls apart from page URLs such as /trips/123. nginx does the same.
    proxy: {
      "/api": { target: apiTarget, rewrite: (path) => path.replace(/^\/api/, "") },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
  },
});
