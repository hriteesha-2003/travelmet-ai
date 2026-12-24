import type { RouteObject } from "react-router";

import { RedirectIfSignedIn, RequireAuth } from "@/features/auth/guards";
import { LoginPage } from "@/features/auth/LoginPage";
import { RegisterPage } from "@/features/auth/RegisterPage";
import { ReadOnlyInDemo } from "@/features/demo/ReadOnlyInDemo";
import { TripPage } from "@/features/itinerary/TripPage";
import { AboutPage, NotFoundPage, PrivacyPage, TermsPage } from "@/features/landing/InfoPages";
import { LandingPage } from "@/features/landing/LandingPage";
import { PlanningPage } from "@/features/planning/PlanningPage";
import { OnboardingPage } from "@/features/preferences/OnboardingPage";
import { TripReviewPage } from "@/features/review/TripReviewPage";
import { CreateTripPage } from "@/features/trips/CreateTripPage";

import { DashboardPage } from "./DashboardPage";
import { PageLoading } from "./PageLoading";
import { SignedInLayout } from "./SignedInLayout";

// Kept apart from router.tsx so tests can mount the same routes in a memory router.
export const routes: RouteObject[] = [
  { path: "/", element: <LandingPage /> },
  { path: "/about", element: <AboutPage /> },
  { path: "/privacy", element: <PrivacyPage /> },
  { path: "/terms", element: <TermsPage /> },
  {
    // Signed-in visitors skip these and go straight on.
    element: <RedirectIfSignedIn />,
    children: [
      { path: "/login", element: <LoginPage /> },
      { path: "/register", element: <RegisterPage /> },
    ],
  },
  {
    // Everything here needs a session; others are sent to /login?next=… (T-104).
    element: <RequireAuth />,
    children: [
      {
        element: <SignedInLayout />,
        children: [
          { path: "/dashboard", element: <DashboardPage /> },
          {
            // S3, after sign-up (T-106). The demo has no preferences to save.
            path: "/onboarding",
            element: (
              <ReadOnlyInDemo title="The demo has no preferences to set">
                <OnboardingPage />
              </ReadOnlyInDemo>
            ),
          },
          {
            path: "/trips/new",
            element: (
              <ReadOnlyInDemo title="The demo can't plan new trips">
                <CreateTripPage />
              </ReadOnlyInDemo>
            ),
          },
          { path: "/trips/:tripId", element: <TripPage /> },
          { path: "/trips/:tripId/planning/:jobId", element: <PlanningPage /> },
          { path: "/trips/:tripId/review", element: <TripReviewPage /> },
        ],
      },
    ],
  },
  {
    path: "/styleguide",
    // Loaded on first visit, so its code (every primitive) stays out of the main bundle.
    lazy: async () => {
      const { StyleguidePage } = await import("./StyleguidePage");
      return { Component: StyleguidePage };
    },
    HydrateFallback: PageLoading,
  },
  // S14: anything else (T-406).
  { path: "*", element: <NotFoundPage /> },
];
