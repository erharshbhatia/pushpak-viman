/**
 * Refusal reasons as ready-made exits: the business
 * error codes a tool declares (`/catalog/tools` `business_errors`), each a named
 * exit row in the order the catalog lists them, with the catalog's sentence for it
 * (`business_error_labels`) and otherwise the code in plain words. `NOT_FOUND` reads as its own
 * "not found" exit rather than a refusal. Which reasons a node routes is counted, so the panel
 * can say "6 of 8 handled"; the rest fall to the node's `error` exit (or a hand-over).
 * Engine-generic: the codes come from the catalog. Pure.
 */

import type { OutgoingLabel } from "@/entities/flow"
import { humanise } from "@/entities/flow"
import type { ToolOut } from "@/shared/api/builder/dto"

/** The edge label prefix of a tool's refusal reasons. */
export const BUSINESS_ERROR = "business_error."
/** A lookup that found nothing is a reason too, but it is not a refusal (shown apart). */
export const NOT_FOUND = "NOT_FOUND"

/** A refusal reason a tool declares, with its label and its exit. */
export interface Reason {
  code: string
  /** What the author reads: the catalog's label, or the code in plain words. */
  label: string
  /** The edge label that routes it: `business_error.<code>`. */
  exit: string
}

/** The catalog's plain sentence per code (`business_error_labels{code: sentence}`). */
function catalogLabels(tool: ToolOut): Readonly<Record<string, string>> {
  return tool.business_error_labels ?? {}
}

/** Every code the tool declares, in the catalog's order. */
export function declaredCodes(tool: ToolOut | undefined | null): string[] {
  if (!tool) return []

  return (tool.business_errors ?? []).filter((code) => code !== "")
}

/** `code` in words: the catalog's label, else the code humanised ("ECC_ERRORS_FOUND" → "ECC errors found"). */
export function reasonLabel(tool: ToolOut | undefined | null, code: string): string {
  if (tool) {
    const label = catalogLabels(tool)[code]

    if (label) return label
  }

  return code === NOT_FOUND ? "Not found" : humanise(code)
}

/** The tool's refusal reasons (every declared code but NOT_FOUND), in declared order. */
export function refusalReasons(tool: ToolOut | undefined | null): Reason[] {
  return declaredCodes(tool).flatMap((code) =>
    code === NOT_FOUND
      ? []
      : [{ code, label: reasonLabel(tool, code), exit: `${BUSINESS_ERROR}${code}` }],
  )
}

/** Whether the tool declares NOT_FOUND (shown as its own "not found" exit). */
export function declaresNotFound(tool: ToolOut | undefined | null): boolean {
  return declaredCodes(tool).includes(NOT_FOUND)
}

/** How many of `reasons` have an exit among `labels`. */
export function handledCount(reasons: readonly Reason[], labels: readonly OutgoingLabel[]): number {
  const used = new Set(labels.map((g) => g.label))

  return reasons.filter((r) => used.has(r.exit)).length
}
