import { cva, type VariantProps } from "class-variance-authority"
import * as React from "react"

import { cn } from "@/shared/lib/cn"

/**
 * Alert banner: an icon, a bold lead sentence (`AlertTitle`), the rest
 * (`AlertDescription`) and an optional text action at the end ("Open chat", "Try again"). It has
 * no border unless `bordered`.
 * The success look follows the success tokens. No dismiss button.
 */
const alertVariants = cva(
  "group/alert relative grid w-full grid-cols-[1fr_auto] items-start gap-x-3 gap-y-0.5 rounded-md px-4 py-3.5 text-left text-base leading-sm has-[>svg]:grid-cols-[auto_1fr_auto] *:[svg]:row-span-2 *:[svg]:mt-px *:[svg]:text-(--alert-icon) *:[svg:not([class*='size-'])]:size-[18px]",
  {
    variants: {
      variant: {
        info: "border-primary-border bg-primary-subtle text-primary [--alert-icon:var(--color-primary)]",
        success:
          "border-success-border bg-success-bg text-success-text [--alert-icon:var(--color-success)]",
        warning:
          "border-warning-border bg-warning-bg text-warning-text [--alert-icon:var(--color-warning)]",
        danger:
          "border-danger-border bg-danger-bg text-danger-text [--alert-icon:var(--color-danger)]",
      },
      bordered: {
        true: "border px-4 py-3 text-sm leading-xs",
        false: "",
      },
    },
    defaultVariants: {
      variant: "warning",
      bordered: false,
    },
  },
)

function Alert({
  className,
  variant,
  bordered,
  ...props
}: React.ComponentProps<"div"> & VariantProps<typeof alertVariants>) {
  return (
    <div
      data-slot="alert"
      role="alert"
      className={cn(alertVariants({ variant, bordered }), className)}
      {...props}
    />
  )
}

function AlertTitle({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="alert-title"
      className={cn("col-start-1 font-semibold group-has-[>svg]/alert:col-start-2", className)}
      {...props}
    />
  )
}

function AlertDescription({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="alert-description"
      className={cn(
        "col-start-1 text-pretty group-has-[>svg]/alert:col-start-2 [&_a]:font-semibold [&_a]:underline-offset-3 [&_a:hover]:underline",
        className,
      )}
      {...props}
    />
  )
}

/** The text action at the end of the banner; put a <button> or <a> inside. */
function AlertAction({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="alert-action"
      className={cn(
        "col-start-2 row-span-2 row-start-1 self-center text-sm leading-xs font-semibold group-has-[>svg]/alert:col-start-3 *:rounded-xs *:outline-none *:hover:underline *:focus-visible:outline-2 *:focus-visible:outline-offset-2 *:focus-visible:outline-current",
        className,
      )}
      {...props}
    />
  )
}

export { Alert, AlertTitle, AlertDescription, AlertAction, alertVariants }
