import type { ReactNode } from "react";
import { Link } from "react-router";

import { HealthStatus } from "@/features/platform/HealthStatus";

import { SiteFooter, SiteHeader } from "./SiteChrome";

/**
 * The footer's pages (S1, T-132). Each says only what the app does today, and names
 * what isn't built yet, so nothing here promises more than the code keeps.
 */
function InfoPage({ title, intro, children }: { title: string; intro: string; children: ReactNode }) {
  return (
    <div className="flex min-h-screen flex-col">
      <SiteHeader />
      <main id="main" className="outline-none mx-auto w-full max-w-2xl flex-1 px-6 py-12 sm:px-10">
        <h1 className="font-display text-h1 text-ink-900">{title}</h1>
        <p className="mt-4 text-ink-600">{intro}</p>
        <div className="mt-10 flex flex-col gap-10">{children}</div>
      </main>
      <SiteFooter />
    </div>
  );
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-3 text-ink-900">
      <h2 className="font-display text-h3">{title}</h2>
      {children}
    </section>
  );
}

const List = ({ children }: { children: ReactNode }) => <ul className="list-disc space-y-2 pl-5">{children}</ul>;

export function AboutPage() {
  return (
    <InfoPage
      title="About Travelmet AI"
      intro="Travelmet plans trips of 1 to 7 days and shows where each fact in the plan came from. When it can't find something, the plan says so instead of guessing."
    >
      <Part title="How a plan is made">
        <p>
          Places, routes, weather, exchange rates and price ranges come from the data services below, and from
          cited price data we keep for Kolkata, Jaipur and Singapore. One AI model arranges the places into days.
          Then code checks each day and adds up the budget. You review the plan before it's final.
        </p>
      </Part>
      <Part title="Data and credits">
        <List>
          <li>Places, maps and addresses: © OpenStreetMap contributors, under the Open Database License (ODbL).</li>
          <li>Place search: Photon, by Komoot, using OpenStreetMap data.</li>
          <li>Routes and travel times: OSRM, using OpenStreetMap data.</li>
          <li>Weather data by Open-Meteo.com, under CC BY 4.0.</li>
          <li>Exchange rates by Frankfurter (European Central Bank reference rates).</li>
          <li>
            Photos, on the home page and of places in a plan: Wikimedia Commons, each shown with its author and
            licence. Place summaries: Wikipedia, under CC BY-SA 4.0.
          </li>
        </List>
      </Part>
      <section className="flex flex-col gap-3">
        <HealthStatus />
        <p className="text-small text-ink-600">
          For developers: the <Link to="/styleguide" className="font-medium text-brand-600 hover:underline">styleguide</Link>{" "}
          shows the design tokens and components.
        </p>
      </section>
    </InfoPage>
  );
}

export function PrivacyPage() {
  return (
    <InfoPage
      title="Privacy"
      intro="What Travelmet keeps, what it sends to other services, and for how long. This is a development build; this page will be reviewed before any public launch."
    >
      <Part title="What we keep">
        <List>
          <li>Your account: your name, your email address and a hash of your password, never the password itself.</li>
          <li>Your trips and their plans, until you delete them.</li>
          <li>Records of planning runs, their progress and their saved steps, for 30 days.</li>
          <li>Records of each AI request (timings and outcomes, with no personal details), for 90 days.</li>
          <li>Sign-in sessions, for 7 days after your last visit.</li>
          <li>A trip's share link, until you stop sharing the trip or delete it.</li>
        </List>
        <p>You can delete your account, with all its trips and plans, from your profile.</p>
      </Part>
      <Part title="When you share a trip">
        <p>
          Anyone with the trip's link can see its approved plan and what it costs: the places, times, routes and
          prices. They don't see your name, email address, notes or budget, and they can't change anything. The link
          stops working as soon as you stop sharing the trip.
        </p>
      </Part>
      <Part title="What the AI planner receives">
        <p>
          The destination's name, the trip's dates, the number of travellers, your pace, style and interests,
          public place data and a short weather note for each day. It also gets your trip notes, with email
          addresses and phone numbers removed. It never receives your name, email address, budget, account or
          trip IDs, or your IP address. Please don't put personal details in your notes.
        </p>
      </Part>
      <Part title="Other services">
        <p>
          To plan a trip, the server asks the data services named on the <Link to="/about" className="font-medium text-brand-600 hover:underline">About</Link>{" "}
          page about places, routes, weather and exchange rates. It sends them what you searched for and the
          places in your trip, not who you are. The map in your browser loads its tiles from OpenStreetMap.
        </p>
      </Part>
    </InfoPage>
  );
}

export function TermsPage() {
  return (
    <InfoPage
      title="Terms"
      intro="Travelmet AI is a development build, offered as is. These notes will be replaced by full terms before any public launch."
    >
      <Part title="Plans are suggestions">
        <p>
          Travelmet doesn't book anything. Opening times, prices, routes and weather can change or be wrong at the
          source, so check what matters to you, and official travel advice, before you go.
        </p>
      </Part>
      <Part title="The data in your plans">
        <p>
          Map and place data is © OpenStreetMap contributors and available under the Open Database License.
          Weather data is from Open-Meteo.com under CC BY 4.0. The <Link to="/about" className="font-medium text-brand-600 hover:underline">About</Link>{" "}
          page lists every source.
        </p>
      </Part>
    </InfoPage>
  );
}

/** S14's 404: any address the app doesn't have, with a way back (T-406). */
export function NotFoundPage() {
  return (
    <InfoPage
      title="Page not found"
      intro="There's nothing at this address. The link may be mistyped, or the page may have moved."
    >
      <p className="flex flex-wrap gap-x-6 gap-y-2">
        <Link to="/" className="font-medium text-brand-600 hover:underline">
          Go to the home page
        </Link>
        <Link to="/dashboard" className="font-medium text-brand-600 hover:underline">
          Go to your trips
        </Link>
      </p>
    </InfoPage>
  );
}
