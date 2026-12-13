import { createBrowserRouter } from "react-router";

import { HomePage } from "./HomePage";
import { PageLoading } from "./PageLoading";

// Routes are added here as screens arrive (M1: auth, trips, ...).
export const router = createBrowserRouter([
  { path: "/", element: <HomePage /> },
  {
    path: "/styleguide",
    // Loaded on first visit, so its code (every primitive) stays out of the main bundle.
    lazy: async () => {
      const { StyleguidePage } = await import("./StyleguidePage");
      return { Component: StyleguidePage };
    },
    HydrateFallback: PageLoading,
  },
]);
