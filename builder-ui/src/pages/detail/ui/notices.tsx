/**
 * The detail page's messages: a failed call (what failed, the detail, status and code), an
 * engine refusal explained in plain words (as the builder's RefusalView), and a done message.
 */
import { CheckCircleIcon, WarningCircleIcon } from "@phosphor-icons/react"
import type { ReactNode } from "react"

import { Diagnostics } from "@/entities/flow"
import { explain } from "@/entities/release"
import { HelpLink, helpRef } from "@/features/help"
import { isApiError } from "@/shared/api/builder/errors"
import { Alert, AlertDescription, AlertTitle, alertVariants } from "@/shared/ui/alert"
import { ErrorAlert } from "@/shared/ui/error-details"

/** A failed call: the title says what failed, then what the API said. */
export { ErrorAlert as Failure } from "@/shared/ui/error-details"

/**
 * A lifecycle call the engine refused: its meaning and what to do (`entities/release/model/refusals.ts`), the
 * status and code with a "?" to the guide, the API's detail and diagnostics.
 */
export function Refusal({ error, title }: { error: unknown; title: string }) {
  if (!isApiError(error)) return <ErrorAlert error={error} title={title} />

  const why = explain(error.code)

  return (
    <Alert variant="danger" bordered data-testid="refusal" data-code={error.code}>
      <WarningCircleIcon aria-hidden="true" />
      <AlertTitle className="flex flex-wrap items-center gap-x-2">
        {title}: {why.title}
        <span className="font-mono text-xs font-regular">
          ({error.status || "no response"} {error.code})
        </span>
        <HelpLink to={helpRef.refusal(error.code)} label={`refusal ${error.code}`} />
      </AlertTitle>
      <AlertDescription className="flex flex-col gap-1">
        <p>{why.meaning}</p>
        <p className="italic">{why.action}</p>
        <p className="text-text-secondary">{error.detail}</p>
        {error.diagnostics.length > 0 ? (
          <div className="builder-legacy">
            <Diagnostics items={error.diagnostics} />
          </div>
        ) : null}
      </AlertDescription>
    </Alert>
  )
}

/** What an action did ("Version 3 is live"), announced politely. */
export function Done({ children, testId }: { children: ReactNode; testId?: string }) {
  return (
    <output className={alertVariants({ variant: "success", bordered: true })} data-testid={testId}>
      <CheckCircleIcon aria-hidden="true" />
      <AlertDescription>{children}</AlertDescription>
    </output>
  )
}
