import { ArrowLeft } from "lucide-react";
import { Link } from "react-router";

import { PageLoading } from "@/app/PageLoading";
import { Button } from "@/design-system/primitives/button";
import { useAuth } from "@/features/auth/auth-context";
import { TripGroupList } from "@/features/trips/TripList";

import { DeleteSection, DetailsSection, PasswordSection, PreferencesSection, Section } from "./sections";

/**
 * S11 Profile & preferences (T-309): personal details, the preferences editor with
 * onboarding's controls, travel history (PREF-05), the password, and deleting the
 * account (AUTH-05, AUTH-07). Reset by email is on the log-in page (AUTH-06).
 */
export function ProfilePage() {
  const { state } = useAuth();
  if (state.status !== "authenticated") return <PageLoading />;

  return (
    <div className="min-h-screen">
      <header className="flex items-center gap-4 glass border-x-0 border-t-0 border-b-line/70 px-6 py-3">
        <Button variant="ghost" size="sm" asChild>
          <Link to="/dashboard">
            <ArrowLeft aria-hidden="true" />
            Dashboard
          </Link>
        </Button>
        <span className="font-display text-h3 text-ink-900">Travelmet AI</span>
      </header>
      <main id="main" className="outline-none mx-auto flex max-w-3xl flex-col gap-6 px-4 py-8 sm:px-6">
        <h1 className="font-display text-h1 text-ink-900">Your profile</h1>
        <DetailsSection user={state.user} />
        <PreferencesSection />
        <Section title="Travel history" description="Trips whose last day has passed.">
          <TripGroupList group="past" />
        </Section>
        <Section
          title="What we've learned"
          description="Kinds of place your ratings of stops have taught new plans to offer more or less of."
        >
          <Link to="/learned" className="text-small text-primary underline-offset-4 hover:underline">
            See what we've learned
          </Link>
        </Section>
        <PasswordSection />
        <DeleteSection />
      </main>
    </div>
  );
}
