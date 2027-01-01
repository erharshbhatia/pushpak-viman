/**
 * "Duplicate this branch": the branch at a step copied in one undo step, hung on a free
 * way out of the step that leads into it, or left unattached (and the author told) when none is.
 */
import { useCallback } from "react"

import type { Point } from "@/entities/flow"
import { connectExit, incomingOf } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"

import type { Ask } from "./asks"
import { duplicateBranch, type Box } from "./duplicate-branch"
import { exitChoices, type ExitChoice } from "./exit-choices"
import type { Laid } from "./layout"
import type { FlowEditing } from "./use-flow-edits"
import type { Placement } from "./use-placement"

export interface BranchCopyInput {
  editing: FlowEditing | null
  spec: JsonObject
  laid: Laid | null
  /** The open drawing behind a closed-up view (stages collapsed in the automatic layout). */
  expanded: Laid | null
  placement: Placement
  nameOf: (id: string) => string
  /** The steps the toolbar's button acts on: the ones picked, else the one the drawer shows. */
  actedOn: () => string[]
  select: (stepId: string | null) => void
  clearPicks: () => void
  setAsk: (ask: Ask | null) => void
}

/** The free ways out of the step leading into a branch: where its copy can hang. */
export interface FreeExits {
  source: string
  free: ExitChoice[]
}

/** The branch-copy edits and the question they ask. */
export interface BranchCopy {
  /** Copy the branch at `step` (one undo step), attached to `to` when given. */
  copyBranch: (step: string, to: { source: string; label: string } | null) => void
  /** The free exits of the step that leads into `step`; null when none has one. */
  freeExits: (step: string) => FreeExits | null
  /** Ask where the copy hangs, or copy it unattached and say so. */
  startBranch: (step: string, at: Point) => void
  /** The toolbar's "Duplicate this branch" for the step picked. */
  duplicateBranchOfPicked: () => void
}

/** "Duplicate this branch", from the step menu or the toolbar. */
export function useBranchCopy(input: BranchCopyInput): BranchCopy {
  const { editing, spec, laid, expanded, nameOf, actedOn, select, clearPicks, setAsk } = input
  const { pinned } = input.placement
  const commit = editing?.commit

  const copyBranch = useCallback(
    (step: string, to: { source: string; label: string } | null) => {
      if (!commit) return

      const open = expanded ?? laid
      const boxes = new Map<string, Box>()

      for (const [id, p] of open?.nodes ?? []) boxes.set(id, { x: p.x, y: p.y, w: p.w, h: p.h })

      const made = duplicateBranch({ source: pinned(), rootId: step, nameOf, boxes })

      if (!made) return

      const next = to
        ? connectExit({
            spec: made.copy.spec,
            source: to.source,
            label: to.label,
            target: made.root,
          })
        : made.copy.spec

      commit({ spec: next, layout: made.copy.layout })
      select(made.root)
      clearPicks()
    },
    [commit, expanded, laid, pinned, nameOf, select, clearPicks],
  )

  const freeExits = useCallback(
    (step: string) => {
      if (!editing) return null

      for (const { source } of incomingOf(spec, step)) {
        const free = exitChoices({
          spec,
          stepId: source,
          catalog: editing.catalog,
          all: true,
        }).filter((c) => c.target === null)

        if (free.length > 0) return { source, free }
      }

      return null
    },
    [editing, spec],
  )

  const startBranch = useCallback(
    (step: string, at: Point) => {
      const where = freeExits(step)

      if (where) setAsk({ kind: "branch", at, step, source: where.source })
      else {
        // No step before it has a free way out: the copy has no way in until the author
        // connects it.
        copyBranch(step, null)
        setAsk({ kind: "note", at, text: "Copied. Connect it from a step with a free way out." })
      }
    },
    [freeExits, copyBranch, setAsk],
  )

  const duplicateBranchOfPicked = useCallback(() => {
    const [id] = actedOn()

    if (id) startBranch(id, { x: 240, y: 56 })
  }, [actedOn, startBranch])

  return { copyBranch, freeExits, startBranch, duplicateBranchOfPicked }
}
