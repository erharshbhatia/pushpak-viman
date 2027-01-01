/**
 * The Canvas tab's status line: how
 * many steps the canvas has now, recounted on every edit. Edge counts and how positions were
 * found are engine and layout words, so they are not shown; the node and edge counts stay on
 * the element as data attributes (`data-nodes`, `data-edges`) for tests and support.
 */

/** What the canvas holds now, counted on every edit. */
export interface CanvasCounts {
  nodes: number
  edges: number
  /** Nodes laid out automatically when drawn; null once the canvas has been edited. */
  autoPlaced: number | null
}

/** The status line: how many steps the canvas has. */
export function canvasStatus({ nodes }: CanvasCounts): string {
  if (nodes === 0) return "No steps yet"

  return `${nodes} ${nodes === 1 ? "step" : "steps"}`
}
