/**
 * A card on the detail page that opens and closes (Versions, Compare and export, History). A
 * native `<details>`: the open state is the browser's, and tests open it by its summary.
 */
import { CaretRightIcon } from "@phosphor-icons/react"
import type { ReactNode } from "react"

export function Section({
  title,
  meta,
  open = false,
  testId,
  aside,
  children,
}: {
  title: string
  meta: string
  open?: boolean
  testId: string
  /** Sits at the end of the summary row (the "?" link). */
  aside?: ReactNode
  children: ReactNode
}) {
  return (
    <details
      open={open}
      data-testid={testId}
      className="group/section overflow-hidden rounded-lg border border-border bg-surface"
    >
      <summary className="flex cursor-pointer list-none items-center gap-2.5 px-5 py-4 select-none hover:bg-gray-25 [&::-webkit-details-marker]:hidden">
        <CaretRightIcon
          aria-hidden="true"
          className="size-3.5 shrink-0 text-text-secondary transition-transform duration-120 ease-out group-open/section:rotate-90"
        />
        <h2 className="text-md leading-md font-semibold text-text">{title}</h2>
        <span className="min-w-0 flex-1 truncate text-sm leading-[18px] text-text-tertiary">
          {meta}
        </span>
        {aside}
      </summary>
      <div className="border-t border-border">{children}</div>
    </details>
  )
}
