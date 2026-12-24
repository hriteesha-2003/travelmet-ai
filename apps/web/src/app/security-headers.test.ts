// T-412, §16.7: the security headers the web image sends (security-headers.conf).
// `npm run check:layout` then opens every P0 screen under this policy, and CI's
// web-image job checks that nginx really sends it.
import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import { TILE_URL } from "@/features/itinerary/map/MapPanel";
import { PHOTO_ORIGIN } from "@/features/itinerary/photos";

import { securityHeaders } from "../../scripts/security-headers.mjs";

const headers = securityHeaders();
const csp = new Map(
  (headers["Content-Security-Policy"] ?? "")
    .split(";")
    .map((d) => d.trim().split(/\s+/))
    .filter((parts) => parts[0])
    .map(([name, ...sources]) => [name ?? "", sources]),
);
const sources = (directive: string) => csp.get(directive) ?? [];
const TILES = new URL(TILE_URL.replace(/\{[a-z]\}/g, "0")).origin;

const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");

describe("the web image's security headers", () => {
  it("include the three §16.7 asks for", () => {
    expect(headers["Content-Security-Policy"]).toBeTruthy();
    expect(headers["X-Content-Type-Options"]).toBe("nosniff");
    // Cross-origin requests carry the origin only. OpenStreetMap's tile policy asks
    // for a Referer, and this sends one.
    expect(headers["Referrer-Policy"]).toBe("strict-origin-when-cross-origin");
  });

  it("let scripts run only from the app itself: no inline script, no eval", () => {
    expect(sources("default-src")).toEqual(["'self'"]);
    expect(sources("script-src")).toEqual(["'self'"]);
  });

  it("allow the app, the map tiles, Commons photos (T-207) and nothing else", () => {
    expect(sources("img-src")).toEqual(["'self'", "data:", TILES, PHOTO_ORIGIN]);
    for (const directive of ["connect-src", "font-src", "base-uri", "form-action"]) {
      expect(sources(directive), directive).toEqual(["'self'"]);
    }
    // Libraries insert <style> elements at run time (see security-headers.conf).
    expect(sources("style-src")).toEqual(["'self'", "'unsafe-inline'"]);
    for (const [directive, list] of csp) {
      for (const source of list) {
        expect(source, `${directive} ${source}`).not.toMatch(/^(\*|https?:|'unsafe-eval')$|\*/);
      }
    }
  });

  it("let no page frame the app, and load no plugins", () => {
    expect(sources("frame-ancestors")).toEqual(["'none'"]);
    expect(sources("object-src")).toEqual(["'none'"]);
    expect(headers["X-Frame-Options"]).toBe("DENY");
  });

  it("are sent wherever nginx serves the app's files", () => {
    const conf = read("../../nginx.conf.template");
    const locations = conf.split(/\n\s*location\s+/).slice(1);
    const serving = locations.filter((block) => block.includes("try_files"));
    expect(serving.length).toBeGreaterThanOrEqual(2);
    for (const block of serving) {
      expect(block, block.split("\n")[0]).toContain("include /etc/nginx/security-headers.conf;");
    }
    expect(read("../../Dockerfile")).toContain("COPY security-headers.conf /etc/nginx/security-headers.conf");
  });
});
