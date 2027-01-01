/**
 * The flow laid out for the canvas (model → rows → ELK, `arrange.ts`), run again when the
 * document, a display choice, the collapsed stages or the room change. While editing, a change is
 * drawn once it settles, so typing in the panel is not an ELK run per key.
 */
import { useEffect, useMemo, useRef, type RefObject } from "react"

import type { Point, StoryVocabulary } from "@/entities/flow"
import { flowPositions } from "@/entities/flow"
import { parseJson, type JsonObject } from "@/shared/lib/json"

import { arrange, type Arranged, type RowsChoice } from "./arrange"
import type { BarLayout } from "./canvas-bar"
import { savedStages } from "./flow-stages"
import type { CanvasSize } from "./metrics"
import type { FitRequest } from "./use-fit-request"

/**
 * While editing, a document change is drawn once it settles (typing in the panel is not an ELK
 * run per key).
 */
const SETTLE_MS = 120

/** What a drawing shows: the flow's steps, and the steps and lines drawn. */
export interface FlowCanvasSummary {
  steps: number
  drawnNodes: number
  drawnEdges: number
}

/** What laying the flow out reads, and where it puts the result. */
export interface ArrangeInput {
  spec: JsonObject
  vocabulary: StoryVocabulary
  /** The draft's layout: steps placed by hand keep their spot. */
  layout: JsonObject | null
  showAll: boolean
  choice: BarLayout
  collapsed: ReadonlySet<string>
  /** Fits asked for while rendering, counted; `fitSeen` is the last one applied. */
  fitAsked: number
  fitSeenRef: RefObject<number>
  /** Asks for a fit once the next arrangement is drawn. */
  fitRequest: FitRequest
  editable: boolean
  /** The measured room (`useCanvasRoom`). */
  room: string | null
  reportedRef: RefObject<((summary: FlowCanvasSummary) => void) | undefined>
  setArranged: (arranged: Arranged) => void
  setError: (error: string | null) => void
}

/** The hand placements the drawing keeps, and the room it was laid out for. */
export interface ArrangeResult {
  stored: ReadonlyMap<string, Point>
  /** Placed steps decide the drawing; one ELK run then places the rest. */
  placedByHand: boolean
  /** The room key the layout used: "placed" for a drawing placed by hand, else the room. */
  roomKey: string | null
}

/** The canvas size a room key names ("1220x820"), or undefined (assume a 1600×1000 window). */
/** The room the layout is for: none yet, "placed" for a drawing placed by hand, else the room. */
function roomKeyOf(room: string | null, placedByHand: boolean): string | null {
  if (room === null) return null

  return placedByHand ? "placed" : room
}

function sizeOf(key: string): CanvasSize | undefined {
  const m = /^(\d+)x(\d+)$/.exec(key)

  return m ? { width: Number(m[1]), height: Number(m[2]) } : undefined
}

/** Lays the flow out whenever what it depends on changes, and reports each drawing. */
export function useArrange(input: ArrangeInput): ArrangeResult {
  const { spec, vocabulary, layout: layoutDoc, showAll, choice: layout, collapsed } = input
  const { fitAsked, fitSeenRef, fitRequest, editable, room, reportedRef, setArranged, setError } =
    input
  const stored = useMemo(() => flowPositions(layoutDoc), [layoutDoc])
  // Placed steps decide the drawing; one ELK run then places the rest (no row search needed).
  const placedByHand = stored.size > 0
  // The saved stages, by value: a move must not lay the flow out again.
  const savedKey = useMemo(() => JSON.stringify(savedStages(layoutDoc)), [layoutDoc])
  // Read back through the same parser, so the value is checked, not assumed.
  const saved = useMemo(() => savedStages({ stages: parseJson(savedKey) }), [savedKey])

  const drawnOnce = useRef(false)
  // A drawing placed by hand is never laid out again for the room (its positions are stored).
  const roomKey = roomKeyOf(room, placedByHand)
  const roomSeen = useRef<string | null>(null)

  useEffect(() => {
    if (roomKey === null) return undefined

    let live = true
    // A new room (a resize) fits the new arrangement again; placing a step by hand does not.
    const before = roomSeen.current

    if (before !== null && before !== "placed" && roomKey !== "placed" && before !== roomKey)
      fitRequest.ask()

    roomSeen.current = roomKey
    const canvas = sizeOf(roomKey)

    // A Fit asked for while rendering applies to the arrangement this run draws.
    if (fitAsked !== fitSeenRef.current) {
      fitSeenRef.current = fitAsked
      fitRequest.ask()
    }

    const rows: RowsChoice = layout === "line" ? 1 : "auto"
    const show = (a: Arranged) => {
      if (!live) return

      drawnOnce.current = true
      setError(null)
      setArranged(a)
      reportedRef.current?.({
        steps: a.metrics.steps,
        drawnNodes: a.metrics.drawnNodes,
        drawnEdges: a.metrics.drawnEdges,
      })
    }
    const run = () =>
      arrange({
        spec,
        vocabulary,
        options: { showAll, rows, saved, collapsed, placed: placedByHand, canvas },
      })
        .then(show)
        .catch((cause: unknown) => {
          if (live) setError(String(cause))
        })
    const timer = setTimeout(() => void run(), drawnOnce.current && editable ? SETTLE_MS : 0)

    return () => {
      live = false
      clearTimeout(timer)
    }
  }, [
    spec,
    vocabulary,
    showAll,
    layout,
    placedByHand,
    saved,
    collapsed,
    fitAsked,
    editable,
    roomKey,
    reportedRef,
    fitSeenRef,
    fitRequest,
    setArranged,
    setError,
  ])

  return { stored, placedByHand, roomKey }
}
