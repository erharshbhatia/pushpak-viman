import { Toggle as TogglePrimitive } from "@base-ui/react/toggle"
import { cva, type VariantProps } from "class-variance-authority"

import { cn } from "@/shared/lib/cn"

/**
 * `default` and `outline` are on/off buttons for toolbars. `segmented` is one option of the
 * segmented control (use it through `ToggleGroup variant="segmented"`): grey text on the grey
 * track, white with a soft shadow when picked.
 */
const toggleVariants = cva(
  "inline-flex items-center justify-center gap-1.5 font-medium whitespace-nowrap transition-[color,background-color,box-shadow] duration-120 ease-out outline-none focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-primary disabled:pointer-events-none disabled:text-gray-400 [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
  {
    variants: {
      variant: {
        default:
          "rounded-md text-gray-700 hover:bg-subtle hover:text-text data-pressed:bg-subtle data-pressed:text-text",
        outline:
          "rounded-md border border-border-strong bg-surface text-text hover:bg-subtle data-pressed:border-primary-border data-pressed:bg-primary-subtle data-pressed:text-primary",
        segmented:
          "rounded-sm text-text-secondary hover:text-text data-pressed:bg-surface data-pressed:text-text data-pressed:shadow-[0_1px_2px_#10182814]",
      },
      size: {
        default: "h-control min-w-control px-3 text-base leading-[18px]",
        sm: "h-control-sm min-w-control-sm px-3 text-sm leading-xs",
        segment: "h-[30px] px-3 text-sm leading-xs",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  },
)

function Toggle({
  className,
  variant = "default",
  size = "default",
  ...props
}: TogglePrimitive.Props & VariantProps<typeof toggleVariants>) {
  return (
    <TogglePrimitive
      data-slot="toggle"
      className={cn(toggleVariants({ variant, size, className }))}
      {...props}
    />
  )
}

export { Toggle, toggleVariants }
