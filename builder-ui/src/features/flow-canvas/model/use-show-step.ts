/**
 * Showing a step: its stage opens first when it is collapsed (the
 * automatic layout then closes up, so it fits again), then it is selected and the view moves to it
 * once it is drawn. A step asked for from outside (`focus`) is shown once the flow is drawn, and a
 * shown path, asked to, opens the collapsed stages it passes through.
 */
import { useCallback, useState, type Dispatch, type SetStateAction } from "react"

import type { CanvasHighlight, Stage } from "@/entities/flow"

import type { Arranged } from "./arrange"
import { hiddenIn } from "./stage-frames"

/** A step to open and bring into view (null: close what is open); a new `key` asks again. */
export interface FlowFocus {
  stepId: string | null
  key: string | number
  /** Move the view to it (default); false only selects it. */
  pan?: boolean
  /** Select it (default); false only moves the view to it. */
  select?: boolean
}

/** A step to bring into view once it is drawn; `n` counts the asks. */
export interface PanTo {
  stepId: string
  n: number
  select: boolean
}

/** Collapse or open stages, then Fit, keep the view, or zoom to a stage. */
export type SetCollapsedView = (
  next: ReadonlySet<string>,
  then: "fit" | "keep" | { zoomTo: string },
) => void

export interface ShowStepInput {
  arranged: Arranged | null
  shownStages: readonly Stage[]
  collapsedNow: ReadonlySet<string>
  setCollapsedView: SetCollapsedView
  setCollapsed: (collapsed: ReadonlySet<string>) => void
  setSelected: (stepId: string | null) => void
  setPanTo: Dispatch<SetStateAction<PanTo | null>>
  setFitAsked: Dispatch<SetStateAction<number>>
  placedByHand: boolean
  /** A step asked for from outside (a finding, a step just made elsewhere). */
  focus: FlowFocus | null
  /** The shown path's marks, and whether it opens the stages it passes through. */
  marks: NonNullable<CanvasHighlight["path"]> | null
  openOnPath: boolean
}

/** Show a step from the canvas (`openStep`) or from outside it (`bringIntoView`). */
export interface ShowStep {
  /** Open a step: its stage opens first when it is collapsed. */
  openStep: (stepId: string | null) => void
  /**
   * Show a step asked for: its stage opens, it is selected (unless not), the view pans (if
   * asked).
   */
  bringIntoView: (input: BringIntoViewInput) => void
}

export interface BringIntoViewInput {
  asked: string | null
  pan: boolean
  select?: boolean
}

/** Opens steps and their stages, following `focus` and a shown path as they change. */
export function useShowStep(input: ShowStepInput): ShowStep {
  const { arranged, shownStages, collapsedNow, setCollapsedView, setCollapsed } = input
  const { setSelected, setPanTo, setFitAsked, placedByHand, focus, marks, openOnPath } = input
  const openStep = useCallback(
    (stepId: string | null) => {
      const stage = stepId
        ? hiddenIn({ stepId, stages: shownStages, collapsed: collapsedNow })
        : null

      if (stage) setCollapsedView(new Set([...collapsedNow].filter((id) => id !== stage)), "keep")

      setSelected(stepId)
    },
    [shownStages, collapsedNow, setCollapsedView, setSelected],
  )

  const bringIntoView = ({ asked, pan, select = true }: BringIntoViewInput) => {
    const stage = asked
      ? hiddenIn({ stepId: asked, stages: shownStages, collapsed: collapsedNow })
      : null

    if (stage) {
      setCollapsed(new Set([...collapsedNow].filter((id) => id !== stage)))

      if (!placedByHand) setFitAsked((n) => n + 1)
    }

    if (select) setSelected(asked)

    if (asked && pan) setPanTo((now) => ({ stepId: asked, n: (now?.n ?? 0) + 1, select }))
  }
  const [seenFocus, setSeenFocus] = useState<string | number | null>(null)

  if (arranged && focus && focus.key !== seenFocus) {
    setSeenFocus(focus.key)
    bringIntoView({ asked: focus.stepId, pan: focus.pan !== false, select: focus.select !== false })
  }

  const [seenPath, setSeenPath] = useState<{ marks: typeof marks; open: boolean }>({
    marks: null,
    open: false,
  })

  if (arranged && (seenPath.marks !== marks || seenPath.open !== openOnPath)) {
    setSeenPath({ marks, open: openOnPath })
    const passed =
      marks && openOnPath
        ? shownStages.filter(
            (st) => collapsedNow.has(st.id) && st.nodes.some((id) => marks.nodes.has(id)),
          )
        : []

    if (passed.length) {
      setCollapsed(new Set([...collapsedNow].filter((id) => !passed.some((st) => st.id === id))))

      if (!placedByHand) setFitAsked((n) => n + 1)
    }
  }

  return { openStep, bringIntoView }
}
