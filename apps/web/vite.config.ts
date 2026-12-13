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
    // Same-origin requests in development, so no CORS setup is needed. The API
    // serves everything under /api/v1 (the refresh cookie is scoped to
    // /api/v1/auth, §16.1), so Vite forwards /api/* unchanged. nginx does the same.
    // The /api prefix keeps API calls apart from page URLs such as /trips/123.
    proxy: {
      "/api": apiTarget,
      "/health": apiTarget,
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
  },
});
