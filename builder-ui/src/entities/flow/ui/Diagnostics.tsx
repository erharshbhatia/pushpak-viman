/** Findings as a list of plain sentences, for any page that shows a check's diagnostics. */
import type { Diagnostic } from "@/shared/api/builder/dto"
import { cn } from "@/shared/lib/cn"
import { textKeys } from "@/shared/lib/text-keys"

import { plainFinding, type NodeNames } from "../model/plain-errors"
import { PlainDiagnostic } from "./PlainDiagnostic"

/**
 * Findings as plain sentences: validation findings (V…, B… codes)
 * read as one sentence naming nodes by `names`, with the code out of sight in a tooltip; other
 * findings (a test scenario's) keep their own message.
 */
export function Diagnostics({
  items,
  testId,
  names,
}: {
  items: readonly Diagnostic[]
  testId?: string
  names?: NodeNames
}) {
  if (items.length === 0) return null

  return (
    <ul
      className="settings-diagnostics m-0 flex flex-col gap-1 pl-4 text-xs leading-xs"
      data-testid={testId}
    >
      {textKeys(items, (d) => `${d.code}:${d.yaml_path ?? ""}:${d.message}`).map(([key, d]) => (
        <li
          key={key}
          className={cn(
            d.severity,
            d.severity === "error" ? "text-danger-text" : "text-warning-text",
          )}
        >
          {/^[VB]\d{3}$/.test(d.code) ? (
            <PlainDiagnostic d={d} names={names} />
          ) : (
            <>
              <span title={`${d.code}: ${d.message}`}>{plainFinding(d.message)}</span>
              {d.hint ? <span className="text-text-tertiary"> ({d.hint})</span> : null}
            </>
          )}
        </li>
      ))}
    </ul>
  )
}
