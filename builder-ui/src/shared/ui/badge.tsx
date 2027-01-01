import { mergeProps } from "@base-ui/react/merge-props"
import { useRender } from "@base-ui/react/use-render"
import { cva, type VariantProps } from "class-variance-authority"

import { cn } from "@/shared/lib/cn"

/**
 * Badge: a 24px pill. Status tones carry a 6px dot (`dot`); `outline` is for channels and
 * kinds ("WhatsApp", "Reusable part") and has none. The danger tone follows the danger tokens.
 */
const badgeVariants = cva(
  "group/badge inline-flex h-6 w-fit shrink-0 items-center justify-center gap-1.5 overflow-hidden rounded-full border px-[9px] text-xs leading-xs font-medium whitespace-nowrap [&>svg]:pointer-events-none [&>svg]:size-3!",
  {
    variants: {
      variant: {
        success:
          "border-success-border bg-success-bg text-success-text [--badge-dot:var(--color-success)]",
        brand:
          "border-primary-border bg-primary-subtle text-primary-hover [--badge-dot:var(--color-primary)]",
        neutral:
          "border-border bg-subtle text-text-secondary [--badge-dot:var(--color-text-tertiary)]",
        warning:
          "border-warning-border bg-warning-bg text-warning-text [--badge-dot:var(--color-warning)]",
        danger:
          "border-danger-border bg-danger-bg text-danger-text [--badge-dot:var(--color-danger)]",
        muted: "border-border bg-subtle text-gray-700 [--badge-dot:var(--color-gray-400)]",
        outline:
          "border-border-strong bg-surface text-gray-700 [--badge-dot:var(--color-gray-400)]",
      },
    },
    defaultVariants: {
      variant: "neutral",
    },
  },
)

function Badge({
  className,
  variant = "neutral",
  dot = false,
  render,
  children,
  ...props
}: useRender.ComponentProps<"span"> & VariantProps<typeof badgeVariants> & { dot?: boolean }) {
  return useRender({
    defaultTagName: "span",
    props: mergeProps<"span">(
      {
        className: cn(badgeVariants({ variant }), className),
        children: (
          <>
            {dot && (
              <span aria-hidden className="size-1.5 shrink-0 rounded-full bg-(--badge-dot)" />
            )}
            {children}
          </>
        ),
      },
      props,
    ),
    render,
    state: {
      slot: "badge",
      variant,
    },
  })
}

export { Badge, badgeVariants }
