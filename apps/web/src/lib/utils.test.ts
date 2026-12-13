import { describe, expect, it } from "vitest";

import { cn } from "./utils";

describe("cn", () => {
  it("keeps a text colour and a custom text size together", () => {
    // Regression: tailwind-merge once treated text-body as a colour and dropped the white.
    const classes = cn("text-primary-foreground", "text-body").split(" ");
    expect(classes).toContain("text-primary-foreground");
    expect(classes).toContain("text-body");
  });

  it("still lets a later size replace an earlier one", () => {
    expect(cn("text-body", "text-small")).toBe("text-small");
  });

  it("treats custom radii as radii", () => {
    expect(cn("rounded-md", "rounded-card")).toBe("rounded-card");
  });
});
