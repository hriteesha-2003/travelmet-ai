import { QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import { Toaster } from "@/design-system/primitives/toast";
import { TooltipProvider } from "@/design-system/primitives/tooltip";
import { AuthProvider } from "@/features/auth/AuthProvider";

import { makeQueryClient } from "./query-client";
import { SkipLink } from "./SkipLink";

export function Providers({ children }: { children: ReactNode }) {
  // useState so the client is created once per app, not on every render.
  const [queryClient] = useState(makeQueryClient);
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <TooltipProvider delayDuration={300}>
          <SkipLink />
          {children}
          <Toaster />
        </TooltipProvider>
      </AuthProvider>
    </QueryClientProvider>
  );
}
