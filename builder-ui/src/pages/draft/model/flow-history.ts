/**
 * Undo and redo for the flow canvas: the draft session's working copy, step by step.
 * Every canvas edit goes through `commit`, which stores it with the session's `edit` (as Settings
 * and Scenarios do) and records the result; undo and redo put an earlier copy back the same way.
 * Moves, tidy up and every graph edit are steps alike. Built on `history.ts`.
 *
 * - The session derives what the author never types (connectors) on every edit, so the
 *   step recorded is the copy the session ends up with, not the one handed in.
 * - A change made elsewhere since the last step (a Settings edit) is recorded before the next
 *   canvas edit or undo, so undo never skips it and never undoes it silently with another step.
 * - A new main workflow's first step brings the closing cards V017 asks for, in the
 *   same step, so one undo takes both back.
 * - A reload or a merged save (`loadKey`) starts the history again.
 * - Typing in the side panel is not a step per key: commits with the same `group` (the
 *   panel passes `panel:<node>`) one after another fold into one step, so one undo takes back what
 *   was typed into one node; any other edit, an undo or a change made elsewhere starts a new step.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react"

import type { FlowCopy } from "@/entities/flow"
import { useLatest } from "@/shared/hooks/use-latest"
import { canonical } from "@/shared/lib/json"
import type { JsonValue } from "@/shared/lib/json"

import type { DraftPatch } from "./draft-session"
import { addExpiryEnding, needsExpiryEnding } from "./graph/expiry-ending"
import type { WorkingCopy } from "./graph/session"
import {
  amend,
  canRedo,
  canUndo,
  currentKey,
  record,
  redo as redoHistory,
  startHistory,
  undo as undoHistory,
  type History,
} from "./history"
import type { DraftSession } from "./session"

const keyOf = (copy: WorkingCopy) => canonical(copy)

/** What a canvas or panel edit stores: the document and layout, and the scenarios when it changes them (an id rename). */
export type FlowCommit = FlowCopy & { scenarios?: JsonValue[] }

/** Undo and redo over the working copy, and the commit every canvas edit goes through. */
export interface FlowHistory {
  /** Store `next` as one undo step; with `group`, folded into the last step when that had the same group. */
  commit: (next: FlowCommit, group?: string) => void
  undo: () => void
  redo: () => void
  canUndo: boolean
  canRedo: boolean
}

/**
 * How a commit is recorded: a new step, or folded into the last one (`amend`) when it continues
 * the same group. Two commits in one event (a new step, then the exit to it) settle as one copy:
 * the second keeps the first's pending kind.
 */
export function stepOfCommit(now: {
  pending: "record" | "amend" | null
  lastGroup: string | null
  canUndo: boolean
  group: string | undefined
}): "record" | "amend" {
  if (now.pending !== null) return now.pending

  return now.group !== undefined && now.lastGroup === now.group && now.canUndo ? "amend" : "record"
}

/** The flow canvas's history over the session's working copy; restarts on every reload. */
export function useFlowHistory(
  session: Pick<DraftSession, "working" | "edit" | "loadKey">,
): FlowHistory {
  const { working, edit, loadKey } = session
  const history = useRef<History<WorkingCopy> | null>(null)
  /** The load (`loadKey`) the history was started at. */
  const startedAt = useRef<number | null>(null)
  const latest = useLatest(working)
  const pending = useRef<"record" | "amend" | null>(null)
  /** The group of the last step recorded (null: none, or it was not grouped). */
  const lastGroup = useRef<string | null>(null)
  const [flags, setFlags] = useState({ undo: false, redo: false })

  const sync = useCallback((h: History<WorkingCopy>) => {
    const next = { undo: canUndo(h), redo: canRedo(h) }

    setFlags((f) => (f.undo === next.undo && f.redo === next.redo ? f : next))
  }, [])

  // A (re)load starts the history at the copy as loaded, once per load.
  useEffect(() => {
    if (startedAt.current === loadKey) return

    startedAt.current = loadKey
    history.current = startHistory({ key: keyOf(latest.current), state: latest.current })
    pending.current = null
    lastGroup.current = null
    sync(history.current)
  }, [loadKey, sync, latest])

  // The session's copy after a commit or a restore is the step (derived spec included).
  useEffect(() => {
    const how = pending.current
    const h = history.current

    if (!how && h && currentKey(h) !== keyOf(working)) {
      // A change made outside the canvas (a finding's one-click fix, Settings) is a step the
      // next undo takes back (`catchUp`), so undo is offered at once.
      setFlags((f) => (f.undo ? f : { ...f, undo: true }))
    }

    if (!how || !h) return

    pending.current = null
    history.current =
      how === "record"
        ? record({ history: h, key: keyOf(working), state: working })
        : amend({ history: h, key: keyOf(working), state: working })
    sync(history.current)
  }, [working, sync])

  const catchUp = useCallback(() => {
    const h = history.current

    if (h && currentKey(h) !== keyOf(latest.current)) {
      history.current = record({ history: h, key: keyOf(latest.current), state: latest.current })
      lastGroup.current = null
    }
  }, [latest])

  const commit = useCallback(
    (next: FlowCommit, group?: string) => {
      const settling = pending.current !== null

      if (!settling) catchUp()

      pending.current = stepOfCommit({
        pending: pending.current,
        lastGroup: lastGroup.current,
        canUndo: history.current !== null && canUndo(history.current),
        group,
      })
      lastGroup.current = group ?? null
      const spec = needsExpiryEnding(next.spec) ? addExpiryEnding(next.spec) : next.spec

      const patch: DraftPatch = { spec, layout: next.layout }

      if (next.scenarios) patch.scenarios = next.scenarios

      edit(patch)
    },
    [catchUp, edit],
  )

  const restore = useCallback(
    (step: { history: History<WorkingCopy>; state: WorkingCopy } | null) => {
      if (!step) return

      history.current = step.history
      sync(step.history)
      pending.current = "amend"
      lastGroup.current = null
      edit({ spec: step.state.spec, layout: step.state.layout, scenarios: step.state.scenarios })
    },
    [edit, sync],
  )

  const undo = useCallback(() => {
    catchUp()
    restore(history.current && undoHistory(history.current))
  }, [catchUp, restore])
  const redo = useCallback(
    () => restore(history.current && redoHistory(history.current)),
    [restore],
  )

  // One object while nothing in it changed, so the canvas's callbacks built on it stay put.
  return useMemo(
    () => ({ commit, undo, redo, canUndo: flags.undo, canRedo: flags.redo }),
    [commit, undo, redo, flags.undo, flags.redo],
  )
}
