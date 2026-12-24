// T-207 (DATA-03, DATA-11): a stop's Wikipedia excerpt and Commons photo, each credited.
// The check: a photo whose licence is not on the allowlist is never shown.
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import type { Activity, Description, Photo } from "@/lib/api/generated";
import { goldenVersion } from "@/test/fixtures";

import { PlaceAbout } from "./PlaceAbout";
import { allowedLicence } from "./photos";

afterEach(cleanup);

const stop = (): Activity => {
  const first = goldenVersion("jaipur_proposed").days[0]?.slots[0];
  if (!first) throw new Error("the fixture has a stop");
  return first;
};

const description: Description = {
  text: "Amber Fort is a fort in Amer, Rajasthan.",
  source: {
    type: "wikipedia",
    name: "Wikipedia",
    status: "verified",
    url: "https://en.wikipedia.org/wiki/Amber_Fort",
    licence: "CC BY-SA 4.0",
    attribution: "Excerpt from Wikipedia",
  },
};

const photo = (over: Partial<Photo> = {}): Photo => ({
  url: "https://upload.wikimedia.org/wikipedia/commons/a/a1/Amber.jpg",
  file_page: "https://commons.wikimedia.org/wiki/File:Amber.jpg",
  author: "Ravi K",
  licence: "CC BY 4.0",
  source: { type: "wikimedia_commons", name: "Wikimedia Commons", status: "verified", licence: "CC BY 4.0" },
  ...over,
});

const show = (over: Partial<Activity>) => render(<PlaceAbout activity={{ ...stop(), ...over }} />);

describe("a stop's description and photo", () => {
  it("credits the Wikipedia excerpt and links to the article", () => {
    show({ description });
    expect(screen.getByText(description.text)).toBeInTheDocument();
    expect(screen.getByText(/Excerpt from Wikipedia · CC BY-SA 4.0/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Wikipedia \(external site/ })).toHaveAttribute(
      "href",
      "https://en.wikipedia.org/wiki/Amber_Fort",
    );
  });

  it("shows a photo lazily, with alt text, its author, licence and Commons page", () => {
    show({ photo: photo() });
    const img = screen.getByRole("img", { name: /Photo of/ });
    expect(img).toHaveAttribute("loading", "lazy");
    expect(screen.getByText(/Ravi K · CC BY 4.0/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Wikimedia Commons/ })).toHaveAttribute(
      "href",
      "https://commons.wikimedia.org/wiki/File:Amber.jpg",
    );
  });

  it.each(["CC BY-NC 4.0", "CC BY-ND 2.0", "Fair use", "All rights reserved", ""])(
    "never shows a photo licensed %j",
    (licence) => {
      show({ photo: photo({ licence }) });
      expect(screen.queryByRole("img")).not.toBeInTheDocument();
    },
  );

  it("never shows a photo from anywhere but Commons' file server", () => {
    show({ photo: photo({ url: "https://example.com/amber.jpg" }) });
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
  });

  it("shows nothing, not a placeholder, when the stop has neither", () => {
    const { container } = show({ description: null, photo: null });
    expect(container).toBeEmptyDOMElement();
  });
});

describe("the licence allowlist", () => {
  it.each(["Public domain", "PD-old", "CC0", "CC BY 2.0", "CC BY-SA 3.0", "cc-by-sa 4.0"])("allows %s", (l) =>
    expect(allowedLicence(l)).toBe(true),
  );
  it.each(["CC BY-NC-SA 4.0", "GFDL", "Non-free", null, undefined])("refuses %s", (l) =>
    expect(allowedLicence(l)).toBe(false),
  );
});
