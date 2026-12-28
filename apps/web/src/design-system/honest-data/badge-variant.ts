import type { VariantProps } from "class-variance-authority";

import type { badgeVariants } from "@/design-system/primitives/badge";

export type BadgeVariant = NonNullable<
  VariantProps<typeof badgeVariants>["variant"]
>;
