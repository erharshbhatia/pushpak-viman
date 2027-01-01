import type { Coverage, EdgeRef } from "@/shared/api/builder/dto"

import { humanize, nodeName } from "./names"
import { canvasEdgeCandidates, type EdgeLookup } from "./path"

/** Whether a test ran along an edge. */
export type CoverageState = "covered" | "uncovered"

/** Where the covered count comes from, or why it is still zero. */
function coverageNote(covered: number, ran: boolean | undefined): string {
  if (covered > 0) return "From the latest test run"

  return ran
    ? "The latest run reached none of these ways: its tests stopped before the workflow moved. Open “Last run” to see why."
    : "Nothing counts as covered until the tests have run on these changes. Run them to measure this."
}

/** `ran`: whether these changes have a test run (unknown on pages that do not read it). */
export function coverageView(coverage: Coverage, ran?: boolean) {
  const total = coverage.total_edges
  const covered = coverage.covered_edges

  return {
    covered,
    total,
    percent: total > 0 ? Math.round((100 * covered) / total) : 0,
    label: `${covered} of ${total} ways covered`,
    note: coverageNote(covered, ran),
    uncovered: coverage.uncovered_edges.map((id) => {
      const edge = edgeRefFromId(id)

      return {
        id,
        node: edge?.source ?? "",
        target: edge?.target ?? "",
        label: edge
          ? `${nodeName(edge.source)} → ${nodeName(edge.target)}${edge.label ? `: ${humanize(edge.label)}` : ""}`
          : humanize(id),
      }
    }),
  }
}

/** An engine edge id (`source->target:label`, the label optional) read as its parts, or null. */
export function edgeRefFromId(id: string): EdgeRef | null {
  const arrow = id.indexOf("->")
  const colon = id.indexOf(":", arrow + 2)
  const end = colon < 0 ? id.length : colon

  if (arrow <= 0 || end <= arrow + 2) return null

  return {
    id,
    source: id.slice(0, arrow),
    target: id.slice(arrow + 2, end),
    label: colon < 0 ? "" : id.slice(colon + 1),
  }
}

/** Canvas edge id → whether the tests covered it. */
export function coverageEdgeStates(
  coverage: Coverage,
  exits: EdgeLookup,
): Map<string, CoverageState> {
  const states = new Map<string, CoverageState>()

  for (const list of exits.values()) for (const exit of list) states.set(exit.edgeId, "covered")

  for (const id of coverage.uncovered_edges) {
    const edge = edgeRefFromId(id)

    if (edge)
      for (const canvasId of canvasEdgeCandidates(edge, exits)) states.set(canvasId, "uncovered")
  }

  return states
}
