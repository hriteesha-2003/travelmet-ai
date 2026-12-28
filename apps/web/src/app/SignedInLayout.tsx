import { Outlet } from "react-router";

import { DemoBanner } from "@/features/demo/DemoBanner";

/** Every signed-in page: the demo banner when it's the demo account (T-131), then the page. */
export function SignedInLayout() {
  return (
    <>
      <DemoBanner />
      <Outlet />
    </>
  );
}
