import { createContext, useContext } from "react";

import type { LoginRequestWritable, RegisterRequestWritable, UserPublic } from "@/lib/api/generated";

export type AuthState =
  | { status: "loading" } // checking the refresh cookie on page load
  // newAccount: signed in by signing up just now, so S3 onboarding comes next (T-106)
  | { status: "authenticated"; user: UserPublic; newAccount?: boolean }
  | { status: "anonymous"; expired: boolean }; // expired: a session ended by itself

export interface AuthContextValue {
  state: AuthState;
  signIn: (credentials: LoginRequestWritable) => Promise<UserPublic>;
  /** Signs into the read-only demo account (DISC-04). */
  signInDemo: () => Promise<UserPublic>;
  /** Creates the account, then signs in with the same details. */
  signUp: (details: RegisterRequestWritable) => Promise<UserPublic>;
  signOut: () => Promise<void>;
}

export const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside <AuthProvider>");
  return value;
}

/**
 * True for the read-only demo account (T-131). The app hides what the demo can't do;
 * the API refuses it anyway (403 `demo_read_only`), so this is only for a clear page.
 * Outside an AuthProvider (a component on its own, in a test) nobody is signed in.
 */
export function useIsDemo(): boolean {
  const state = useContext(AuthContext)?.state;
  return state?.status === "authenticated" && state.user.role === "demo";
}
