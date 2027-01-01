/**
 * The last validation run, at the end of the editor's tab row: a
 * pill with the verdict that opens the findings over the page, so the canvas keeps its height.
 * Picking a finding opens its card or Settings and folds the list
 * back to the pill; a new run opens it again.
 */
import { CaretDownIcon } from "@phosphor-icons/react"
import { useState } from "react"

import { useEditorCatalog, findingCounts, structureOnly, useSpecNodeNames } from "@/entities/flow"
import { useFindingWords } from "@/pages/draft/model/editors/use-finding-words"
import { triesFixFor } from "@/pages/draft/model/graph/loop-fix"
import { waitKeyFixFor, withWaitKey } from "@/pages/draft/model/graph/wait-key"
import { editorFieldsOf } from "@/pages/draft/ui/editors/registry"
import { cn } from "@/shared/lib/cn"

import type { DraftSession } from "../model/session"
import { validationVerdict } from "../model/verdict"
import { hint } from "./look"
import { TriesFixControl } from "./TriesFix"
import { ValidationList } from "./ValidationList"
import { WaitKeyFixControl } from "./WaitKeyFix"

/** The verdict pill for the last validation run, with its findings under it. */
export function ValidationPanel({
  session,
  onOpenNode,
  onOpenSettings,
}: {
  session: DraftSession
  onOpenNode: (nodeId: string, field?: readonly (string | number)[]) => void
  onOpenSettings: () => void
}) {
  const names = useSpecNodeNames(session.working.spec)
  const words = useFindingWords(session.working.spec, editorFieldsOf)
  const editorCatalog = useEditorCatalog()
  const run = session.validation
  const [open, setOpen] = useState(true)
  // A new run opens the list again.
  const [seen, setSeen] = useState(run)

  const tools = editorCatalog.status === "ready" ? editorCatalog.catalog.tools : []

  if (seen !== run) {
    setSeen(run)
    setOpen(true)
  }

  if (!run) return null

  const { result } = run
  const counts = findingCounts(result.diagnostics)
  const stale = run.of === "draft" && run.revision !== session.server.draft.revision
  const early = structureOnly(result.diagnostics)
  // After a finding opens its card or Settings, the list folds to its one-line verdict.
  const fold =
    <A extends unknown[]>(go: (...args: A) => void) =>
    (...args: A) => {
      setOpen(false)
      go(...args)
    }

  return (
    <details
      className="group/validation relative mb-1.5 self-center"
      open={open}
      onToggle={(e) => setOpen(e.currentTarget.open)}
      data-testid="validation"
      data-valid={result.valid ? "true" : "false"}
      data-target={result.target}
      data-revision={run.of === "draft" ? run.revision : undefined}
    >
      <summary
        className={cn(
          "flex h-6.5 cursor-pointer list-none items-center gap-1.5 rounded-full border px-2.5 text-xs leading-xs font-medium select-none [&::-webkit-details-marker]:hidden",
          result.valid
            ? "border-success-border bg-success-bg text-success-text"
            : "border-danger-border bg-danger-bg text-danger-text",
        )}
      >
        {validationVerdict({ errors: counts.errors, warnings: counts.warnings })}
        {run.of === "document" ? " (your unsaved changes)" : ""}
        {stale ? " · checked before your last save" : ""}
        <CaretDownIcon
          aria-hidden="true"
          className="size-2.5 shrink-0 transition-transform duration-120 ease-out group-open/validation:rotate-180"
        />
      </summary>
      {result.diagnostics.length > 0 ? (
        <div className="absolute top-full right-0 z-40 mt-2 flex max-h-[min(60vh,560px)] w-[460px] max-w-[calc(100vw-2rem)] flex-col overflow-y-auto rounded-lg border border-border bg-surface shadow-lg">
          {early ? (
            <p
              className={cn(hint, "border-b border-border px-3.5 py-2.5")}
              data-testid="validation-structure-only"
            >
              These stop the rest of the check: fix them, then run validation again to see anything
              else.
            </p>
          ) : null}
          <ValidationList
            diagnostics={result.diagnostics}
            onOpenNode={fold(onOpenNode)}
            onOpenSettings={fold(onOpenSettings)}
            names={names}
            words={words}
            renderFix={(d) => {
              const keyFix = waitKeyFixFor({ spec: session.working.spec, tools, d })

              if (keyFix)
                return (
                  <WaitKeyFixControl
                    choice={keyFix.choice}
                    actName={names.get(keyFix.choice.act) ?? "the action before it"}
                    onApply={() =>
                      session.edit({
                        spec: withWaitKey({
                          spec: session.working.spec,
                          node: keyFix.node,
                          key: keyFix.choice.key,
                        }),
                        layout: session.working.layout,
                      })
                    }
                  />
                )

              const fix = triesFixFor(session.working.spec, d)

              return fix ? (
                <TriesFixControl
                  fix={fix}
                  copy={{ spec: session.working.spec, layout: session.working.layout }}
                  onApply={(next) => session.edit({ spec: next.spec, layout: next.layout })}
                />
              ) : null
            }}
          />
        </div>
      ) : null}
    </details>
  )
}
