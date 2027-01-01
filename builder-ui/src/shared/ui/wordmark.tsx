import * as React from "react"

import { cn } from "@/shared/lib/cn"

/**
 * The product's name. `sidebar` is the small two-line mark at the top of the menu; `monogram` is
 * "PV" for the collapsed menu.
 */
function Wordmark({
  className,
  size = "sidebar",
  ...props
}: React.ComponentProps<"div"> & { size?: "sidebar" | "monogram" }) {
  if (size === "monogram") {
    return (
      <div
        data-slot="wordmark"
        className={cn(
          "text-[20px] leading-[24px] font-semibold tracking-tight text-text",
          className,
        )}
        {...props}
      >
        <span aria-hidden>PV</span>
        <span className="sr-only">Pushpak Viman</span>
      </div>
    )
  }

  return (
    <div data-slot="wordmark" className={cn("flex flex-col gap-0.5", className)} {...props}>
      <span className="text-[20px] leading-[24px] font-semibold tracking-tight text-text">
        Pushpak Viman
      </span>
      <span className="text-sm leading-sm text-text-secondary">Workflow builder</span>
    </div>
  )
}

export { Wordmark }
