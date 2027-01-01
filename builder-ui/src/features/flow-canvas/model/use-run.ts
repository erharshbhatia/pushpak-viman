/**
 * A shown test chat on the flow canvas: the marks on its steps, the card a hover or a click
 * shows, and the reused flow opened in place. Reads `highlight.run`; edits nothing.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react"

import {
  exitsOf,
  pathFromVisits,
  pathMarks,
  insideMarks,
  insideVisits,
  marksOf,
  upTo,
  type RunView,
  type RunVisit,
  hasNode,
  specHeader,
} from "@/entities/flow"
import type { StoryVocabulary } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"

import { useInside } from "../api/use-inside"
import type { CanvasInside, CanvasRun, RunStep } from "./drawn-elements"
import type { FlowModel } from "./flow-model"
import type { Laid } from "./layout"
import type { ShownRunCard } from "./run-card"
import type { Rect } from "./stage-frames"

const HEAD = 34
const PAD = 28
/** Room between a step and the frame of the flow it runs. */
const DROP = 26
const HOVER_MS = 120

type Shown = RunStep & { pinned: boolean }

/** What a shown run adds to the canvas: its marks and handlers, and the card over the page. */
export interface RunLayer {
  canvas: CanvasRun | null
  /** The card to draw over the page (`ui/RunCard.tsx`), or null for none. */
  card: ShownRunCard | null
}

const NO_RUN: RunLayer = { canvas: null, card: null }

/** The card a hover leads to: a pinned card stays, else the step asked about (or none). */
function nextShown(now: Shown | null, asked: RunStep | null): Shown | null {
  if (now?.pinned) return now

  return asked ? { ...asked, pinned: false } : null
}

export interface RunOptions {
  run: RunView | null
  spec: JsonObject
  model: FlowModel | null
  laid: Laid | null
  vocabulary: StoryVocabulary
  /** Open a step's own details; left out, the card offers none. */
  onOpenStep?: ((stepId: string) => void) | undefined
  /** A flow was opened in place: bring its frame into view. */
  onInsideDrawn?: ((frame: Rect) => void) | undefined
  /** Whether reused flows may be opened in place. */
  canOpen: boolean
}

/** A shown test chat on the canvas: the marks on its steps, its card, and flows opened in place. */
export function useRun(options: RunOptions): RunLayer {
  const { run, spec, model, laid, vocabulary, onOpenStep, onInsideDrawn, canOpen } = options
  const [shown, setShown] = useState<Shown | null>(null)
  const [asked, setAsked] = useState<RunStep | null>(null)
  const [openHost, setOpenHost] = useState<string | null>(null)

  // A hover shows its card after a beat, so moving across the canvas does not flicker.
  useEffect(() => {
    const timer = window.setTimeout(
      () => setShown((now) => nextShown(now, asked)),
      asked ? HOVER_MS : 0,
    )

    return () => window.clearTimeout(timer)
  }, [asked])

  const marks = useMemo(() => (run ? marksOf(run) : null), [run])
  const depth = run?.own[0]?.depth ?? 0
  const hosts = useMemo(() => {
    const out = new Set<string>()

    if (!run || !marks || !canOpen) return out

    for (const id of marks.keys())
      if (upTo(insideVisits(run.report, { nodeId: id, depth }), run.until).length) out.add(id)

    return out
  }, [run, marks, depth, canOpen])
  const host = openHost !== null && hosts.has(openHost) ? openHost : null
  const within = useMemo(
    () => (run && host ? insideVisits(run.report, { nodeId: host, depth }) : []),
    [run, host, depth],
  )
  // The version the run went into, as the run names it (a draft may stand in for another).
  const ref = within.at(-1)?.graph ?? null
  const { flow } = useInside(ref, vocabulary)

  const inside = useMemo<CanvasInside | null>(() => {
    const at = host ? laid?.nodes.get(host) : undefined

    if (!run || !host || !flow || !at) return null

    const visits = upTo(
      within.filter((v) => v.graph === flow.ref),
      run.until,
    )
    const { nodes, edges } = pathMarks(
      pathFromVisits({ spec: flow.spec, visits, exits: exitsOf(flow.spec, vocabulary) }),
    )
    const drawn = flow.arranged.laid
    const x = at.x + at.shape.x - PAD
    const y = at.y + at.h + DROP
    const title = specHeader(flow.spec).title

    return {
      host,
      title: title || flow.ref,
      laid: drawn,
      x,
      y,
      width: drawn.width + 2 * PAD,
      height: drawn.height + HEAD + 2 * PAD,
      origin: { x: x + PAD - drawn.x0, y: y + HEAD + PAD - drawn.y0 },
      marks: insideMarks(run, visits),
      nodes,
      edges,
      entry: flow.arranged.model.entry || null,
    }
  }, [run, host, flow, laid, within, vocabulary])

  // Opened: its frame comes into view once it is drawn (once per opening).
  const drawnHost = useRef<string | null>(null)

  useEffect(() => {
    if (!host) drawnHost.current = null

    if (!inside || inside.host === drawnHost.current) return

    drawnHost.current = inside.host
    const above = DROP * 4

    onInsideDrawn?.({
      x: inside.x,
      y: inside.y - above,
      width: inside.width,
      height: inside.height + above,
    })
  }, [host, inside, onInsideDrawn])

  const close = useCallback(() => setShown(null), [])
  const pin = useCallback((step: RunStep) => setShown({ ...step, pinned: true }), [])
  const openInside = useCallback((stepId: string | null) => {
    setShown(null)
    setOpenHost(stepId)
  }, [])
  const canvas = useMemo<CanvasRun | null>(
    () =>
      marks && {
        marks,
        hosts,
        openHost: host,
        inside,
        onInside: openInside,
        onHover: setAsked,
        onPin: pin,
      },
    [marks, hosts, host, inside, openInside, pin],
  )

  if (!run || !model || !marks) return NO_RUN

  const inFlow = shown?.host ? flow?.arranged.model : model
  const markSource = shown?.host ? inside?.marks : marks
  const mark = shown ? markSource?.get(shown.stepId) : undefined
  const leftBy = (visit: RunVisit): string | null => {
    if (!visit.edge_label || !inFlow) return null

    const exit = inFlow.exits
      .get(visit.node_id)
      ?.find(
        (e) => e.label === visit.edge_label && (!visit.to_node_id || e.target === visit.to_node_id),
      )
    const to = visit.to_node_id ? (inFlow.names.get(visit.to_node_id) ?? visit.to_node_id) : null
    const words = exit?.words ?? visit.edge_label

    return to ? `${words} → ${to}` : words
  }
  const openStep =
    shown && onOpenStep && !shown.host && hasNode(spec, shown.stepId)
      ? () => {
          close()
          onOpenStep(shown.stepId)
        }
      : undefined
  const card: ShownRunCard | null =
    shown && mark
      ? {
          key: `${shown.host ?? ""}/${shown.stepId}`,
          content: {
            target: {
              name: inFlow?.names.get(shown.stepId) ?? shown.stepId,
              mark,
              anchor: shown.anchor,
              pinned: shown.pinned,
            },
            report: run.report,
            until: run.until,
            leftBy,
            onClose: close,
            onOpenStep: openStep,
          },
        }
      : null

  return { canvas, card }
}
