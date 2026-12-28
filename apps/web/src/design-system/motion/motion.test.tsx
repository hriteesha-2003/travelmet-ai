// T-405 (§14's motion map, NFR-007, AC-26): Motion in its five places, and the OS
// setting for reduced motion takes all of it away.
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import L from "leaflet";
import { animate } from "motion/mini";
import { domMax, LazyMotion, MotionGlobalConfig } from "motion/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { TooltipProvider } from "@/design-system/primitives/tooltip";
import { Arrivals, MovingStop } from "@/features/itinerary/MovingStop";
import { ItineraryWorkspace } from "@/features/itinerary/ItineraryWorkspace";
import MapPanel from "@/features/itinerary/map/MapPanel";
import { StageIcon } from "@/features/planning/StageIcon";
import { ASHA, fakeApi, ok, renderApp, session, SIGNED_OUT } from "@/test/app";
import { goldenVersion, jaipurTrip } from "@/test/fixtures";

import { Reveal } from "./Reveal";
import { PAGE } from "./tokens";

// Motion's small build, watched: the page and the map pin call it directly.
vi.mock("motion/mini", async (importOriginal) => {
  const real = await importOriginal<typeof import("motion/mini")>();
  return { ...real, animate: vi.fn(real.animate) };
});

// jsdom has no Web Animations API. These stand in for it: each animation ends at once.
class FakeKeyframeEffect {
  constructor(
    public target: Element | null,
    public keyframes: unknown,
    public options: unknown,
  ) {}
}
class FakeAnimation {
  currentTime = 0;
  startTime = 0;
  playbackRate = 1;
  playState = "finished";
  pending = false;
  onfinish: ((event: unknown) => void) | null = null;
  oncancel: ((event: unknown) => void) | null = null;
  finished: Promise<FakeAnimation> = Promise.resolve(this);
  ready: Promise<FakeAnimation> = Promise.resolve(this);
  constructor(public effect: FakeKeyframeEffect | null = null) {}
  play() {
    queueMicrotask(() => this.onfinish?.({}));
  }
  finish() {
    this.onfinish?.({});
  }
  cancel() {}
  pause() {}
  reverse() {}
  commitStyles() {}
  persist() {}
  updatePlaybackRate() {}
  addEventListener() {}
  removeEventListener() {}
}

beforeEach(() => {
  vi.stubGlobal("Animation", FakeAnimation);
  vi.stubGlobal("KeyframeEffect", FakeKeyframeEffect);
  Object.defineProperty(Element.prototype, "animate", {
    configurable: true,
    value(this: Element, keyframes: unknown, options: unknown) {
      const animation = new FakeAnimation(new FakeKeyframeEffect(this, keyframes, options));
      animation.play();
      return animation;
    },
  });
});

/** The OS setting for reduced motion, on or off; every other query matches nothing. */
function reducedMotion(on: boolean) {
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) =>
      ({
        matches: on && query.includes("prefers-reduced-motion"),
        media: query,
        onchange: null,
        addEventListener: () => {},
        removeEventListener: () => {},
        addListener: () => {},
        removeListener: () => {},
        dispatchEvent: () => false,
      }) as MediaQueryList,
  );
}

/** Watch the first frame of each animation: Motion then runs them as it would for a person. */
function slowly() {
  MotionGlobalConfig.skipAnimations = false;
}

const withMotion = (ui: React.ReactNode) => <LazyMotion features={domMax}>{ui}</LazyMotion>;
/** Where an animation starts: nearly see-through. Motion begins at 0.001, not 0. */
const unseen = (el: HTMLElement | null) => el !== null && Number(el.style.opacity) < 0.05;
/** At rest: fully shown, wherever Motion has left it. */
const settled = (el: HTMLElement) => !el.style.transform.includes("translate") && el.style.opacity !== "0";
const animated = () => vi.mocked(animate).mock.calls;
const ofElement = (el: Element) => animated().filter(([target]) => target === el);

afterEach(() => {
  vi.unstubAllGlobals();
  delete (Element.prototype as Partial<Element>).animate;
  MotionGlobalConfig.skipAnimations = true;
  vi.mocked(animate).mockClear();
  vi.restoreAllMocks();
});

describe("a page opening", () => {
  it("fades and rises into place, then leaves no style behind", async () => {
    reducedMotion(false);
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp("/");
    await screen.findByRole("heading", { level: 1, name: /Your next journey/ });
    const main = document.getElementById("main")!;
    expect(ofElement(main)).toContainEqual([
      main,
      { opacity: [0, 1], transform: ["translateY(8px)", "translateY(0px)"] },
      PAGE,
    ]);
    await waitFor(() => expect(main.getAttribute("style") ?? "").toBe(""));
  });

  it("simply appears under reduced motion", async () => {
    reducedMotion(true);
    fakeApi({ "POST /auth/refresh": SIGNED_OUT });
    renderApp("/");
    await screen.findByRole("heading", { level: 1, name: /Your next journey/ });
    expect(ofElement(document.getElementById("main")!)).toEqual([]);
    expect(document.getElementById("main")).not.toHaveAttribute("style");
  });
});

describe("onboarding's steps", () => {
  const signedIn = { "POST /auth/refresh": session(ASHA), "GET /destinations/supported": ok([]) };
  const stepOf = (name: string) => screen.getByRole("heading", { level: 1, name }).closest("section")!;

  it("slide in from the right going forward, and from the left going back", async () => {
    reducedMotion(false);
    fakeApi(signedIn);
    renderApp("/onboarding");
    const first = await screen.findByRole("heading", { level: 1, name: "What kind of trips do you enjoy?" });
    expect(settled(first.closest("section")!)).toBe(true); // the first step doesn't slide
    slowly();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(stepOf("What do you like to see and do?").style.transform).toContain("translateX(24px)");
    fireEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(stepOf("What kind of trips do you enjoy?").style.transform).toContain("translateX(-24px)");
  });

  it("change in place under reduced motion", async () => {
    reducedMotion(true);
    fakeApi(signedIn);
    renderApp("/onboarding");
    await screen.findByRole("heading", { level: 1, name: "What kind of trips do you enjoy?" });
    slowly();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    expect(settled(stepOf("What do you like to see and do?"))).toBe(true);
  });
});

describe("a planning stage", () => {
  const popped = () => document.querySelector<HTMLElement>("[data-motion=completed]");

  it("pops its check in when the traveller saw it running and its event arrives", () => {
    reducedMotion(false);
    slowly();
    const { rerender } = render(withMotion(<StageIcon state="running" />));
    expect(popped()).toBeNull();
    rerender(withMotion(<StageIcon state="done" />));
    expect(unseen(popped())).toBe(true);
  });

  it("shows a check without motion when it was done before the page opened", () => {
    reducedMotion(false);
    render(withMotion(<StageIcon state="done" />));
    expect(popped()).toBeNull();
  });

  it("shows its check without motion under reduced motion", () => {
    reducedMotion(true);
    const { rerender } = render(withMotion(<StageIcon state="running" />));
    rerender(withMotion(<StageIcon state="done" />));
    expect(popped()).toBeNull();
  });
});

describe("stops when the plan changes", () => {
  const stops = (ids: string[]) =>
    withMotion(
      <Arrivals>
        {ids.map((id) => (
          <MovingStop key={id}>
            <p>{id}</p>
          </MovingStop>
        ))}
      </Arrivals>,
    );
  const wrapperOf = (id: string) => screen.getByText(id).parentElement!;

  it("glide to new places, and a stop that wasn't there fades in", () => {
    reducedMotion(false);
    slowly();
    const { rerender } = render(stops(["Amber Fort", "Hawa Mahal"]));
    expect(wrapperOf("Amber Fort")).toHaveAttribute("data-motion", "stop");
    expect(wrapperOf("Amber Fort").style.opacity).toBe("1"); // there from the start: no fade
    rerender(stops(["Hawa Mahal", "Jantar Mantar"])); // Amber Fort replaced, order changed
    expect(unseen(wrapperOf("Jantar Mantar"))).toBe(true);
    expect(wrapperOf("Hawa Mahal").style.opacity).toBe("1");
  });

  it("take their places without motion under reduced motion", () => {
    reducedMotion(true);
    const { rerender } = render(stops(["Amber Fort"]));
    rerender(stops(["Amber Fort", "Jantar Mantar"]));
    expect(document.querySelector("[data-motion]")).toBeNull();
    expect(wrapperOf("Jantar Mantar")).not.toHaveAttribute("style");
  });
});

describe("a map pin and its card", () => {
  const LAZY = { timeout: 5_000 };

  async function clickPin() {
    render(
      <TooltipProvider>
        <ItineraryWorkspace trip={jaipurTrip()} version={goldenVersion("jaipur_proposed")} />
      </TooltipProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Map" }));
    fireEvent.click(await screen.findByRole("button", { name: "Day 3, stop 1: Jantar Mantar" }, LAZY));
    return screen.getByRole("article", { name: "Jantar Mantar" });
  }

  it("rings the card once it is scrolled to, and clears the ring after", async () => {
    reducedMotion(false);
    vi.spyOn(Element.prototype, "scrollIntoView").mockImplementation(() => {});
    const card = await clickPin();
    await waitFor(() => expect(ofElement(card)).toHaveLength(1));
    expect(Object.keys(ofElement(card)[0]![1] as object)).toEqual(["boxShadow"]);
    await waitFor(() => expect(card.style.boxShadow).toBe(""));
  });

  it("only moves focus under reduced motion, with no smooth scroll or ring", async () => {
    reducedMotion(true);
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView").mockImplementation(() => {});
    const card = await clickPin();
    await waitFor(() => expect(card).toHaveFocus());
    expect(scroll).toHaveBeenCalledWith({ behavior: "auto", block: "center" });
    expect(ofElement(card)).toEqual([]);
  });

  it("fits the map to the stops without Leaflet's motion under reduced motion", () => {
    reducedMotion(true);
    const fit = vi.spyOn(L.Map.prototype, "fitBounds");
    render(
      <TooltipProvider>
        <MapPanel version={goldenVersion("jaipur_proposed")} onSelectStop={() => {}} />
      </TooltipProvider>,
    );
    // Leaflet's own first fit, as the map is made, has no view to move from.
    expect(fit).toHaveBeenCalledWith(expect.anything(), expect.objectContaining({ animate: false }));
    expect(fit.mock.calls.some(([, options]) => options?.animate === true)).toBe(false);
  });
});

describe("a block scrolled into view (ADR 0071)", () => {
  /** An IntersectionObserver the test drives: `show()` scrolls every watched block into view. */
  function observer() {
    const watched: { callback: IntersectionObserverCallback; targets: Element[] }[] = [];
    class FakeObserver {
      targets: Element[] = [];
      constructor(public callback: IntersectionObserverCallback) {
        watched.push(this);
      }
      observe(target: Element) {
        this.targets.push(target);
      }
      disconnect() {
        this.targets = [];
      }
      unobserve() {}
      takeRecords() {
        return [];
      }
    }
    vi.stubGlobal("IntersectionObserver", FakeObserver);
    return {
      show() {
        for (const o of watched) {
          const entries = o.targets.map((target) => ({ isIntersecting: true, target }) as IntersectionObserverEntry);
          if (entries.length) o.callback(entries, o as unknown as IntersectionObserver);
        }
      },
    };
  }

  it("waits out of sight, then rises into place and leaves no style behind", async () => {
    reducedMotion(false);
    slowly();
    const io = observer();
    render(<Reveal className="card">Hello</Reveal>);
    const block = screen.getByText("Hello");

    expect(block.style.opacity).toBe("0"); // below the fold: not yet seen
    act(() => io.show());
    expect(ofElement(block)).toHaveLength(1);
    await waitFor(() => expect(settled(block)).toBe(true));
    expect(block.getAttribute("style") ?? "").toBe("");
  });

  it("is simply there under reduced motion", () => {
    reducedMotion(true);
    observer();
    render(<Reveal>Still</Reveal>);
    const block = screen.getByText("Still");
    expect(block.style.opacity).toBe("");
    expect(ofElement(block)).toHaveLength(0);
  });

  it("is simply there where the browser can't watch the scroll", () => {
    reducedMotion(false);
    vi.stubGlobal("IntersectionObserver", undefined);
    render(<Reveal>Old browser</Reveal>);
    expect(screen.getByText("Old browser").style.opacity).toBe("");
  });
});
