/**
 * Why a test chat ended the way it did, in the system's own words: when a lookup or an action was
 * turned down for a business reason (a visit left on a `business_error.<CODE>` exit), the end row
 * says "because ‘Check the restart’ said: a
 * restart is already running", with the reason's plain label from the tool catalog
 * (`business_error_labels`). Pure.
 */

import { humanize } from "@/entities/flow"
import type { PreviewTraversal, ToolOut } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"

/** The exit label a business refusal leaves by, before its code. */
export const BUSINESS_ERROR_PREFIX = "business_error."

/** A business refusal on the path: where it happened and why. */
export interface Refusal {
  /** The graph (`id@version`) and node whose system turned the request down. */
  graph: string
  nodeId: string
  code: string
  /** The reason in words. */
  label: string
}

/** A business reason's plain label: the tool's own (`business_error_labels`), else the code in words. */
export function reasonLabel(
  code: string,
  tool: Pick<ToolOut, "business_error_labels"> | undefined,
): string {
  return tool?.business_error_labels?.[code]?.trim() || humanize(code)
}

/** The last business refusal on the conversation's path, or null. */
export function refusalOf(
  report: Pick<PreviewTraversal, "visits" | "tool_calls"> | null,
  tools: ReadonlyMap<string, Pick<ToolOut, "business_error_labels">>,
): Refusal | null {
  if (!report) return null

  for (let i = report.visits.length - 1; i >= 0; i--) {
    const visit = defined(report.visits[i], "report.visits[i]")
    const edge = visit.edge_label ?? ""

    if (!edge.startsWith(BUSINESS_ERROR_PREFIX)) continue

    const code = edge.slice(BUSINESS_ERROR_PREFIX.length)
    const call = report.tool_calls.findLast((t) => t.node_id === visit.node_id)

    return {
      graph: visit.graph,
      nodeId: visit.node_id,
      code,
      label: reasonLabel(code, call ? tools.get(call.tool) : undefined),
    }
  }

  return null
}

/**
 * The exit a visit left by, as the author reads it in the steps list: a business reason
 * ("said: a restart is already running") or an answer ("answered: yes"); plumbing exits
 * (`next`, `default`, `confirmed`) say nothing.
 */
export function exitWords(edge: string | null, label: (code: string) => string): string | null {
  if (!edge) return null

  if (edge.startsWith(BUSINESS_ERROR_PREFIX))
    return `said: ${label(edge.slice(BUSINESS_ERROR_PREFIX.length))}`

  if (edge.startsWith("choice."))
    return `answered: ${humanize(edge.slice("choice.".length)).toLowerCase()}`

  if (edge === "yes" || edge === "no") return `answered: ${edge}`

  if (edge === "timeout") return "the time ran out"

  if (edge === "exhausted") return "no valid answer after the tries allowed"

  if (edge === "error" || edge === "failed") return "the system could not do it"

  if (edge === "unknown") return "not sure it went through"

  return null
}
