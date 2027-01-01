/** What the side column changes on the draft: the start step and "Move to stage…". */
import { useMemo } from "react"

import { makeStart, type FlowCopy } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"

import { moveToStageIn } from "./flow-stages"
import type { DrawerEdits, FlowEditing, FlowEditsInput } from "./use-flow-edits"

export interface DrawerEditsInput {
  editing: FlowEditing | null
  spec: JsonObject
  layout: JsonObject | null
  copy: FlowCopy
  stages: FlowEditsInput["stages"]
}

/** The side column's edits (null on a read-only canvas), each one undo step. */
export function useDrawerEdits(input: DrawerEditsInput): DrawerEdits | null {
  const { editing, spec, layout, copy, stages: stagesNow } = input
  const commit = editing?.commit

  return useMemo<DrawerEdits | null>(() => {
    if (!editing || !commit) return null

    return {
      makeStart: (stepId) => commit({ spec: makeStart(spec, stepId), layout }),
      isStart: (stepId) => spec.entry === stepId,
      stage: stagesNow
        ? (stepId) => ({
            current: stagesNow.byStep.get(stepId) ?? null,
            options: stagesNow.shown.map((st) => ({ id: st.id, title: st.title })),
          })
        : null,
      moveToStage: ({ stepId, stageId }) => {
        const next = stagesNow
          ? moveToStageIn({ copy, shown: stagesNow.shown, stepIds: [stepId], stageId })
          : copy

        if (next !== copy) commit(next)
      },
    }
  }, [editing, commit, spec, layout, stagesNow, copy])
}
