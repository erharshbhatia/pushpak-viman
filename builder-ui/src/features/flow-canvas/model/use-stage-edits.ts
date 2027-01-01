/**
 * The author's stage edits on the draft: rename, merge with the next, split at a step,
 * move steps to a stage and re-suggest, written to `layout.stages` only.
 */
import { useMemo } from "react"

import type { FlowCopy } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"

import {
  mergeWithNextIn,
  moveToStageIn,
  renameStageIn,
  resuggestStages,
  splitStageIn,
} from "./flow-stages"
import type { Laid } from "./layout"
import { readingOrder } from "./stage-frames"
import type { FlowEditing, FlowEditsInput, StageEdits } from "./use-flow-edits"

export interface StageEditsInput {
  editing: FlowEditing | null
  layout: JsonObject | null
  copy: FlowCopy
  laid: Laid | null
  stages: FlowEditsInput["stages"]
  /** Lay out and Fit again (after a re-suggest). */
  refit: () => void
}

/**
 * The stage edits (null on a read-only canvas or without stages); an edit that changes nothing
 * is none.
 */
export function useStageEdits(input: StageEditsInput): StageEdits | null {
  const { editing, layout, copy, laid, stages: stagesNow, refit } = input
  const commit = editing?.commit

  return useMemo<StageEdits | null>(() => {
    if (!editing || !commit || !stagesNow) return null

    const { shown } = stagesNow
    // Left to right, then top to bottom, where the steps are drawn ("what follows it").
    const order = (id: string) => {
      const p = laid?.nodes.get(id)

      return p ? readingOrder(p) : Number.MAX_SAFE_INTEGER
    }
    // An edit that changes nothing is not an edit (no undo step, nothing to save).
    const apply = (next: FlowCopy) => {
      if (next !== copy) commit(next)
    }

    return {
      rename: (stageId, title) => apply(renameStageIn({ copy, shown, stageId, title })),
      merge: (stageId) => apply(mergeWithNextIn({ copy, shown, stageId })),
      split: (stageId, atStep) => apply(splitStageIn({ copy, shown, stageId, atStep, order })),
      moveTo: (stepIds, stageId) => apply(moveToStageIn({ copy, shown, stepIds, stageId })),
      resuggest: () => {
        apply(resuggestStages(copy))
        refit()
      },
      saved: Array.isArray(layout?.stages),
    }
  }, [editing, commit, stagesNow, laid, copy, layout, refit])
}
