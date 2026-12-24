// What S11 sends to the API (T-309): the name, a password change, deleting the account.
import { useMutation } from "@tanstack/react-query";

import { apiFetch } from "@/lib/api/client";
import type { UserPublic } from "@/lib/api/generated";

export function useRename() {
  return useMutation({
    mutationFn: (name: string) =>
      apiFetch<UserPublic>("/users/me/profile", { method: "PUT", body: JSON.stringify({ name }) }),
  });
}

export function useChangePassword() {
  return useMutation({
    mutationFn: (body: { current_password: string; new_password: string }) =>
      apiFetch<null>("/auth/password/change", { method: "POST", body: JSON.stringify(body) }),
  });
}

export function useDeleteAccount() {
  return useMutation({
    mutationFn: (password: string) =>
      apiFetch<null>("/users/me", { method: "DELETE", body: JSON.stringify({ password }) }),
  });
}
