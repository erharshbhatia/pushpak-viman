/**
 * The view moves to a step asked for once it is drawn (after any Fit the same drawing asks for),
 * centred in the canvas clear of what covers its right (the drawer, the views' strip).
 */
import type { ReactFlowInstance } from "@xyflow/react"
import { useEffect, type RefObject } from "react"

import type { Laid } from "./layout"
import type { PanTo } from "./use-show-step"

/** The zoom a step asked for is shown at, at least (and at most when zoomed in further). */
const FOCUS_ZOOM = { min: 1, max: 1.2 }
/** In a small canvas (`compact`): the steps around it show too. */
const COMPACT_ZOOM = { min: 0.7, max: 0.9 }

export interface PanToStepInput {
  flowRef: RefObject<ReactFlowInstance | null>
  stageRef: RefObject<HTMLDivElement | null>
  panTo: PanTo | null
  /** The last ask shown (`PanTo.n`). */
  panDoneRef: RefObject<number>
  laid: Laid | null
  /** React Flow is ready: a step asked for before then is shown now. */
  ready: boolean
  /** Screen px covered on the canvas's right. */
  covered: number
  compact: boolean
}

/** Pans to each new ask once its step is drawn. */
export function usePanToStep(input: PanToStepInput): void {
  const { flowRef, stageRef, panTo, panDoneRef, laid, ready, covered, compact } = input

  useEffect(() => {
    const inst = flowRef.current
    // The step's own drawing, else where it is drawn as an ending beside a step that leads to it.
    const box =
      panTo && laid
        ? (laid.nodes.get(panTo.stepId) ??
          [...laid.nodes.values()].find((p) => p.node.stepId === panTo.stepId))
        : undefined

    if (!ready || !panTo || panDoneRef.current === panTo.n || !inst || !box) return

    panDoneRef.current = panTo.n
    const range = compact ? COMPACT_ZOOM : FOCUS_ZOOM
    const zoom = Math.min(range.max, Math.max(range.min, inst.getZoom()))
    // Centred in the canvas as it is now: the side column may have just narrowed it, which React
    // Flow's own `setCenter` has not measured yet. The drawer and the views' strip on the right
    // are left out, so the step is not under them.
    const el = stageRef.current
    const width = el?.clientWidth ?? 0
    // On a canvas too narrow to leave it out, the step is kept in view instead.
    const w = Math.max(width - covered, Math.min(width, 160))
    const h = el?.clientHeight ?? 0
    const at = { x: box.x + box.w / 2, y: box.y + box.h / 2 }

    void inst.setViewport(
      { x: w / 2 - at.x * zoom, y: h / 2 - at.y * zoom, zoom },
      { duration: 300 },
    )
  }, [panTo, laid, ready, covered, compact, flowRef, stageRef, panDoneRef])
}
