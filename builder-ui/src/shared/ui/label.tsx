import * as React from "react"

import { cn } from "@/shared/lib/cn"

/** Field label: 13px medium, always visible above the control. */
function Label({ className, htmlFor, ...props }: React.ComponentProps<"label">) {
  return (
    <label
      data-slot="label"
      htmlFor={htmlFor}
      className={cn(
        "flex items-baseline gap-1 text-sm leading-xs font-medium text-text select-none group-data-[disabled=true]:text-text-secondary peer-disabled:cursor-not-allowed",
        className,
      )}
      {...props}
    />
  )
}

export { Label }
