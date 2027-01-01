/**
 * Stage edits on the working document, in the style of
 * `entities/flow/model/flow-edits.ts`: each takes `{spec, layout}` and returns the next one, for
 * the draft session's `edit` (one undo step). Stages live in `layout.stages` only, so the spec is
 * returned as the same object and its checksum never changes.
 *
 * - The canvas shows the suggestion until the author changes a stage; only then is
 *   `layout.stages` written (an edit that changes nothing writes nothing).
 * - "Re-suggest stages" drops `layout.stages`, so the suggestion shows again.
 * - Every other key of the layout (positions, `notes`, `sections`) is kept as it is.
 */
import {
  LAYOUT_DIRECTION,
  LAYOUT_FORMAT,
  readExtras,
  mergeWithNext,
  moveToStage,
  renameStage,
  sameStages,
  splitStage,
  type Stage,
} from "@/entities/flow"
import type { FlowCopy } from "@/entities/flow"
import { asObject, type JsonObject } from "@/shared/lib/json"

/** The author's saved stages, or null when the canvas shows the suggestion. */
export function savedStages(layout: JsonObject | null | undefined): Stage[] | null {
  return readExtras(layout).stages ?? null
}

/** `layout` with `layout.stages` set (or removed for null/empty); nothing else touched. */
export function withStages(
  layout: JsonObject | null,
  stages: readonly Stage[] | null,
): JsonObject | null {
  if (!stages?.length) {
    if (!layout || !("stages" in layout)) return layout

    const { stages: _gone, ...rest } = layout

    return rest
  }

  const base: JsonObject = layout ?? {
    format: LAYOUT_FORMAT,
    direction: LAYOUT_DIRECTION,
    nodes: {},
  }

  return {
    ...asObject(base),
    stages: stages.map((s) => ({ id: s.id, title: s.title, nodes: [...s.nodes] })),
  }
}

interface WriteStagesInput {
  copy: FlowCopy
  shown: readonly Stage[]
  next: readonly Stage[]
}

/** `next` stored as the author's stages, unless it says what `shown` says (then no edit). */
export function writeStages({ copy, shown, next }: WriteStagesInput): FlowCopy {
  if (sameStages(shown, next)) return copy

  return { spec: copy.spec, layout: withStages(copy.layout, next) }
}

interface RenameStageInInput {
  copy: FlowCopy
  shown: readonly Stage[]
  stageId: string
  title: string
}

/** A stage renamed; a blank name keeps the old one. */
export function renameStageIn({ copy, shown, stageId, title }: RenameStageInInput): FlowCopy {
  return writeStages({ copy, shown, next: renameStage({ stages: shown, id: stageId, title }) })
}

interface MoveToStageInInput {
  copy: FlowCopy
  shown: readonly Stage[]
  stepIds: readonly string[]
  stageId: string
}

/** Steps moved into another stage (at its end); a stage left empty goes. */
export function moveToStageIn({ copy, shown, stepIds, stageId }: MoveToStageInInput): FlowCopy {
  let next: Stage[] = [...shown]

  for (const id of stepIds) next = moveToStage({ stages: next, nodeId: id, stageId })

  return writeStages({ copy, shown, next })
}

interface SplitStageInInput {
  copy: FlowCopy
  shown: readonly Stage[]
  stageId: string
  atStep: string
  order: (stepId: string) => number
}

/** "Start a new stage at": `atStep` and the steps after it (by `order`) form a new stage. */
export function splitStageIn({ copy, shown, stageId, atStep, order }: SplitStageInInput): FlowCopy {
  return writeStages({
    copy,
    shown,
    next: splitStage({ stages: shown, stageId, atNode: atStep, order }),
  })
}

interface MergeWithNextInInput {
  copy: FlowCopy
  shown: readonly Stage[]
  stageId: string
}

/** A stage merged with the one after it (the first keeps its name). */
export function mergeWithNextIn({ copy, shown, stageId }: MergeWithNextInInput): FlowCopy {
  return writeStages({ copy, shown, next: mergeWithNext(shown, stageId) })
}

/** "Re-suggest stages": the saved stages forgotten. */
export function resuggestStages(copy: FlowCopy): FlowCopy {
  const layout = withStages(copy.layout, null)

  return layout === copy.layout ? copy : { spec: copy.spec, layout }
}
