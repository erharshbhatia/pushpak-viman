import * as React from "react"

import { cn } from "@/shared/lib/cn"

/** Kbd: a key hint, e.g. "/" to focus search. */
function Kbd({ className, ...props }: React.ComponentProps<"kbd">) {
  return (
    <kbd
      data-slot="kbd"
      className={cn(
        "inline-flex h-5 min-w-5 items-center justify-center rounded-xs border border-border bg-subtle px-[5px] font-mono text-[11px] leading-[14px] text-text-secondary select-none",
        className,
      )}
      {...props}
    />
  )
}

export { Kbd }
