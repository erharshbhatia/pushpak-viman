/**
 * What is drawn from an arrangement: the laid-out flow with the author's placements pinned, its
 * stages and their frames, and the stages still collapsed (those that went are dropped).
 */
import { useMemo } from "react"

import type { Point, Stage } from "@/entities/flow"

import type { Arranged } from "./arrange"
import type { FlowModel } from "./flow-model"
import type { Laid } from "./layout"
import { pinLaid } from "./positions"
import {
  boundsWith,
  keepCollapsed,
  stageFrames,
  stageOfStep,
  type FlowFrame,
  type Rect,
} from "./stage-frames"

export interface Drawing {
  laid: Laid | null
  model: FlowModel | null
  /** The stages shown (saved or suggested); none on a flow drawn without them. */
  shownStages: readonly Stage[]
  /** Step id → its stage's id. */
  byStep: ReadonlyMap<string, string>
  frames: readonly FlowFrame[]
  /** The whole drawing with its frames, for Fit. */
  bounds: Rect | null
  /** The collapsed stages that are still shown. */
  collapsedNow: ReadonlySet<string>
}

interface UseDrawingInput {
  arranged: Arranged | null
  stored: ReadonlyMap<string, Point>
  collapsed: ReadonlySet<string>
}

/**
 * The drawing derived from the last arrangement, the stored placements and the collapsed
 * stages.
 */
export function useDrawing({ arranged, stored, collapsed }: UseDrawingInput): Drawing {
  const laid = useMemo(
    () => (arranged ? pinLaid({ laid: arranged.laid, model: arranged.model, stored }) : null),
    [arranged, stored],
  )
  const model = arranged?.model ?? null
  const shownStages = useMemo<readonly Stage[]>(
    () => (arranged?.staged ? arranged.model.flowStages : []),
    [arranged],
  )
  const byStep = useMemo(() => (model ? stageOfStep(model) : new Map<string, string>()), [model])
  const frames = useMemo(
    () => (laid && model && arranged?.staged ? stageFrames(laid, model) : []),
    [laid, model, arranged],
  )
  const bounds = useMemo(() => (laid ? boundsWith(laid, frames) : null), [laid, frames])

  // Stages that went (merged, re-suggested) are no longer collapsed.
  const collapsedNow = useMemo(
    () => keepCollapsed(collapsed, shownStages),
    [collapsed, shownStages],
  )

  return { laid, model, shownStages, byStep, frames, bounds, collapsedNow }
}
