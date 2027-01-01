/** A chat page that could not show its chat: nothing there, or a failed read with a way to retry. */
import { MagnifyingGlassIcon, WarningCircleIcon } from "@phosphor-icons/react"
import type { ReactNode } from "react"

import { Button } from "@/shared/ui/button"
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/shared/ui/empty"
import { ErrorDetails } from "@/shared/ui/error-details"

/** Nothing to show, and why. */
export function NothingHere({
  title,
  children,
  action,
}: {
  title: string
  children: ReactNode
  action?: ReactNode
}) {
  return (
    <Empty>
      <EmptyHeader>
        <EmptyMedia variant="icon">
          <MagnifyingGlassIcon aria-hidden="true" />
        </EmptyMedia>
        <EmptyTitle>{title}</EmptyTitle>
        <EmptyDescription>{children}</EmptyDescription>
      </EmptyHeader>
      {action ? <EmptyContent>{action}</EmptyContent> : null}
    </Empty>
  )
}

/** A failed read, what the API said, and Try again. */
export function LoadFailed({
  title,
  error,
  retrying,
  onRetry,
}: {
  title: string
  error: unknown
  retrying: boolean
  onRetry: () => void
}) {
  return (
    <div role="alert" className="flex flex-1">
      <Empty>
        <EmptyHeader>
          <EmptyMedia variant="danger">
            <WarningCircleIcon aria-hidden="true" />
          </EmptyMedia>
          <EmptyTitle>{title}</EmptyTitle>
          <EmptyDescription>
            <ErrorDetails error={error} />
          </EmptyDescription>
        </EmptyHeader>
        <EmptyContent>
          <Button variant="outline" loading={retrying} onClick={onRetry}>
            Try again
          </Button>
        </EmptyContent>
      </Empty>
    </div>
  )
}
