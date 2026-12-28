#!/usr/bin/env node
// T-412, §16.7: the web server sends every security header in security-headers.conf,
// with the same value, on a page, a deep link, a built asset and a missing file. A
// shared trip's page also asks search engines to leave it out (T-408), and the built
// scripts go out compressed (T-411).
//
// CI runs it against the web image. Run it against a deployment too:
//
//   node scripts/check-headers.mjs http://127.0.0.1:8080
//   node scripts/check-headers.mjs https://travelmet.example.com
//
// Node 22+, no packages.
import { securityHeaders } from "./security-headers.mjs";

const base = (process.argv[2] ?? "").replace(/\/$/, "");
if (!/^https?:\/\/[^/]+$/.test(base)) {
  console.error("Usage: node scripts/check-headers.mjs <web origin, e.g. http://127.0.0.1:8080>");
  process.exit(2);
}

const expected = securityHeaders();
const index = await fetch(`${base}/`);
const asset = /\/assets\/[^"]+\.js/.exec(await index.text())?.[0];
const SHARED = "/shared/k3J9vQx2LmP7rT0sYb4WcN8dFh1Ga6Ze5Ui-Ko_Rq9X";
const paths = ["/", "/dashboard", SHARED, asset ?? "/assets/(none found in index.html)", "/assets/missing-file.js"];

let failed = 0;
for (const path of paths) {
  const response = await fetch(base + path);
  const wanted = path === SHARED ? { ...expected, "X-Robots-Tag": "noindex, nofollow" } : expected;
  const wrong = Object.entries(wanted).filter(([name, value]) => response.headers.get(name) !== value);
  if (wrong.length) failed++;
  console.log(`${wrong.length ? "FAIL" : "ok  "} ${path} (${response.status})`);
  for (const [name, value] of wrong) {
    console.log(`       ${name}: ${response.headers.get(name) ?? "(missing)"}`);
    console.log(`       ${" ".repeat(name.length)}  wanted ${value}`);
  }
}
if (!asset) failed++;

// fetch asks for gzip itself, and keeps the answer's Content-Encoding to read.
if (asset) {
  const encoding = (await fetch(base + asset)).headers.get("Content-Encoding");
  const compressed = Boolean(encoding) && encoding !== "identity";
  if (!compressed) failed++;
  console.log(`${compressed ? "ok  " : "FAIL"} ${asset} sent compressed (${encoding ?? "no Content-Encoding"})`);
}
console.log(
  failed
    ? "Security headers or compression are wrong."
    : `All ${Object.keys(expected).length} security headers on every response, and the scripts compressed.`,
);
process.exit(failed ? 1 : 0);
