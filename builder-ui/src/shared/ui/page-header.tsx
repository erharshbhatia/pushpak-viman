import * as React from "react"

import { cn } from "@/shared/lib/cn"

/**
 * The page header: title and one line of description on the left, a
 * connection chip or the page's actions on the right, bottom-aligned.
 */
function PageHeader({ className, ...props }: React.ComponentProps<"header">) {
  return (
    <header
      data-slot="page-header"
      className={cn("flex flex-wrap items-end justify-between gap-6", className)}
      {...props}
    />
  )
}

function PageHeading({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="page-heading"
      className={cn("flex min-w-0 flex-col gap-1", className)}
      {...props}
    />
  )
}

function PageTitle({ className, children, ...props }: React.ComponentProps<"h1">) {
  return (
    <h1
      data-slot="page-title"
      className={cn("text-xl leading-[34px] font-semibold tracking-[-0.02em] text-text", className)}
      {...props}
    >
      {children}
    </h1>
  )
}

function PageDescription({ className, ...props }: React.ComponentProps<"p">) {
  return (
    <p
      data-slot="page-description"
      className={cn("text-sm leading-xs text-text-secondary", className)}
      {...props}
    />
  )
}

function PageActions({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div data-slot="page-actions" className={cn("flex items-center gap-2", className)} {...props} />
  )
}

const CONNECTION_LABELS = {
  connecting: "Connecting…",
  offline: "Not connected",
} as const

/**
 * The live-data chip in the page header. While loading or after an error it is a grey pill
 * ("Connecting…", "Not connected"); once live it is a green dot with the last update time.
 */
function ConnectionChip({
  className,
  status,
  updatedAt,
  ...props
}: React.ComponentProps<"output"> & {
  status: "connecting" | "offline" | "live"
  /** Shown after "Live · " when live, e.g. "11:42:08". */
  updatedAt?: string
}) {
  if (status === "live") {
    return (
      <output
        data-slot="connection-chip"
        data-status={status}
        className={cn(
          "inline-flex h-[26px] items-center gap-1.5 text-xs leading-xs font-medium text-success-text",
          className,
        )}
        {...props}
      >
        <span aria-hidden className="size-2 rounded-full bg-success ring-3 ring-success-bg" />
        Live{updatedAt ? ` · ${updatedAt}` : ""}
      </output>
    )
  }

  return (
    <output
      data-slot="connection-chip"
      data-status={status}
      className={cn(
        "inline-flex h-[26px] items-center gap-1.5 rounded-full border border-border bg-subtle px-2.5 text-xs leading-xs font-medium text-text-secondary",
        className,
      )}
      {...props}
    >
      <span aria-hidden className="size-1.5 rounded-full bg-gray-400" />
      {CONNECTION_LABELS[status]}
    </output>
  )
}

export { PageHeader, PageHeading, PageTitle, PageDescription, PageActions, ConnectionChip }
