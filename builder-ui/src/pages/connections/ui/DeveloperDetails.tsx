import { CaretRightIcon } from "@phosphor-icons/react"
import type { ComponentProps } from "react"

import { cn } from "@/shared/lib/cn"

/** "For developers": ids, codes and classes folded away under a quiet caret. */
export function DeveloperDetails({
  summary = "For developers",
  className,
  children,
  ...props
}: ComponentProps<"details"> & { summary?: string }) {
  return (
    <details className={cn("group/dev text-sm leading-sm", className)} {...props}>
      <summary className="flex w-fit cursor-pointer list-none items-center gap-1 text-text-tertiary outline-none hover:text-text-secondary focus-visible:ring-2 focus-visible:ring-blue-100 [&::-webkit-details-marker]:hidden">
        <CaretRightIcon
          aria-hidden="true"
          className="size-3 transition-transform duration-120 ease-out group-open/dev:rotate-90"
        />
        {summary}
      </summary>
      <div className="mt-2 flex flex-col gap-1.5 text-text-secondary [&_code]:font-mono [&_code]:text-[0.92em] [&_code]:text-text">
        {children}
      </div>
    </details>
  )
}
