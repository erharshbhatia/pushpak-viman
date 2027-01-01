import { Checkbox as CheckboxPrimitive } from "@base-ui/react/checkbox"
import { CheckIcon, MinusIcon } from "@phosphor-icons/react"

import { cn } from "@/shared/lib/cn"

/**
 * Checkbox: 16px, 4px corners, cobalt with a white check when ticked. Unticked, focus
 * and disabled follow the text controls (strong border, light-blue
 * ring, grey fill).
 */
function Checkbox({ className, ...props }: CheckboxPrimitive.Root.Props) {
  return (
    <CheckboxPrimitive.Root
      data-slot="checkbox"
      className={cn(
        "peer relative flex size-4 shrink-0 items-center justify-center rounded-xs border border-border-strong bg-surface text-white transition-colors duration-120 ease-out outline-none after:absolute after:-inset-x-3 after:-inset-y-2",
        "focus-visible:border-primary focus-visible:ring-3 focus-visible:ring-blue-100",
        "data-checked:border-primary data-checked:bg-primary data-indeterminate:border-primary data-indeterminate:bg-primary",
        "aria-invalid:border-danger aria-invalid:ring-3 aria-invalid:ring-danger-bg",
        "data-disabled:cursor-not-allowed data-disabled:border-border data-disabled:bg-subtle data-disabled:data-checked:border-gray-300 data-disabled:data-checked:bg-gray-300",
        className,
      )}
      {...props}
    >
      <CheckboxPrimitive.Indicator
        data-slot="checkbox-indicator"
        className="grid place-content-center text-current transition-none [&>svg]:size-3"
        render={(indicatorProps, state) => (
          <span {...indicatorProps}>
            {state.indeterminate ? <MinusIcon weight="bold" /> : <CheckIcon weight="bold" />}
          </span>
        )}
      />
    </CheckboxPrimitive.Root>
  )
}

export { Checkbox }
