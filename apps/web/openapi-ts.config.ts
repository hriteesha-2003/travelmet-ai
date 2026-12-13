// T-008: generate TypeScript types from the API's OpenAPI spec.
// 1. cd apps/api; python scripts/export_openapi.py   (writes packages/contracts/openapi.json)
// 2. cd apps/web; npm run gen:api                     (writes src/lib/api/generated/)
import { defineConfig } from "@hey-api/openapi-ts";

export default defineConfig({
  input: "../../packages/contracts/openapi.json",
  output: { path: "src/lib/api/generated" },
  // Types only: no generated client or runtime code ships to the browser.
  plugins: ["@hey-api/typescript"],
});
