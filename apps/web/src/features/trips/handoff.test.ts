// The landing search's hand-off to Create Trip (S1 → S5, DISC-01, T-132).
import { describe, expect, it } from "vitest";

import { EMPTY_SEARCH, createTripPath, prefillFrom } from "./handoff";
import { localDate } from "./trip-form";

const paramsOf = (path: string) => new URLSearchParams(path.split("?")[1]);

describe("createTripPath", () => {
  it("carries every value entered", () => {
    const path = createTripPath({
      destination: "  Jaipur ",
      dates: { from: localDate("2027-03-10"), to: localDate("2027-03-12") },
      travellers: 3,
      budget: "40,000",
      currency: "INR",
    });
    expect(path.split("?")[0]).toBe("/trips/new");
    expect(Object.fromEntries(paramsOf(path))).toEqual({
      destination: "Jaipur",
      start: "2027-03-10",
      days: "3",
      travellers: "3",
      budget: "40,000",
      currency: "INR",
    });
  });

  it("leaves out what wasn't entered", () => {
    expect(createTripPath(EMPTY_SEARCH)).toBe("/trips/new?travellers=2");
  });

  it("makes a single picked day a 1-day trip", () => {
    const path = createTripPath({ ...EMPTY_SEARCH, dates: { from: localDate("2027-03-10"), to: undefined } });
    expect(paramsOf(path).get("days")).toBe("1");
  });
});

describe("prefillFrom", () => {
  it("gives back what the search sent", () => {
    const sent = createTripPath({
      destination: "Singapore",
      dates: { from: localDate("2027-03-10"), to: localDate("2027-03-11") },
      travellers: 1,
      budget: "600",
      currency: "USD",
    });
    const { query, form } = prefillFrom(paramsOf(sent));
    expect(query).toBe("Singapore");
    expect(form).toEqual({
      dates: { from: localDate("2027-03-10"), to: localDate("2027-03-11") },
      travellers: 1,
      budget: "600",
      currency: "USD",
    });
  });

  it("is empty for a plain /trips/new", () => {
    expect(prefillFrom(new URLSearchParams())).toEqual({ query: undefined, form: {} });
  });

  it.each([
    ["a day that doesn't exist", "start=2027-02-30&days=3", "dates"],
    ["a start with no length", "start=2027-03-10", "dates"],
    ["too many days", "start=2027-03-10&days=15", "dates"],
    ["no travellers", "travellers=0", "travellers"],
    ["too many travellers", "travellers=11", "travellers"],
    ["travellers in words", "travellers=two", "travellers"],
    ["an unknown currency", "currency=XYZ", "currency"],
    ["a budget that isn't a number", "budget=lots", "budget"],
    ["a zero budget", "budget=0", "budget"],
    ["decimals a currency doesn't have", "budget=100.5&currency=JPY", "budget"],
  ])("drops %s rather than guessing", (_, search, field) => {
    expect(prefillFrom(new URLSearchParams(search)).form).not.toHaveProperty(field);
  });

  it("keeps the destination text to S5's search length", () => {
    const { query } = prefillFrom(new URLSearchParams({ destination: "x".repeat(300) }));
    expect(query).toHaveLength(100);
  });
});
