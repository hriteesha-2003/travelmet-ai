// Reads the security headers the web image sends (security-headers.conf, T-412) so
// vite preview, the layout check, the header check and the tests all use one list.
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

export const CONF = join(dirname(fileURLToPath(import.meta.url)), "../security-headers.conf");

const LINE = /^add_header\s+([A-Za-z-]+)\s+"([^"]*)"\s+always;$/;

/** Header name → value, in file order. Throws on a line it can't read. */
export function securityHeaders(path = CONF) {
  const headers = {};
  for (const raw of readFileSync(path, "utf8").split("\n")) {
    const line = raw.trim();
    if (!line || line.startsWith("#")) continue;
    const match = LINE.exec(line);
    if (!match) throw new Error(`${path}: can't read ${JSON.stringify(line)}`);
    headers[match[1]] = match[2];
  }
  return headers;
}
