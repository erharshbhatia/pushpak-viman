import { WarningCircleIcon } from "@phosphor-icons/react"

import { isApiError } from "@/shared/api/builder/errors"
import { Alert, AlertDescription, AlertTitle } from "@/shared/ui/alert"

/**
 * What a failed builder call said, the detail, the status and
 * code, and any diagnostics (severity, code, where, message).
 */
export function ErrorDetails({ error }: { error: unknown }) {
  if (!isApiError(error))
    return <span>{error instanceof Error ? error.message : String(error)}</span>

  return (
    <>
      <span>{error.detail}</span>{" "}
      <span className="font-mono text-xs text-text-tertiary">
        ({error.status || "no response"} {error.code})
      </span>
      {error.diagnostics.length > 0 ? (
        <ul className="mt-1.5 flex list-disc flex-col gap-0.5 pl-5 text-left">
          {error.diagnostics.map((d) => (
            <li key={`${d.code}:${d.yaml_path}:${d.message}`}>
              {d.severity} {d.code} at <code className="font-mono">{d.yaml_path}</code>: {d.message}
            </li>
          ))}
        </ul>
      ) : null}
    </>
  )
}

/** A failed call as a red banner: the title says what failed, then what the API said. */
export function ErrorAlert({ error, title }: { error: unknown; title: string }) {
  return (
    <Alert variant="danger" bordered>
      <WarningCircleIcon aria-hidden="true" />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>
        <ErrorDetails error={error} />
      </AlertDescription>
    </Alert>
  )
}
