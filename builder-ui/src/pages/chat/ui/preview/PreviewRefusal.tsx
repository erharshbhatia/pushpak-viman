/**
 * A failed preview call in plain words (`explainPreview`): what
 * happened and what to do; the status, code, the API's own detail (which may name server
 * settings) and diagnostics sit under "Details for developers". `onCloseOldest` offers to close
 * the oldest test chat when the server's limit was reached.
 */
import { Link } from "react-router-dom"

import { nodeName, useSpecNodeNames, Diagnostics } from "@/entities/flow"
import { explainPreview, previewInvalid } from "@/entities/release"
import { HelpLink, helpRef } from "@/features/help"
import { isApiError } from "@/shared/api/builder/errors"
import { routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import type { JsonObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"

import { card, code, foldSummary, link, note } from "../chat-look"

/** A failed preview call in plain words, with what to do and the details for developers folded. */
export function PreviewRefusal({
  error,
  title,
  onCloseOldest,
  graphId,
  spec,
}: {
  error: unknown
  title: string
  onCloseOldest?: () => void
  /** The workflow tried: a refused draft's fix links to its Settings or card. */
  graphId?: string
  spec?: JsonObject
}) {
  const names = useSpecNodeNames(spec ?? null)

  if (!isApiError(error))
    return (
      <div className={note.danger} role="alert">
        {title}: {error instanceof Error ? error.message : String(error)}
      </div>
    )

  const invalid =
    error.code === "INVALID"
      ? previewInvalid(error.diagnostics, (node) => names.get(node) ?? nodeName(node))
      : null
  const why = invalid ?? explainPreview(error.code)
  const fix = invalid?.fix && graphId ? invalid.fix : null

  return (
    <div
      className={cn(note.danger, "flex flex-col gap-1.5")}
      role="alert"
      data-testid="preview-refusal"
      data-code={error.code}
    >
      <p className="flex items-center gap-1.5">
        <strong className="font-semibold">
          {title}: {why.title}
        </strong>
        <HelpLink to={helpRef.refusal(error.code)} label="what this means" />
      </p>
      <p className="text-text">{why.meaning}</p>
      <p>
        <em>{why.action}</em>
      </p>
      {fix && graphId && (
        <p>
          <Link
            className={link}
            data-testid="preview-refusal-fix"
            to={
              fix.kind === "settings"
                ? routes.draft(graphId, "settings")
                : `${routes.draft(graphId)}?focus=${encodeURIComponent(fix.node)}`
            }
          >
            {fix.label}
          </Link>
        </p>
      )}
      {error.code === "PREVIEW_LIMIT" && onCloseOldest && (
        <p>
          <Button
            variant="outline"
            size="sm"
            data-testid="preview-close-oldest"
            onClick={onCloseOldest}
          >
            Close the oldest test chat and start
          </Button>
        </p>
      )}
      <details data-testid="preview-refusal-details">
        <summary className={foldSummary}>Details for developers</summary>
        <p className="mt-1 font-mono text-xs leading-xs break-words text-text-secondary">
          {error.status || "no response"} {error.code}: {error.detail}
        </p>
        <Diagnostics items={error.diagnostics} />
      </details>
    </div>
  )
}

/** Previews are off in this engine: how to turn them on. */
export function PreviewsNotConfigured() {
  return (
    <output
      className={cn(card, "flex max-w-[720px] flex-col gap-2 px-6 py-5")}
      data-testid="preview-not-configured"
    >
      <h2 className="text-md leading-md font-semibold text-text">
        Test chats are not set up on this server
      </h2>
      <p className="text-sm leading-sm text-text-secondary">
        A test chat runs your changes on test systems. Ask your administrator to turn test chats on.
        You can still chat with the live workflows from the list above.
      </p>
      <details>
        <summary className={foldSummary}>Details for developers</summary>
        <p className="mt-1.5 text-xs leading-xs text-text-secondary">
          engine-api builds test worlds only when{" "}
          <code className={code}>RE_BUILDER__PREVIEW_WORLDS=simulator.preview:create</code> is set
          (with <code className={code}>RE_BUILDER__ENABLED=true</code>, a{" "}
          <code className={code}>GOOGLE_API_KEY</code>, and a single engine-api worker);{" "}
          <code className={code}>builder-ui/README.md</code> (“Previews”) has the commands.
        </p>
      </details>
    </output>
  )
}
