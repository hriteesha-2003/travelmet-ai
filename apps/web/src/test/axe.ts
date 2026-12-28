// axe-core in Vitest (T-406, NFR-007): the automated half of the accessibility check.
import axe from "axe-core";

/** WCAG 2.0–2.2 A and AA, plus axe's best practices (landmarks, headings, regions). */
const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22a", "wcag22aa", "best-practice"];

export type Finding = { id: string; impact: string; help: string; targets: string[] };

/**
 * Every axe violation in the rendered document, all impacts.
 *
 * Colour contrast is off here: jsdom computes no layout or cascaded colours, so axe
 * can't measure it. src/design-system/tokens.test.ts checks the pairs from the theme
 * tokens instead, and that the code uses no text colour it hasn't checked.
 */
export async function axeFindings(root: Element = document.body): Promise<Finding[]> {
  const results = await axe.run(root, {
    runOnly: { type: "tag", values: TAGS },
    rules: { "color-contrast": { enabled: false }, "color-contrast-enhanced": { enabled: false } },
    resultTypes: ["violations"],
  });
  return results.violations.map((v) => ({
    id: v.id,
    impact: v.impact ?? "unknown",
    help: v.help,
    targets: v.nodes.map((n) => n.target.join(" ")),
  }));
}

/** T-406's bar: no serious or critical violations. */
export async function seriousFindings(root?: Element): Promise<Finding[]> {
  return (await axeFindings(root)).filter((f) => f.impact === "serious" || f.impact === "critical");
}
