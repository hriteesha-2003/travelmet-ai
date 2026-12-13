import { Toaster as Sonner, toast, type ToasterProps } from "sonner"

/**
 * Toast container, styled with Travelmet tokens. Render once near the app root;
 * show a toast anywhere with `toast("Saved")`, `toast.success(...)`, `toast.error(...)`.
 * (shadcn's own wrapper needs next-themes for dark mode; we only have a light theme so far.)
 */
function Toaster(props: ToasterProps) {
  return (
    <Sonner
      theme="light"
      position="bottom-right"
      toastOptions={{
        classNames: {
          toast: "rounded-card border border-line bg-surface text-ink-900 shadow-md font-sans",
          description: "text-ink-600",
        },
      }}
      {...props}
    />
  )
}

export { Toaster, toast }
