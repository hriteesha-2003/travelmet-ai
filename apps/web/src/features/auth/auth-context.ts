import { createContext, useContext } from "react";

import type { LoginRequestWritable, RegisterRequestWritable, UserPublic } from "@/lib/api/generated";

export type AuthState =
  | { status: "loading" } // checking the refresh cookie on page load
  | { status: "authenticated"; user: UserPublic }
  | { status: "anonymous"; expired: boolean }; // expired: a session ended by itself

export interface AuthContextValue {
  state: AuthState;
  signIn: (credentials: LoginRequestWritable) => Promise<UserPublic>;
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
