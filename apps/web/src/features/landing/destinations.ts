// The landing page's photos and the launch destinations' cards (S1, DISC-02, T-411).
//
// DATA-11: a photo comes from Wikimedia Commons only under a licence on the allowlist,
// with its author and licence stored here and shown beside it. Each image is a cropped,
// resized WebP copy of the Commons file at `page`, served by the app itself, so a page
// view sends nothing to another site. Credits as Commons gave them on 2026-12-26.
import { createTripPath, EMPTY_SEARCH } from "@/features/trips/handoff";

import heroPortrait480 from "./images/hero-helix-bridge-portrait-480.webp";
import heroPortrait720 from "./images/hero-helix-bridge-portrait-720.webp";
import hero768 from "./images/hero-helix-bridge-768.webp";
import hero1280 from "./images/hero-helix-bridge-1280.webp";
import hero1920 from "./images/hero-helix-bridge-1920.webp";
import jaipur400 from "./images/jaipur-hawa-mahal-400.webp";
import jaipur800 from "./images/jaipur-hawa-mahal-800.webp";
import kolkata400 from "./images/kolkata-victoria-memorial-400.webp";
import kolkata800 from "./images/kolkata-victoria-memorial-800.webp";
import singapore400 from "./images/singapore-artscience-museum-400.webp";
import singapore800 from "./images/singapore-artscience-museum-800.webp";

export type Credit = {
  /** The Commons file page, which describes the photo, its author and its licence. */
  page: string;
  author: string;
  licence: string;
  /** The licence's own page; a live Commons photo names its licence without one. */
  licenceUrl?: string;
};

export type Photo = { src: string; srcSet: string; alt: string; credit: Credit };

const BY_SA_3 = "https://creativecommons.org/licenses/by-sa/3.0";
const BY_SA_4 = "https://creativecommons.org/licenses/by-sa/4.0";

/** The full-bleed photo behind the headline: a 16:9 crop, and a 3:4 one for phones. */
export const HERO: Photo & { portraitSrcSet: string } = {
  src: hero1280,
  srcSet: `${hero768} 768w, ${hero1280} 1280w, ${hero1920} 1920w`,
  portraitSrcSet: `${heroPortrait480} 480w, ${heroPortrait720} 720w`,
  alt: "The Helix Bridge and Marina Bay Sands in Singapore at night, lit up and reflected in the bay",
  credit: {
    page: "https://commons.wikimedia.org/wiki/File:Puente_Helix,_Marina_Bay,_Singapur,_2023-08-16,_DD_144-146_HDR.jpg",
    author: "Diego Delso",
    licence: "CC BY-SA 4.0",
    licenceUrl: BY_SA_4,
  },
};

export type LaunchDestination = {
  slug: "kolkata" | "jaipur" | "singapore";
  name: string;
  /** Where it is, as S5's search names it. */
  place: string;
  /** What a visit is like, in a line: general, nothing a plan would cite. */
  line: string;
  photo: Photo;
  /** S5 with the destination filled in, as the landing search hands it over. */
  plan: string;
};

const card = (small: string, large: string) => ({ src: small, srcSet: `${small} 400w, ${large} 800w` });

/** The three launch destinations with curated data (§8.6), in the order §8.6 gives them. */
export const LAUNCH_DESTINATIONS: LaunchDestination[] = [
  {
    slug: "kolkata",
    name: "Kolkata",
    place: "West Bengal, India",
    line: "Colonial landmarks, the Hooghly's ghats, markets and Bengali food.",
    photo: {
      ...card(kolkata400, kolkata800),
      alt: "The west facade of the Victoria Memorial in Kolkata, under its white marble dome",
      credit: {
        page: "https://commons.wikimedia.org/wiki/File:Victoria_Memorial,_Kolkata_-_West_facade_01.jpg",
        author: "Bernard Gagnon",
        licence: "CC BY-SA 3.0",
        licenceUrl: BY_SA_3,
      },
    },
    plan: createTripPath({ ...EMPTY_SEARCH, destination: "Kolkata" }),
  },
  {
    slug: "jaipur",
    name: "Jaipur",
    place: "Rajasthan, India",
    line: "The Pink City's palaces, hilltop forts and busy bazaars.",
    photo: {
      ...card(jaipur400, jaipur800),
      alt: "The pink sandstone facade of the Hawa Mahal in Jaipur, in evening light",
      credit: {
        page: "https://commons.wikimedia.org/wiki/File:Wind_Palace-Jaipur-India0002.JPG",
        author: "Diego Delso",
        licence: "CC BY-SA 3.0",
        licenceUrl: BY_SA_3,
      },
    },
    plan: createTripPath({ ...EMPTY_SEARCH, destination: "Jaipur" }),
  },
  {
    slug: "singapore",
    name: "Singapore",
    place: "Singapore",
    line: "Gardens, hawker centres and a waterfront skyline.",
    photo: {
      ...card(singapore400, singapore800),
      alt: "The lotus-shaped ArtScience Museum on Marina Bay, with Singapore's skyline behind it",
      credit: {
        page: "https://commons.wikimedia.org/wiki/File:ArtScience_Museum,_Marina_Bay_Sands,_Singapore.jpg",
        author: "Basile Morin",
        licence: "CC BY-SA 4.0",
        licenceUrl: BY_SA_4,
      },
    },
    plan: createTripPath({ ...EMPTY_SEARCH, destination: "Singapore" }),
  },
];
