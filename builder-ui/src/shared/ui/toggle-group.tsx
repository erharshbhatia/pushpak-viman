import { Toggle as TogglePrimitive } from "@base-ui/react/toggle"
import { ToggleGroup as ToggleGroupPrimitive } from "@base-ui/react/toggle-group"
import { type VariantProps } from "class-variance-authority"
import * as React from "react"

import { cn } from "@/shared/lib/cn"
import { toggleVariants } from "@/shared/ui/toggle"

type ToggleVariant = VariantProps<typeof toggleVariants>

const ToggleGroupContext = React.createContext<ToggleVariant>({
  variant: "default",
  size: "default",
})

/**
 * A row of toggles. `variant="segmented"` is a segmented control: a grey track, one option
 * always picked (clicking the picked option again does not clear it), e.g. "Today / 7 days" or
 * what a Business user can see.
 */
function ToggleGroup({
  className,
  variant = "default",
  size,
  onValueChange,
  children,
  ...props
}: ToggleGroupPrimitive.Props & ToggleVariant) {
  const segmented = variant === "segmented"
  const itemSize = size ?? (segmented ? "segment" : "default")

  const context = React.useMemo(() => ({ variant, size: itemSize }), [variant, itemSize])

  return (
    <ToggleGroupPrimitive
      data-slot="toggle-group"
      data-variant={variant}
      className={cn(
        "group/toggle-group flex w-fit flex-row items-center gap-1 data-vertical:flex-col data-vertical:items-stretch",
        segmented && "gap-0 rounded-md bg-subtle p-0.5",
        className,
      )}
      onValueChange={(value, details) => {
        if (segmented && value.length === 0) return

        onValueChange?.(value, details)
      }}
      {...props}
    >
      <ToggleGroupContext.Provider value={context}>{children}</ToggleGroupContext.Provider>
    </ToggleGroupPrimitive>
  )
}

function ToggleGroupItem({
  className,
  children,
  variant,
  size,
  ...props
}: TogglePrimitive.Props & ToggleVariant) {
  const context = React.useContext(ToggleGroupContext)

  return (
    <TogglePrimitive
      data-slot="toggle-group-item"
      className={cn(
        "shrink-0 focus-visible:z-10",
        toggleVariants({ variant: variant ?? context.variant, size: size ?? context.size }),
        className,
      )}
      {...props}
    >
      {children}
    </TogglePrimitive>
  )
}

export { ToggleGroup, ToggleGroupItem }
