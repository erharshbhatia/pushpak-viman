/**
 * The marks the flow canvas draws from a `CanvasHighlight`: a diff's added, removed
 * and changed steps and lines (`entities/flow/model/diff-overlay.ts`).
 * Steps are marked by step id, so a repeated ending carries its step's mark; a line carries the
 * strongest mark of the exits it draws (removed, then added, then changed). Validation findings
 * (error, warning) are not diff marks: `stepFindings` reads them for a step's problem badge and
 * `findingSteps` lists the steps that have them. Pure.
 */

import type { CoverageState, CanvasHighlight, HighlightKind } from "@/entities/flow"
import { isOneOf } from "@/shared/lib/guards"

export const COVERAGE_CLASSES = {
  covered: "coverage-covered coverage-solid",
  uncovered: "coverage-uncovered coverage-dashed coverage-red",
} satisfies Record<CoverageState, string>

/** A folded line is uncovered if any of the exits it carries has not been checked. */
export function lineCoverage(
  states: ReadonlyMap<string, CoverageState>,
  stepEdges: readonly string[],
): CoverageState | null {
  if (stepEdges.some((id) => states.get(id) === "uncovered")) return "uncovered"

  return stepEdges.some((id) => states.get(id) === "covered") ? "covered" : null
}

/** The coverage classes of a line that draws these exits; '' when no exit has coverage. */
export function coverageClass(
  states: ReadonlyMap<string, CoverageState>,
  stepEdges: readonly string[],
): string {
  const state = lineCoverage(states, stepEdges)

  return state ? COVERAGE_CLASSES[state] : ""
}

/** The diagnosis class of a line: on the route a run took, on the planned one, or ''. */
export function diagnosisRouteClass(
  route: CanvasHighlight["diagnosisRoute"],
  edges: readonly string[],
): string {
  if (edges.some((id) => route?.taken.has(id))) return "diagnosis-taken"

  return edges.some((id) => route?.planned.has(id)) ? "diagnosis-planned" : ""
}

/** A step's validation findings, for its problem badge. */
export interface StepFindings {
  kind: "error" | "warning"
  count: number
  messages: readonly string[]
}

export type DiffMark = "added" | "removed" | "changed"

const DIFF_MARKS: readonly DiffMark[] = ["added", "removed", "changed"]
const STRENGTH = { removed: 3, added: 2, changed: 1 } satisfies Record<DiffMark, number>

const asDiff = (kind: HighlightKind | undefined): DiffMark | null =>
  isOneOf(DIFF_MARKS, kind) ? kind : null

export function stepDiff(highlight: CanvasHighlight | null, stepId: string): DiffMark | null {
  return asDiff(highlight?.nodes.get(stepId)?.kind)
}

/** What changed on a step, for its tooltip ("~ description", "+ edges.next"). */
export function stepDiffMessages(
  highlight: CanvasHighlight | null,
  stepId: string,
): readonly string[] {
  const mark = highlight?.nodes.get(stepId)

  return mark && asDiff(mark.kind) ? (mark.messages ?? []) : []
}

/** The mark of a line that draws these exits (`<source>--<label>--<index>`), or null. */
export function lineDiff(
  highlight: CanvasHighlight | null,
  stepEdges: readonly string[],
): DiffMark | null {
  let best: DiffMark | null = null

  for (const id of stepEdges) {
    const mark = asDiff(highlight?.edges?.get(id))

    if (mark && (best === null || STRENGTH[mark] > STRENGTH[best])) best = mark
  }

  return best
}

/** A step's validation findings (the last validation's), or null. */
export function stepFindings(
  highlight: CanvasHighlight | null,
  stepId: string,
): StepFindings | null {
  const mark = highlight?.nodes.get(stepId)

  if (!mark || (mark.kind !== "error" && mark.kind !== "warning")) return null

  const count = mark.findings
    ? mark.findings.errors + mark.findings.warnings
    : (mark.messages?.length ?? 1)

  return { kind: mark.kind, count: Math.max(count, 1), messages: mark.messages ?? [] }
}

/** The steps with validation findings, in `order` (the steps as the canvas lists them). */
export function findingSteps(
  highlight: CanvasHighlight | null,
  order: readonly string[],
): string[] {
  return order.filter((id) => stepFindings(highlight, id) !== null)
}
