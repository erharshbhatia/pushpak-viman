/**
 * Copy, paste and duplicate on the flow canvas. The clipboard is process-wide: a copy
 * survives moving between drafts.
 */
import { useCallback } from "react"

import type { Point, CopiedNode } from "@/entities/flow"
import { copyOf, pasteCopied, type FlowCopy } from "@/entities/flow"

import type { FlowModel } from "./flow-model"
import type { Laid } from "./layout"
import type { FlowEditing } from "./use-flow-edits"
import type { Placement } from "./use-placement"

/** The process-wide clipboard: a copy survives moving between drafts. */
let clipboard: CopiedNode | null = null

export interface ClipboardInput {
  editing: FlowEditing | null
  copy: FlowCopy
  model: FlowModel | null
  laid: Laid | null
  centre: () => Point
  placement: Placement
  /** The steps a copy acts on: the ones picked, else the one the drawer shows. */
  actedOn: () => string[]
  select: (stepId: string | null) => void
  clearPicks: () => void
}

/** Copy (false: nothing to copy), paste beside the last copy, and duplicate (copy, then paste). */
export interface ClipboardEdits {
  copyStep: () => boolean
  paste: () => void
  duplicate: () => void
}

/** The clipboard's three edits; a paste is one undo step and selects the new step. */
export function useClipboard(input: ClipboardInput): ClipboardEdits {
  const { editing, copy, model, laid, centre, actedOn, select, clearPicks } = input
  const { spotNear, pinned } = input.placement
  const commit = editing?.commit

  const copyStep = useCallback((): boolean => {
    if (!editing) return false

    const [id] = actedOn()

    if (!id) return false

    const p = laid?.nodes.get(id)
    const clip = copyOf({
      copy,
      nodeId: id,
      forms: editing.forms,
      at: p ? { x: p.x, y: p.y } : centre(),
      name: model?.names.get(id),
    })

    if (clip) clipboard = clip

    return clip !== null
  }, [editing, actedOn, laid, copy, model, centre])

  const paste = useCallback(() => {
    if (!editing || !commit || !clipboard) return

    const at = spotNear({ x: clipboard.position.x + 40, y: clipboard.position.y + 40 })
    const names = new Set(model ? [...model.names.values()] : [])
    const made = pasteCopied({
      copy: pinned(),
      clip: clipboard,
      at,
      forms: editing.forms,
      takenNames: names,
    })

    clipboard = { ...clipboard, position: at }
    commit(made.copy)
    select(made.id)
    clearPicks()
  }, [editing, commit, spotNear, model, pinned, select, clearPicks])

  const duplicate = useCallback(() => {
    if (copyStep()) paste()
  }, [copyStep, paste])

  return { copyStep, paste, duplicate }
}
