/**
 * The draft's side column as one panel: the canvas's facts about the open step, handed
 * to the node editor panel (`features/flow-canvas/ui/ExitTags.tsx`) so each way out, name, kind and
 * close shows once. Pure: the drawer's compact read-out this replaces is gone.
 */
import { createElement } from "react"

import { nodesOf } from "@/entities/flow"
import type { StoryVocabulary } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"

import { describe, type Described } from "../model/describe"
import { groupOf, type FlowModel } from "../model/flow-model"
import type { DrawerEdits } from "../model/use-flow-edits"
import type { ExitTag, SideExtras } from "./ExitTags"
import { Icon, iconKey } from "./icons"

/** An ending (a Finish, a failed finish) is never the start of a flow. */
export function canBeStart(ending: boolean): boolean {
  return !ending
}

interface SideOfInput {
  stepId: string
  spec: JsonObject
  model: FlowModel
  vocabulary: StoryVocabulary
  edits: DrawerEdits | null | undefined
  onSelect: (stepId: string) => void
}

/** The side column's facts about step `stepId`: its icon, summary, badges, exits and actions. */
export function sideOf({
  stepId,
  spec,
  model,
  vocabulary,
  edits,
  onSelect,
}: SideOfInput): SideExtras {
  const node = nodesOf(spec).get(stepId)
  const type = node?.type ?? "UNKNOWN"
  const group = groupOf(type)
  const d: Pick<Described, "sentence" | "notes"> = node
    ? describe({ node, spec, vocabulary })
    : { sentence: "", notes: [] }
  const tags = new Map<string, ExitTag[]>()

  for (const e of model.exits.get(stepId) ?? []) {
    const list: ExitTag[] = []

    if (e.failure) list.push("failure")

    if (e.loop) list.push("loop")

    if (!e.drawnAs) list.push("not drawn")

    if (list.length) tags.set(e.label, list)
  }

  const reachedFrom = [...model.exits].flatMap(([from, list]) =>
    from === stepId
      ? []
      : list.flatMap((e) =>
          e.target === stepId
            ? [{ stepId: from, name: model.names.get(from) ?? from, words: e.words }]
            : [],
        ),
  )
  const stage = edits?.stage?.(stepId) ?? null
  const ending = model.endings.has(stepId)

  return {
    icon: createElement(Icon, { name: iconKey({ type, group, kind: "step" }), size: 20 }),
    tone: `g-${type === "FAIL" ? "fail" : group}`,
    summary: d.sentence,
    notes: d.notes,
    badges: [model.spine.includes(stepId) ? "on the main path" : "", ending ? "ending" : ""].filter(
      Boolean,
    ),
    tags,
    reachedFrom,
    onSelect,
    start:
      edits && canBeStart(ending)
        ? { isStart: edits.isStart(stepId), make: () => edits.makeStart(stepId) }
        : null,
    stage:
      edits && stage && stage.current !== null
        ? {
            current: stage.current,
            options: stage.options,
            move: (s) => edits.moveToStage({ stepId, stageId: s }),
          }
        : null,
  }
}
