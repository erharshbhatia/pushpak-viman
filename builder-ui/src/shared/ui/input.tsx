import { Input as InputPrimitive } from "@base-ui/react/input"
import * as React from "react"

import { cn } from "@/shared/lib/cn"
import {
  controlDisabled,
  controlFocus,
  controlInvalid,
  controlPlaceholder,
  controlSurface,
} from "@/shared/ui/control"

/** Input: 36px, 12px side padding. Mark errors with `aria-invalid`. */
function Input({ className, type, ...props }: React.ComponentProps<"input">) {
  return (
    <InputPrimitive
      type={type}
      data-slot="input"
      className={cn(
        "h-control w-full min-w-0 px-3 leading-[18px]",
        controlSurface,
        controlPlaceholder,
        controlFocus,
        controlInvalid,
        controlDisabled,
        className,
      )}
      {...props}
    />
  )
}

export { Input }
