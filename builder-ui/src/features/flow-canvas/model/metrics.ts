/**
 * The quality bar, measured on the drawn geometry (layout.ts): node count, drawn lines per node,
 * crossings (all, and those touching the main path), overlaps between node boxes (shape plus
 * name) and between edge labels and boxes, and how straight the main path is.
 */
import type { Point } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"

import type { Box } from "./duplicate-branch"
import type { FlowModel } from "./flow-model"
import type { Laid } from "./layout"

/** The quality bar of one drawing: counts, crossings, overlaps, bends and the Fit zoom. */
export interface Metrics {
  steps: number
  drawnNodes: number
  stepNodes: number
  endNodes: number
  drawnEdges: number
  edgesPerNode: number
  edgesPerStep: number
  hiddenExits: number
  crossings: number
  spineCrossings: number
  overlaps: number
  labelOverlaps: number
  spineBends: number
  loopLines: number
  loopBadges: number
  width: number
  height: number
  /** The zoom "Fit" gives the canvas measured for (`CANVAS`, the 1600×1000 window, unless told). */
  fitZoom: number
}

interface OrientationInput {
  p: Point
  q: Point
  r: Point
}

/** Which side of the line p → q the point r is on (the sign), times the parallelogram's area. */
const orientation = ({ p, q, r }: OrientationInput) =>
  (q.x - p.x) * (r.y - p.y) - (q.y - p.y) * (r.x - p.x)

interface CrossInput {
  a: Point
  b: Point
  c: Point
  d: Point
}

function cross({ a, b, c, d }: CrossInput): boolean {
  const d1 = orientation({ p: c, q: d, r: a })
  const d2 = orientation({ p: c, q: d, r: b })
  const d3 = orientation({ p: a, q: b, r: c })
  const d4 = orientation({ p: a, q: b, r: d })

  return d1 * d2 < 0 && d3 * d4 < 0
}

/**
 * Whether two polylines cross, away from their ends (lines meeting at a shared node don't count).
 */
function crosses(p: Point[], q: Point[]): boolean {
  for (let i = 1; i < p.length; i++) {
    for (let j = 1; j < q.length; j++) {
      if (
        cross({
          a: defined(p[i - 1], "p[i - 1]"),
          b: defined(p[i], "p[i]"),
          c: defined(q[j - 1], "q[j - 1]"),
          d: defined(q[j], "q[j]"),
        })
      )
        return true
    }
  }

  return false
}

const intersects = (a: Box, b: Box) =>
  a.x < b.x + b.w - 1 && b.x < a.x + a.w - 1 && a.y < b.y + b.h - 1 && b.y < a.y + a.h - 1

/** Edge label pills: 10px text, about 5.6px a character, cut at LABEL_MAX. */
export const LABEL_CHAR = 5.6
/** The widest an edge label pill gets, in px. */
export const LABEL_MAX = 88

/** A step's name, in canvas px at 100%. */
export const NAME_PX = 13
/**
 * Zoomed out, names grow (up to 1.5×, two lines at most, the kind prefix dropped), so they stay
 * readable at Fit without growing past their own node's width.
 */
export function nameScaleAt(zoom: number): number {
  return zoom >= 0.75 ? 1 : Math.min(1.5, 0.75 / zoom)
}

/** Room kept free at the top of the canvas for the "If anything fails" panel. */
export const TOP_RESERVE = 56
/** The room a flow is fitted into, in screen px. */
export interface CanvasSize {
  width: number
  height: number
}

/** The canvas in a 1600×1000 window: minus the top bar and the panel's room. */
export const CANVAS: CanvasSize = { width: 1600, height: 1000 - 52 - TOP_RESERVE }
/** The margin Fit leaves on each side, of the flow's size: enough to see its edge, no more. */
const FIT_PADDING = 0.035

/**
 * Measured sizes are rounded down to this step, so a pixel of jitter never lays the flow out again.
 */
export const CANVAS_STEP = 20
/** Smaller than this, the canvas is not laid out for (it is still being drawn, or hidden). */
const CANVAS_MIN = 200

const roundToStep = (v: number) => Math.floor(v / CANVAS_STEP) * CANVAS_STEP

interface CanvasForInput {
  width: number
  height: number
}

/**
 * The room to lay a flow out for, from the canvas element's size:
 * the top reserve taken off, rounded down to `CANVAS_STEP`. Null while it is too small to be
 * the real canvas (not drawn yet, or hidden).
 */
export function canvasFor({ width, height }: CanvasForInput): CanvasSize | null {
  const size = { width: roundToStep(width), height: roundToStep(height - TOP_RESERVE) }

  return size.width < CANVAS_MIN || size.height < CANVAS_MIN ? null : size
}

interface FitZoomForInput {
  width: number
  height: number
  canvas?: CanvasSize
}

/** The zoom that fits a drawing of this size into `canvas`, with padding (5% to 100%). */
export function fitZoomFor({ width, height, canvas = CANVAS }: FitZoomForInput): number {
  const z = Math.min(
    canvas.width / (width * (1 + 2 * FIT_PADDING)),
    canvas.height / (height * (1 + 2 * FIT_PADDING)),
  )

  return Math.min(1, Math.max(0.05, z))
}

interface MeasureInput {
  model: FlowModel
  laid: Laid
  canvas?: CanvasSize
}

export function measure({ model, laid, canvas = CANVAS }: MeasureInput): Metrics {
  const placed = [...laid.nodes.values()]
  const boxes = placed.map((p) => ({ id: p.node.id, x: p.x, y: p.y, w: p.w, h: p.h }))
  let overlaps = 0

  for (let i = 0; i < boxes.length; i++)
    for (let j = i + 1; j < boxes.length; j++)
      if (intersects(defined(boxes[i], "boxes[i]"), defined(boxes[j], "boxes[j]"))) overlaps++

  let crossings = 0
  let spineCrossings = 0
  const lines = laid.edges

  for (let i = 0; i < lines.length; i++) {
    for (let j = i + 1; j < lines.length; j++) {
      const a = defined(lines[i], "lines[i]")
      const b = defined(lines[j], "lines[j]")
      const shared =
        a.edge.source === b.edge.source ||
        a.edge.target === b.edge.target ||
        a.edge.source === b.edge.target ||
        a.edge.target === b.edge.source

      if (shared) continue

      if (crosses(a.points, b.points)) {
        crossings++

        if (a.edge.spine || b.edge.spine) spineCrossings++
      }
    }
  }

  // Visible parts only: a node's shape and its name; an edge label's pill.
  const visible = placed.flatMap((p) => {
    const nameW = Math.min(p.nameW, p.node.name.length * 6.4 + 4)
    const nameLines = p.node.name.length * 6.4 > p.nameW ? 2 : 1

    return [
      { id: p.node.id, x: p.x + p.shape.x, y: p.y + p.shape.y, w: p.shape.w, h: p.shape.h },
      {
        id: p.node.id,
        x: p.x + (p.nameW - nameW) / 2,
        y: p.y + p.shape.h + 4,
        w: nameW,
        h: nameLines * 16,
      },
    ]
  })
  const pills = lines.flatMap((r) => {
    const { labelAt } = r
    const label = r.edge.label

    if (!labelAt || !label) return []

    const w = Math.min(LABEL_MAX, label.length * LABEL_CHAR + 10)
    const x = r.labelAlign === "start" ? labelAt.x : labelAt.x - w / 2

    return [{ id: r.edge.id, source: r.edge.source, x, y: labelAt.y - 7, w, h: 14 }]
  })
  let labelOverlaps = 0

  for (const pill of pills) {
    for (const b of visible) if (intersects(pill, b)) labelOverlaps++
  }

  for (let i = 0; i < pills.length; i++)
    for (let j = i + 1; j < pills.length; j++)
      if (intersects(defined(pills[i], "pills[i]"), defined(pills[j], "pills[j]"))) labelOverlaps++

  let spineBends = 0
  // Bends: consecutive main-path steps not on one line.
  const ordered = model.spine.flatMap((id) => {
    const p = laid.nodes.get(id)

    return p ? [p.y + p.shape.h / 2] : []
  })

  for (let i = 1; i < ordered.length; i++)
    if (Math.abs(defined(ordered[i], "ordered[i]") - defined(ordered[i - 1], "ordered[i - 1]")) > 1)
      spineBends++

  const stepNodes = placed.filter((p) => p.node.kind === "step").length
  const drawnEdges = lines.length

  return {
    steps: model.stepCount,
    drawnNodes: placed.length,
    stepNodes,
    endNodes: placed.length - stepNodes,
    drawnEdges,
    edgesPerNode: drawnEdges / Math.max(1, placed.length),
    edgesPerStep: drawnEdges / Math.max(1, stepNodes),
    hiddenExits: model.hiddenExits,
    crossings,
    spineCrossings,
    overlaps,
    labelOverlaps,
    spineBends,
    loopLines: lines.filter((r) => r.edge.loop).length,
    loopBadges: laid.loopBadges,
    width: Math.round(laid.width),
    height: Math.round(laid.height),
    fitZoom: fitZoomFor({ width: laid.width, height: laid.height, canvas }),
  }
}
