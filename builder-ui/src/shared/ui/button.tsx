import { Button as ButtonPrimitive } from "@base-ui/react/button"
import { CircleNotchIcon } from "@phosphor-icons/react"
import { cva, type VariantProps } from "class-variance-authority"

import { cn } from "@/shared/lib/cn"

/**
 * Button: five variants (plus `destructive-ghost`, a quiet red action such as "Delete entry"
 * beside a form's main buttons), 36px default and 32px small. One `default` (primary) button
 * per view. Focus is a 2px outline 2px away, in cobalt (red for destructive). Disabled buttons
 * turn grey rather than fading. `loading` shows a spinner, keeps the width and blocks clicks.
 */
const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 rounded-md border border-transparent font-medium whitespace-nowrap transition-[color,background-color,border-color,opacity] duration-120 ease-out outline-none select-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:cursor-not-allowed data-[loading]:cursor-progress [&_svg]:pointer-events-none [&_svg]:shrink-0 [&_svg:not([class*='size-'])]:size-4",
  {
    variants: {
      variant: {
        default:
          "bg-primary text-primary-foreground hover:bg-primary-hover data-[loading]:opacity-85 disabled:not-data-[loading]:border-border disabled:not-data-[loading]:bg-subtle disabled:not-data-[loading]:text-text-tertiary",
        outline:
          "border-border-strong bg-surface text-text hover:bg-subtle [&_svg]:text-text-secondary aria-expanded:bg-subtle disabled:not-data-[loading]:border-border disabled:not-data-[loading]:bg-surface disabled:not-data-[loading]:text-text-tertiary",
        ghost:
          "bg-transparent text-gray-700 hover:bg-subtle hover:text-text aria-expanded:bg-subtle aria-expanded:text-text disabled:bg-transparent disabled:text-text-tertiary",
        "destructive-ghost":
          "bg-transparent text-danger-text hover:bg-danger-bg focus-visible:outline-danger disabled:bg-transparent disabled:text-text-tertiary",
        destructive:
          "bg-danger text-white hover:bg-danger-text focus-visible:outline-danger data-[loading]:opacity-85 disabled:not-data-[loading]:border-border disabled:not-data-[loading]:bg-subtle disabled:not-data-[loading]:text-text-tertiary",
        link: "h-auto! rounded-xs border-0 bg-transparent px-0! text-primary underline-offset-4 hover:text-primary-hover hover:underline focus-visible:px-1! disabled:text-text-tertiary disabled:no-underline",
      },
      size: {
        default: "h-control px-3.5 text-base leading-[18px]",
        sm: "h-control-sm px-3 text-sm leading-xs",
        icon: "size-control",
        "icon-sm": "size-control-sm",
        "icon-xs": "size-6 rounded-sm [&_svg:not([class*='size-'])]:size-3.5",
      },
    },
    compoundVariants: [
      { variant: "ghost", size: "default", className: "px-3" },
      { variant: "destructive-ghost", size: "default", className: "px-3" },
    ],
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  },
)

type ButtonProps = ButtonPrimitive.Props &
  VariantProps<typeof buttonVariants> & {
    /** Shows a spinner and blocks clicks; keep the label, e.g. "Sending…". */
    loading?: boolean
  }

function Button({
  className,
  variant = "default",
  size = "default",
  loading = false,
  children,
  ...props
}: ButtonProps) {
  return (
    <ButtonPrimitive
      data-slot="button"
      data-loading={loading ? "" : undefined}
      aria-busy={loading || undefined}
      className={cn(buttonVariants({ variant, size, className }))}
      {...props}
      disabled={props.disabled || loading}
      focusableWhenDisabled={loading || props.focusableWhenDisabled}
    >
      {loading && <CircleNotchIcon aria-hidden className="animate-spin" />}
      {children}
    </ButtonPrimitive>
  )
}

export { Button, buttonVariants }
export type { ButtonProps }
