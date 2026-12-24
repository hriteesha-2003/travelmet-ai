import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { setRefreshHandler } from "@/lib/api/client";

import { AuthContext, type AuthContextValue, type AuthState } from "./auth-context";
import * as session from "./session";

/** Refresh this long before the access token expires, so requests never see a 401. */
const REFRESH_MARGIN_S = 60;
const MIN_DELAY_MS = 5_000;

/**
 * Holds who is signed in, and keeps them signed in without the user noticing (T-104):
 * - on page load, the refresh cookie restores the session (the access token is in
 *   memory only, so a reload starts without one);
 * - a timer refreshes shortly before the access token expires;
 * - any 401 from the API triggers one refresh and a retry (client.ts).
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [state, setState] = useState<AuthState>({ status: "loading" });
  // When to refresh next. A new object per session, so the timer effect re-runs
  // even if two sessions have the same lifetime.
  const [nextRefresh, setNextRefresh] = useState<{ delayMs: number } | null>(null);

  const startSession = useCallback((result: session.SessionResponse, newAccount = false) => {
    setState({ status: "authenticated", user: result.user, newAccount });
    setNextRefresh({
      delayMs: Math.max((result.expires_in - REFRESH_MARGIN_S) * 1000, MIN_DELAY_MS),
    });
  }, []);

  const endSession = useCallback(
    (expired: boolean, after?: string) => {
      setNextRefresh(null);
      queryClient.clear(); // no previous user's data left in the cache
      setState({ status: "anonymous", expired, after });
    },
    [queryClient],
  );

  // Proactive refresh before the access token runs out.
  useEffect(() => {
    if (!nextRefresh) return;
    const timer = setTimeout(() => {
      session.refreshSession().then(
        (result) => (result ? startSession(result) : endSession(true)),
        () => endSession(true),
      );
    }, nextRefresh.delayMs);
    return () => clearTimeout(timer);
  }, [nextRefresh, startSession, endSession]);

  // Page load: is there a session to restore?
  useEffect(() => {
    let cancelled = false;
    session.refreshSession().then(
      (result) => {
        if (cancelled) return;
        if (result) startSession(result);
        else setState({ status: "anonymous", expired: false });
      },
      () => {
        if (!cancelled) setState({ status: "anonymous", expired: false });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [startSession]);

  // A 401 mid-session: refresh once; if that fails the session has ended.
  useEffect(() => {
    setRefreshHandler(async () => {
      const result = await session.refreshSession().catch(() => null);
      if (result) {
        startSession(result);
        return result.access_token;
      }
      endSession(true);
      return null;
    });
    return () => setRefreshHandler(async () => null);
  }, [startSession, endSession]);

  const value = useMemo<AuthContextValue>(
    () => ({
      state,
      signIn: async (credentials) => {
        const result = await session.login(credentials);
        startSession(result);
        return result.user;
      },
      signInDemo: async () => {
        const result = await session.demoLogin();
        startSession(result);
        return result.user;
      },
      signUp: async (details) => {
        await session.register(details);
        const result = await session.login({ email: details.email, password: details.password });
        startSession(result, true);
        return result.user;
      },
      signOut: async (after) => {
        try {
          await session.logout();
        } finally {
          endSession(false, after);
        }
      },
      updateUser: (user) =>
        setState((current) => (current.status === "authenticated" ? { ...current, user } : current)),
    }),
    [state, startSession, endSession],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
