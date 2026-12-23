import { render, screen, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { describe, expect, it } from "vitest";

import { Providers } from "./providers";
import { StyleguidePage } from "./StyleguidePage";
import { HONEST_DATA, PRIMITIVES } from "./styleguide-primitives";

function renderStyleguide() {
  const router = createMemoryRouter([{ path: "/", element: <StyleguidePage /> }]);
  return render(
    <Providers>
      <RouterProvider router={router} />
    </Providers>,
  );
}

// T-006 check: every primitive renders in the light theme.
describe("Styleguide", () => {
  it("lists all 23 primitives from blueprint §14", () => {
    expect(PRIMITIVES).toHaveLength(23);
  });

  it.each(PRIMITIVES)("renders a section with content for %s", (name) => {
    renderStyleguide();

    const section = screen.getByRole("region", { name });
    expect(section).toBeInTheDocument();
    // The section holds a real component, not just its heading.
    expect(section.childElementCount).toBeGreaterThan(1);
  });

  it.each(HONEST_DATA)("shows the honest-data states of %s (T-133)", (name) => {
    renderStyleguide();

    const section = screen.getByRole("region", { name });
    expect(section.childElementCount).toBeGreaterThan(1);
  });

  it("renders the key interactive controls accessibly", () => {
    renderStyleguide();

    expect(screen.getByRole("button", { name: "Primary" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete" })).toBeInTheDocument(); // IconButton label
    expect(screen.getByRole("combobox", { name: "Destination" })).toBeInTheDocument();
    expect(screen.getByRole("spinbutton", { name: "Travellers" })).toHaveValue(2);
    expect(screen.getByRole("button", { name: "Museums" })).toHaveAttribute("aria-pressed", "true");
    const pace = screen.getByRole("radiogroup", { name: "Pace" });
    expect(within(pace).getByRole("radio", { name: /Balanced/ })).toBeChecked();
    expect(screen.getByRole("tab", { name: "Itinerary" })).toHaveAttribute("aria-selected", "true");
  });
});
