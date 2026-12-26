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

  it("keep a shared trip out of search engines (T-408)", () => {
    const conf = read("../../nginx.conf.template");
    const shared = conf.split(/\n\s*location\s+/).find((block) => block.startsWith("/shared/ "));
    expect(shared).toContain('add_header X-Robots-Tag "noindex, nofollow" always;');
  });

  it("compress the build's scripts and styles, and nothing the API answers (T-411)", () => {
    const blocks = read("../../nginx.conf.template").split(/\n\s*location\s+/);
    const assets = blocks.find((block) => block.startsWith("/assets/ "));
    expect(assets).toMatch(/^\s*gzip on;/m);
    expect(assets).toMatch(/^\s*gzip_types[^;]*\btext\/css\b/m);
    expect(assets).toMatch(/^\s*gzip_types[^;]*\bapplication\/javascript\b/m);
    // Not in the server block, nor where the API's answers pass through: a compressed
    // answer that holds a secret can give it away by its length (BREACH).
    for (const block of blocks.filter((block) => !block.startsWith("/assets/ "))) {
      expect(block, block.split("\n")[0]).not.toMatch(/^\s*gzip\s+on;/m);
    }
  });
});

describe("the web image's access log (§16.8, T-408)", () => {
  const conf = read("../../nginx.conf.template");
  const TOKEN = "k3J9vQx2LmP7rT0sYb4WcN8dFh1Ga6Ze5Ui-Ko_Rq9X";

  /** One of nginx's `map` blocks, run in JavaScript: its patterns in order, else the input. */
  function mapped(variable: string): (input: string) => string {
    // The block ends at the brace on a line of its own: its values hold ${…} braces.
    const block = new RegExp(`map \\$\\w+ \\$${variable} \\{\\n([\\s\\S]*?)\\n\\}`).exec(conf)?.[1] ?? "";
    const rules = [...block.matchAll(/"~(.+)" "(.+)";/g)].map(([, pattern = "", value = ""]) => ({
      pattern: new RegExp(pattern),
      value: value.replace(/\$\{(\w+)\}/g, "$<$1>"),
    }));
    expect(rules.length).toBeGreaterThan(0);
    return (input) => {
      const rule = rules.find(({ pattern }) => pattern.test(input));
      return rule ? input.replace(rule.pattern, rule.value) : input;
    };
  }

  it("writes [token] in place of a share link's or a reset link's token", () => {
    const uri = mapped("logged_uri");
    expect(uri(`/shared/${TOKEN}`)).toBe("/shared/[token]");
    expect(uri(`/api/v1/shared/${TOKEN}`)).toBe("/api/v1/shared/[token]");
    expect(uri(`/reset-password?token=${TOKEN}`)).toBe("/reset-password?token=[token]");
    expect(uri(`/reset-password?from=mail&token=${TOKEN}&x=1`)).toBe("/reset-password?from=mail&token=[token]&x=1");
    expect(uri("/trips/t1?view=map")).toBe("/trips/t1?view=map");

    const referer = mapped("logged_referer");
    expect(referer(`https://travelmet.example.com/shared/${TOKEN}`)).toBe(
      "https://travelmet.example.com/shared/[token]",
    );
    expect(referer(`http://127.0.0.1:8080/reset-password?token=${TOKEN}`)).toBe(
      "http://127.0.0.1:8080/reset-password?token=[token]",
    );
    expect(referer("https://travelmet.example.com/trips/t1")).toBe("https://travelmet.example.com/trips/t1");
  });

  it("logs each request with those, never the address or Referer as sent", () => {
    expect(conf).toContain("access_log /var/log/nginx/access.log scrubbed;");
    const format = /log_format scrubbed ([^;]+);/.exec(conf)?.[1] ?? "";
    expect(format).toContain("$logged_uri");
    expect(format).toContain("$logged_referer");
    expect(format).not.toMatch(/\$request(?!_method)|\$http_referer|\$uri\b|\$args|\$query_string/);
  });
});
