import { cva, type VariantProps } from "class-variance-authority"

import { cn } from "@/shared/lib/cn"

/**
 * Page error and empty states: a centred 420px column with a round icon, a large title,
 * a short body, one action and an optional reference line (`EmptyReference`).
 */
function Empty({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="empty"
      className={cn(
        "flex w-full min-w-0 flex-1 flex-col items-center justify-center gap-3 p-6 text-center text-balance",
        className,
      )}
      {...props}
    />
  )
}

function EmptyHeader({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="empty-header"
      className={cn("flex max-w-[420px] flex-col items-center gap-3", className)}
      {...props}
    />
  )
}

const emptyMediaVariants = cva(
  "flex shrink-0 items-center justify-center [&_svg]:pointer-events-none [&_svg]:shrink-0",
  {
    variants: {
      variant: {
        default: "bg-transparent",
        icon: "size-12 rounded-full bg-subtle text-text-secondary [&_svg:not([class*='size-'])]:size-[22px]",
        danger:
          "size-12 rounded-full bg-danger-bg text-danger [&_svg:not([class*='size-'])]:size-[22px]",
        brand:
          "size-12 rounded-full bg-primary-subtle text-primary [&_svg:not([class*='size-'])]:size-[22px]",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  },
)

function EmptyMedia({
  className,
  variant = "default",
  ...props
}: React.ComponentProps<"div"> & VariantProps<typeof emptyMediaVariants>) {
  return (
    <div
      data-slot="empty-icon"
      data-variant={variant}
      className={cn(emptyMediaVariants({ variant, className }))}
      {...props}
    />
  )
}

function EmptyTitle({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="empty-title"
      className={cn("text-xl leading-xl font-semibold tracking-tight text-text", className)}
      {...props}
    />
  )
}

function EmptyDescription({ className, ...props }: React.ComponentProps<"p">) {
  return (
    <div
      data-slot="empty-description"
      className={cn(
        "text-md leading-md text-text-secondary [&>a]:text-primary [&>a]:underline-offset-4 [&>a:hover]:underline",
        className,
      )}
      {...props}
    />
  )
}

function EmptyContent({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="empty-content"
      className={cn(
        "flex w-full max-w-[420px] min-w-0 flex-col items-center gap-2.5 pt-2 text-sm text-balance",
        className,
      )}
      {...props}
    />
  )
}

/** The small grey reference under the action, e.g. "Error 503 · ref 7c1e-0b92". */
function EmptyReference({ className, ...props }: React.ComponentProps<"p">) {
  return (
    <p
      data-slot="empty-reference"
      className={cn("pt-1 text-sm leading-xs text-text-tertiary tabular-nums", className)}
      {...props}
    />
  )
}

export {
  EmptyReference,
  Empty,
  EmptyHeader,
  EmptyTitle,
  EmptyDescription,
  EmptyContent,
  EmptyMedia,
}
