import * as React from "react"

import { cn } from "@/shared/lib/cn"
import {
  controlDisabled,
  controlFocus,
  controlInvalid,
  controlPlaceholder,
  controlSurface,
} from "@/shared/ui/control"

/** Textarea: 88px tall to start, grows with its text. Pair with `FieldCount`. */
function Textarea({ className, ...props }: React.ComponentProps<"textarea">) {
  return (
    <textarea
      data-slot="textarea"
      className={cn(
        "flex field-sizing-content min-h-22 w-full px-3 py-2.5 leading-sm",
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

export { Textarea }
