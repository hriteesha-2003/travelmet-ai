import * as React from "react"
import { cva, type VariantProps } from "class-variance-authority"
import { Loader2 } from "lucide-react"
import { Slot } from "radix-ui"

import { cn } from "@/lib/utils"

// Blueprint §14: primary, secondary, ghost, danger; sm/md/lg; loading state.
// md and lg meet the 44 px minimum touch target; icon buttons use the icon sizes.
const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 rounded-full font-semibold whitespace-nowrap transition-[color,background-color,box-shadow,opacity,transform,filter] duration-(--duration-micro) ease-soft outline-none focus-visible:ring-[3px] focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background disabled:pointer-events-none disabled:opacity-50 aria-invalid:ring-destructive/20 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
  {
    variants: {
      variant: {
        // ADR 0071: a gradient pill that glows; white text is 5.5:1 or more on each stop.
        primary:
          "bg-primary bg-brand-gradient text-primary-foreground shadow-glow hover:-translate-y-px hover:brightness-110 active:translate-y-0",
        secondary:
          "border border-line bg-surface text-ink-900 shadow-sm hover:border-brand-600/40 hover:bg-brand-50",
        ghost: "text-ink-900 hover:bg-brand-50",
        danger:
          "bg-destructive text-destructive-foreground shadow-sm hover:bg-destructive/90 focus-visible:ring-destructive/30",
        link: "text-primary underline-offset-4 hover:underline",
      },
      size: {
        sm: "h-9 px-3 text-small has-[>svg]:px-2.5",
        md: "h-11 px-4 text-body has-[>svg]:px-3.5",
        lg: "h-12 px-6 text-body has-[>svg]:px-5",
        "icon-sm": "size-9",
        icon: "size-11",
        "icon-lg": "size-12",
      },
    },
    defaultVariants: {
      variant: "primary",
      size: "md",
    },
  }
)

type ButtonProps = React.ComponentProps<"button"> &
  VariantProps<typeof buttonVariants> & {
    asChild?: boolean
    /** Shows a spinner, disables the button and announces it as busy. */
    loading?: boolean
  }

function Button({
  className,
  variant = "primary",
  size = "md",
  asChild = false,
  loading = false,
  disabled,
  children,
  ...props
}: ButtonProps) {
  const Comp = asChild ? Slot.Root : "button"

  return (
    <Comp
      data-slot="button"
      data-variant={variant}
      data-size={size}
      className={cn(buttonVariants({ variant, size, className }))}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      {...props}
    >
      {loading && !asChild ? (
        <>
          <Loader2 className="animate-spin" aria-hidden="true" />
          {children}
        </>
      ) : (
        children
      )}
    </Comp>
  )
}

/** Icon-only button. `label` is required: it is the accessible name. */
function IconButton({
  label,
  size = "icon",
  variant = "ghost",
  ...props
}: Omit<ButtonProps, "size" | "aria-label"> & {
  label: string
  size?: "icon-sm" | "icon" | "icon-lg"
}) {
  return <Button aria-label={label} title={label} size={size} variant={variant} {...props} />
}

export { Button, IconButton, buttonVariants }
