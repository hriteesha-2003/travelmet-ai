import { Navigate, Outlet, useLocation, useSearchParams } from "react-router";

import { PageLoading } from "@/app/PageLoading";

import { useAuth } from "./auth-context";
import { onboardingThen, safeNext } from "./next";

export const HOME_AFTER_SIGN_IN = "/dashboard";

/** Wraps routes that need a signed-in user. Others go to /login and come back after. */
export function RequireAuth() {
  const { state } = useAuth();
  const location = useLocation();

  if (state.status === "loading") return <PageLoading />;
  if (state.status === "anonymous") {
    if (state.after) return <Navigate to={state.after} replace />;
    const params = new URLSearchParams({ next: location.pathname + location.search });
    if (state.expired) params.set("expired", "1");
    return <Navigate to={`/login?${params.toString()}`} replace />;
  }
  return <Outlet />;
}

/**
 * Wraps /login and /register: someone already signed in goes straight on, and an
 * account made just now goes to onboarding first. Not the demo account (T-131): from
 * the demo, signing up or logging in replaces its session.
 */
export function RedirectIfSignedIn() {
  const { state } = useAuth();
  const [params] = useSearchParams();

  if (state.status === "loading") return <PageLoading />;
  if (state.status === "authenticated" && state.user.role !== "demo") {
    const after = safeNext(params.get("next")) ?? HOME_AFTER_SIGN_IN;
    return <Navigate to={state.newAccount ? onboardingThen(after) : after} replace />;
  }
  return <Outlet />;
}
