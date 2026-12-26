import { lazy } from "react";

// T-411: the landing, sign-in and footer pages are in the main bundle; every other page
// loads its own code the first time it opens, so a phone opening the landing page
// downloads and runs only what that page needs. Opening one shows PageLoading for as
// long as its code takes to arrive; going from page to page keeps the old one meanwhile.
export const DashboardPage = lazy(() => import("./DashboardPage").then((m) => ({ default: m.DashboardPage })));
export const OnboardingPage = lazy(() =>
  import("@/features/preferences/OnboardingPage").then((m) => ({ default: m.OnboardingPage })),
);
export const ProfilePage = lazy(() =>
  import("@/features/profile/ProfilePage").then((m) => ({ default: m.ProfilePage })),
);
export const CreateTripPage = lazy(() =>
  import("@/features/trips/CreateTripPage").then((m) => ({ default: m.CreateTripPage })),
);
export const EditTripPage = lazy(() =>
  import("@/features/trips/CreateTripPage").then((m) => ({ default: m.EditTripPage })),
);
export const TripPage = lazy(() => import("@/features/itinerary/TripPage").then((m) => ({ default: m.TripPage })));
export const PlanningPage = lazy(() =>
  import("@/features/planning/PlanningPage").then((m) => ({ default: m.PlanningPage })),
);
export const TripReviewPage = lazy(() =>
  import("@/features/review/TripReviewPage").then((m) => ({ default: m.TripReviewPage })),
);
export const VersionHistoryPage = lazy(() =>
  import("@/features/history/VersionHistoryPage").then((m) => ({ default: m.VersionHistoryPage })),
);
export const LearnedPage = lazy(() =>
  import("@/features/feedback/LearnedPage").then((m) => ({ default: m.LearnedPage })),
);
export const SharedTripPage = lazy(() =>
  import("@/features/sharing/SharedTripPage").then((m) => ({ default: m.SharedTripPage })),
);
export const PrintTripPage = lazy(() =>
  import("@/features/sharing/PrintTripPage").then((m) => ({ default: m.PrintTripPage })),
);
