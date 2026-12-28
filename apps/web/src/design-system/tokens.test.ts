// @vitest-environment node
/**
 * Blueprint §14: "All text pairs must pass WCAG AA (4.5:1)."
 * Reads the real token values from index.css, so this fails if a colour changes
 * to one that is no longer readable.
 */
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const css = readFileSync(fileURLToPath(new URL("../index.css", import.meta.url)), "utf8");

function token(name: string): string {
  // A design token (--color-ink-900) or one of shadcn's own values (--muted).
  const match =
    css.match(new RegExp(`--color-${name}:\\s*(#[0-9a-fA-F]{6})`)) ?? css.match(new RegExp(`--${name}:\\s*(#[0-9a-fA-F]{6})`));
  if (!match?.[1]) throw new Error(`token --color-${name} not found in index.css`);
  return match[1];
}

/** `top` at `alpha` over `under`: what a translucent layer looks like. */
function over(top: string, alpha: number, under: string): string {
  const channel = (hex: string, i: number) => parseInt(hex.slice(i, i + 2), 16);
  return `#${[1, 3, 5]
    .map((i) => Math.round(alpha * channel(top, i) + (1 - alpha) * channel(under, i)))
    .map((c) => c.toString(16).padStart(2, "0"))
    .join("")}`;
}

function luminance(hex: string): number {
  const channels = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const [r, g, b] = channels.map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!;
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi! + 0.05) / (lo! + 0.05);
}

const WHITE = "#ffffff";

// [text, background, where it is used]
const TEXT_PAIRS: [string, string, string][] = [
  ["ink-900", "paper", "headings and body on the app background"],
  ["ink-900", "surface", "text on cards"],
  ["ink-600", "paper", "secondary text on the app background"],
  ["ink-600", "surface", "secondary text on cards"],
  ["brand-600", "surface", "links on cards"],
  ["brand-600", "paper", "links on the app background"],
  ["ink-900", "brand-50", "text in selected states"],
  ["ink-900", "tint-200", "chips and editorial blocks"],
  ["coral-700", "surface", "danger and error text"],
  // T-406: the rest of the pairs the code uses.
  ["coral-700", "paper", "form errors on the app background"],
  ["paper", "ink-900", "selected view and day buttons, tooltips"],
  ["ink-600", "muted", "inactive tabs"],
  ["ink-600", "brand-50", "secondary text in selected states"],
];

// Non-text (WCAG 1.4.11, 3:1): [colour, background, what it is].
const NON_TEXT: [string, string, string][] = [
  ["brand-600", "paper", "the focus outline and rings"],
  ["brand-600", "surface", "the focus outline and rings on cards"],
  ["moss-600", "paper", "a finished planning stage's check"],
  ["moss-600", "surface", "a finished planning stage's check on a card"],
];

/**
 * Text colours the code may use, each with what it was checked as above. A new one
 * (or an opacity like text-ink-900/60) fails the scan below until its pair is added.
 */
const CHECKED_TEXT = new Set([
  "ink-900", "foreground", "card-foreground", "popover-foreground", "accent-foreground", "secondary-foreground",
  "ink-600", "muted-foreground",
  "brand-600", "primary",
  "coral-700", "destructive",
  "white", "primary-foreground", "destructive-foreground", // on brand-600 and coral-700 fills
  "paper", "background", // on ink-900
  "moss-600", // an icon: NON_TEXT
]);

function sourceFiles(dir: string): string[] {
  return (readdirSync(dir, { recursive: true }) as string[])
    .filter((f) => /\.tsx?$/.test(f) && !/\.test\.tsx?$/.test(f) && !f.includes("generated"))
    .map((f) => join(dir, f));
}

const TEXT_COLOUR = new RegExp(
  "\\btext-((?:ink|brand|coral|moss|amber|sky|tint|day|paper|surface|line|white|black|primary|secondary|muted|accent|" +
    "destructive|foreground|background|card|popover)[a-z0-9-]*(?:/\\d+)?)",
  "g",
);

const ON_WHITE_TEXT: [string, string][] = [
  ["brand-600", "primary button"],
  ["coral-700", "danger button"],
];

describe("design tokens meet WCAG AA for text (4.5:1)", () => {
  it.each(TEXT_PAIRS)("%s on %s (%s)", (fg, bg) => {
    expect(contrast(token(fg), token(bg))).toBeGreaterThanOrEqual(4.5);
  });

  it.each(ON_WHITE_TEXT)("white text on %s (%s)", (bg) => {
    expect(contrast(WHITE, token(bg))).toBeGreaterThanOrEqual(4.5);
  });

  it.each(NON_TEXT)("%s on %s is 3:1 or more (%s)", (fg, bg) => {
    expect(contrast(token(fg), token(bg))).toBeGreaterThanOrEqual(3);
  });

  it("source badges on an estimate's 15% amber stay readable", () => {
    for (const under of ["paper", "surface"]) {
      expect(contrast(token("ink-900"), over(token("amber-500"), 0.15, token(under)))).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("white hero and sign-in text stays readable where it crosses the 10% circles", () => {
    for (const circle of ["brand-50", "tint-200"]) {
      expect(contrast(WHITE, over(token(circle), 0.1, token("brand-600")))).toBeGreaterThanOrEqual(4.5);
    }
  });

  it("the code uses only text colours checked here (T-406)", () => {
    const used = new Map<string, string>();
    for (const file of sourceFiles(fileURLToPath(new URL("..", import.meta.url)))) {
      for (const match of readFileSync(file, "utf8").matchAll(TEXT_COLOUR)) used.set(match[1]!, file);
    }
    const unchecked = [...used].filter(([name]) => !CHECKED_TEXT.has(name)).map(([n, f]) => `text-${n} (${f})`);
    expect(unchecked).toEqual([]);
    expect(used.has("ink-900")).toBe(true); // the scan does find classes
  });

  it("coral-500 is not readable as text on paper, which is why coral-700 exists", () => {
    expect(contrast(token("coral-500"), token("paper"))).toBeLessThan(4.5);
  });
});
