// @vitest-environment node
/**
 * Blueprint §14: "All text pairs must pass WCAG AA (4.5:1)."
 * Reads the real token values from index.css, so this fails if a colour changes
 * to one that is no longer readable.
 */
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

const css = readFileSync(fileURLToPath(new URL("../index.css", import.meta.url)), "utf8");

function token(name: string): string {
  const match = css.match(new RegExp(`--color-${name}:\\s*(#[0-9a-fA-F]{6})`));
  if (!match?.[1]) throw new Error(`token --color-${name} not found in index.css`);
  return match[1];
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
  ["teal-600", "surface", "links on cards"],
  ["teal-600", "paper", "links on the app background"],
  ["ink-900", "teal-50", "text in selected states"],
  ["ink-900", "sand-200", "chips and editorial blocks"],
  ["coral-700", "surface", "danger and error text"],
];

const ON_WHITE_TEXT: [string, string][] = [
  ["teal-600", "primary button"],
  ["coral-700", "danger button"],
];

describe("design tokens meet WCAG AA for text (4.5:1)", () => {
  it.each(TEXT_PAIRS)("%s on %s (%s)", (fg, bg) => {
    expect(contrast(token(fg), token(bg))).toBeGreaterThanOrEqual(4.5);
  });

  it.each(ON_WHITE_TEXT)("white text on %s (%s)", (bg) => {
    expect(contrast(WHITE, token(bg))).toBeGreaterThanOrEqual(4.5);
  });

  it("coral-500 is not readable as text on paper, which is why coral-700 exists", () => {
    expect(contrast(token("coral-500"), token("paper"))).toBeLessThan(4.5);
  });
});
