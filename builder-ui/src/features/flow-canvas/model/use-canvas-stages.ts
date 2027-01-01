/**
 * The stages as the canvas draws them: a frame per stage (its title, steps, problems,
 * what follows, where it can split, and whether a shown path passes through it) and, zoomed out
 * below the stage view's zoom, one tile per stage. Tiles size their words by the zoom; elsewhere a
 * zoom does not redraw the stages.
 */
import { useCallback, useMemo } from "react"

import type { CanvasHighlight, Stage } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"

import type { CanvasStages } from "./drawn-elements"
import type { FlowModel } from "./flow-model"
import type { Laid } from "./layout"
import {
  problemsIn,
  readingOrder,
  STAGE_VIEW_ZOOM,
  stageTiles,
  type FlowFrame,
} from "./stage-frames"
import type { FrameView, StageActions, StageMark } from "./stage-nodes"
import { useZoomValue, type ZoomStore } from "./zoom"

export interface CanvasStagesInput {
  laid: Laid | null
  model: FlowModel | null
  shownStages: readonly Stage[]
  frames: readonly FlowFrame[]
  /** Findings per step (step id → count). */
  problems: ReadonlyMap<string, number>
  /** The shown path's marks. */
  marks: CanvasHighlight["path"] | null
  zoomStore: ZoomStore
  compact: boolean
  actions: StageActions
}

/** The stages to draw (null: none, or a compact canvas), and whether the stage view is on. */
export interface CanvasStagesView {
  stageView: boolean
  canvasStages: CanvasStages | null
}

/** The frames and tiles the canvas draws for the shown stages. */
export function useCanvasStages(input: CanvasStagesInput): CanvasStagesView {
  const { laid, model, shownStages, frames, problems, marks, zoomStore, compact } = input
  const stageActions = input.actions
  const stageMark = useCallback(
    (stageId: string): StageMark => {
      if (!marks) return "none"

      const stage = shownStages.find((s) => s.id === stageId)

      return stage?.nodes.some((id) => marks.nodes.has(id)) ? "run" : "dim"
    },
    [marks, shownStages],
  )
  const inStageView = (z: number) => shownStages.length > 0 && z < STAGE_VIEW_ZOOM && !compact
  const stageView = useZoomValue(zoomStore, inStageView)
  // Tiles size their words by the zoom; elsewhere a zoom must not redraw the stages.
  const tileZoom = useZoomValue(zoomStore, (z) => (inStageView(z) ? z : 1))
  const canvasStages = useMemo(() => {
    if (!laid || !model || shownStages.length === 0 || compact) return null

    const byId = new Map(shownStages.map((st) => [st.id, st]))
    const views: FrameView[] = frames.map((frame) => {
      // Only a stage's first frame has the menu; the others continue it.
      const stage = defined(byId.get(frame.stageId), "byId.get(frame.stageId)")
      const index = shownStages.indexOf(stage)
      const drawn = stage.nodes
        .flatMap((id) => {
          const p = laid.nodes.get(id)

          return p === undefined ? [] : [{ id, p }]
        })
        .toSorted((a, b) => readingOrder(a.p) - readingOrder(b.p))

      return {
        frame,
        title: stage.title,
        steps: stage.nodes.length,
        problems: problemsIn(stage, problems),
        next: shownStages[index + 1]?.title ?? null,
        splitAt: drawn.slice(1).map((x) => ({ id: x.id, name: model.names.get(x.id) ?? "A step" })),
        mark: stageMark(stage.id),
      }
    })

    return {
      frames: views,
      tiles: stageView ? stageTiles({ laid, model, frames, problems }) : null,
      zoom: tileZoom,
      problemsOf: (stageId: string) =>
        byId.has(stageId)
          ? problemsIn(defined(byId.get(stageId), "byId.get(stageId)"), problems)
          : 0,
      markOf: stageMark,
      actions: stageActions,
    }
  }, [
    laid,
    model,
    shownStages,
    frames,
    problems,
    stageMark,
    stageView,
    tileZoom,
    stageActions,
    compact,
  ])

  return { stageView, canvasStages }
}
