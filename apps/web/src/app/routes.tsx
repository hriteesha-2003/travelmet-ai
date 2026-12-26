import { Suspense } from "react";
import { Outlet, type RouteObject } from "react-router";

import { MotionRoot } from "@/design-system/motion/MotionRoot";
import { ForgotPasswordPage } from "@/features/auth/ForgotPasswordPage";
import { RedirectIfSignedIn, RequireAuth } from "@/features/auth/guards";
import { LoginPage } from "@/features/auth/LoginPage";
import { RegisterPage } from "@/features/auth/RegisterPage";
import { ResetPasswordPage } from "@/features/auth/ResetPasswordPage";
import { ReadOnlyInDemo } from "@/features/demo/ReadOnlyInDemo";
import { AboutPage, NotFoundPage, PrivacyPage, TermsPage } from "@/features/landing/InfoPages";
import { LandingPage } from "@/features/landing/LandingPage";

import {
  CreateTripPage,
  DashboardPage,
  EditTripPage,
  LearnedPage,
  OnboardingPage,
  PlanningPage,
  PrintTripPage,
  ProfilePage,
  SharedTripPage,
  TripPage,
  TripReviewPage,
  VersionHistoryPage,
} from "./lazy-pages";
import { PageLoading } from "./PageLoading";
import { SignedInLayout } from "./SignedInLayout";

const pages: RouteObject[] = [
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
      { path: "/forgot-password", element: <ForgotPasswordPage /> }, // AUTH-06 (T-309)
    ],
  },
  // A reset link works whoever is signed in here: it is about the link's account.
  { path: "/reset-password", element: <ResetPasswordPage /> },
  // S13 (T-408): a shared trip, for anyone with its link, signed in or not.
  { path: "/shared/:token", element: <SharedTripPage /> },
  {
    // Everything here needs a session; others are sent to /login?next=… (T-104).
    element: <RequireAuth />,
    children: [
      // ITIN-08 (T-408): the plan as a page to print or save as a PDF, without the
      // demo banner, which would be printed too.
      { path: "/trips/:tripId/print", element: <PrintTripPage /> },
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
            // S11 (T-309). The demo has no profile of its own to change.
            path: "/profile",
            element: (
              <ReadOnlyInDemo title="The demo has no profile to change">
                <ProfilePage />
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
          {
            path: "/trips/:tripId/edit", // TRIP-05 (T-210)
            element: (
              <ReadOnlyInDemo title="The demo's trips can't be changed">
                <EditTripPage />
              </ReadOnlyInDemo>
            ),
          },
          { path: "/trips/:tripId", element: <TripPage /> },
          { path: "/trips/:tripId/planning/:jobId", element: <PlanningPage /> },
          { path: "/trips/:tripId/review", element: <TripReviewPage /> },
          { path: "/trips/:tripId/versions", element: <VersionHistoryPage /> }, // S12 (T-209)
          { path: "/learned", element: <LearnedPage /> }, // PERS-03 (T-308)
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

// Kept apart from router.tsx so tests can mount the same routes in a memory router.
// Every page sits inside MotionRoot, which fades it in as it opens (T-405), and inside
// the boundary that waits for a page's code (T-411).
export const routes: RouteObject[] = [
  {
    element: <MotionRoot />,
    children: [
      {
        element: (
          <Suspense fallback={<PageLoading />}>
            <Outlet />
          </Suspense>
        ),
        children: pages,
      },
    ],
  },
];
