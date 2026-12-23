import type { RouteObject } from "react-router";

import { RedirectIfSignedIn, RequireAuth } from "@/features/auth/guards";
import { LoginPage } from "@/features/auth/LoginPage";
import { RegisterPage } from "@/features/auth/RegisterPage";
import { TripPage } from "@/features/itinerary/TripPage";
import { PlanningPage } from "@/features/planning/PlanningPage";
import { TripReviewPage } from "@/features/review/TripReviewPage";
import { CreateTripPage } from "@/features/trips/CreateTripPage";

import { DashboardPage } from "./DashboardPage";
import { HomePage } from "./HomePage";
import { PageLoading } from "./PageLoading";

// Kept apart from router.tsx so tests can mount the same routes in a memory router.
export const routes: RouteObject[] = [
  { path: "/", element: <HomePage /> },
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
      { path: "/dashboard", element: <DashboardPage /> },
      { path: "/trips/new", element: <CreateTripPage /> },
      { path: "/trips/:tripId", element: <TripPage /> },
      { path: "/trips/:tripId/planning/:jobId", element: <PlanningPage /> },
      { path: "/trips/:tripId/review", element: <TripReviewPage /> },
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
];
