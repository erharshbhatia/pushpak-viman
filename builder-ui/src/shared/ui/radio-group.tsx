import { Radio as RadioPrimitive } from "@base-ui/react/radio"
import { RadioGroup as RadioGroupPrimitive } from "@base-ui/react/radio-group"

import { cn } from "@/shared/lib/cn"

/** For options in a row, 20px apart, pass `className="flex gap-5"`. */
function RadioGroup({ className, ...props }: RadioGroupPrimitive.Props) {
  return (
    <RadioGroupPrimitive
      data-slot="radio-group"
      className={cn("grid w-full gap-2", className)}
      {...props}
    />
  )
}

/**
 * Radio: a 16px circle; selected is a 5px cobalt ring around a white centre (the ring
 * is the dot). Focus and disabled follow the text controls.
 */
function RadioGroupItem({ className, ...props }: RadioPrimitive.Root.Props) {
  return (
    <RadioPrimitive.Root
      data-slot="radio-group-item"
      className={cn(
        "peer relative flex aspect-square size-4 shrink-0 rounded-full border border-border-strong bg-surface transition-[border-color,border-width] duration-120 ease-out outline-none after:absolute after:-inset-x-3 after:-inset-y-2",
        "focus-visible:ring-3 focus-visible:ring-blue-100 focus-visible:not-data-checked:border-primary",
        "data-checked:border-[5px] data-checked:border-primary",
        "aria-invalid:border-danger aria-invalid:ring-3 aria-invalid:ring-danger-bg",
        "data-disabled:cursor-not-allowed data-disabled:border-border data-disabled:bg-subtle data-disabled:data-checked:border-gray-300 data-disabled:data-checked:bg-surface",
        className,
      )}
      {...props}
    />
  )
}

export { RadioGroup, RadioGroupItem }
