/**
 * Where the author's placed steps go: the computed layout, with every step that has a
 * stored flow position (`layout.nodes.<id>.flow`, `entities/flow/model/flow-edits.ts`) moved
 * there. Pure.
 *
 * - Stored positions win; the computed layout places only the steps that have none.
 * - A repeated ending or a jump marker belongs to the step it sits next to, so it moves with it.
 * - A step without a position in a drawing that has placed steps goes to the right of the step
 *   that leads to it (else where the layout put it), then down to the nearest free spot, so it
 *   never lands on another step.
 * - A collapsed stage's card goes to the top left of where its steps are stored.
 * - Lines are drawn again from the new positions: forward lines as curves, lines going back as
 *   a curve underneath (or a "↺ back to" badge when they would run far back). The rows' boxes
 *   are dropped: once steps are placed by hand the rows no longer describe the drawing.
 */
import { freeSpot, type NodeLike } from "@/entities/flow"
import type { Point } from "@/entities/flow"

import type { FlowModel } from "./flow-model"
import { forwardCurve, LOOP_SPAN, underCurve, type Laid, type Placed, type Routed } from "./layout"

/** Room left to the right of a source for a step placed next to it. */
const NEXT_GAP = 48

/** The step a marker or jump node sits next to (`<ending>~<source>`, `jump:<step>~<source>`). */
export function ownerOf(canvasId: string): string | null {
  const cut = canvasId.lastIndexOf("~")

  return cut < 0 ? null : canvasId.slice(cut + 1)
}

const boxOf = (p: Placed): NodeLike => ({
  id: p.node.id,
  position: { x: p.x, y: p.y },
  measured: { width: p.w, height: p.h },
  data: {},
})

/** The canvas ids a stored position applies to: drawn steps and single endings, by step id. */
function movable(p: Placed): boolean {
  return p.node.kind === "step" || p.node.kind === "end"
}

interface PinLaidInput {
  laid: Laid
  model: FlowModel
  stored: ReadonlyMap<string, Point>
}

/** `laid` with the stored positions applied, the other nodes placed round them, lines redrawn. */
export function pinLaid({ laid, model, stored }: PinLaidInput): Laid {
  if (stored.size === 0) return laid

  const nodes = new Map<string, Placed>()
  const delta = new Map<string, Point>()

  // 1. Placed steps at their stored spots.
  for (const [id, p] of laid.nodes) {
    const at = movable(p) ? stored.get(p.node.stepId) : undefined

    if (!at) continue

    delta.set(id, { x: at.x - p.x, y: at.y - p.y })
    nodes.set(id, {
      ...p,
      x: at.x,
      y: at.y,
      node: { ...p.node, loopBadges: [] },
      outputs: [...p.outputs],
    })
  }

  // 1b. A collapsed stage's card: at the top left of where its steps are stored, on a
  // free spot (nothing else moves: collapsing never changes a stored position).
  for (const [id, p] of laid.nodes) {
    if (p.node.kind !== "stage") continue

    const spots = (p.node.card?.steps ?? []).flatMap((s) => {
      const spot = stored.get(s)

      return spot === undefined ? [] : [spot]
    })
    const anchor = spots.length
      ? { x: Math.min(...spots.map((s) => s.x)), y: Math.min(...spots.map((s) => s.y)) }
      : { x: p.x, y: p.y }
    const at = freeSpot({
      start: anchor,
      size: { width: p.w, height: p.h },
      others: [...nodes.values()].map(boxOf),
    })

    delta.set(id, { x: at.x - p.x, y: at.y - p.y })
    nodes.set(id, {
      ...p,
      x: at.x,
      y: at.y,
      node: { ...p.node, loopBadges: [] },
      outputs: [...p.outputs],
    })
  }

  // 2. Steps without a spot: next to the step that leads to them, never on another step.
  const sourceOf = new Map<string, string>()

  for (const e of model.edges) if (!sourceOf.has(e.target)) sourceOf.set(e.target, e.source)

  for (const [id, p] of laid.nodes) {
    if (nodes.has(id) || !movable(p)) continue

    const from = nodes.get(sourceOf.get(id) ?? "")
    const start = from ? { x: from.x + from.w + NEXT_GAP, y: from.y } : { x: p.x, y: p.y }
    const others = [...nodes.values()].map(boxOf)
    const at = freeSpot({ start, size: { width: p.w, height: p.h }, others })

    delta.set(id, { x: at.x - p.x, y: at.y - p.y })
    nodes.set(id, {
      ...p,
      x: at.x,
      y: at.y,
      node: { ...p.node, loopBadges: [] },
      outputs: [...p.outputs],
    })
  }

  // 3. Markers and jumps follow the step they belong to.
  for (const [id, p] of laid.nodes) {
    if (nodes.has(id)) continue

    const d = delta.get(ownerOf(id) ?? "") ?? { x: 0, y: 0 }

    nodes.set(id, {
      ...p,
      x: p.x + d.x,
      y: p.y + d.y,
      node: { ...p.node, loopBadges: [] },
      outputs: [...p.outputs],
    })
  }

  const { edges, loopBadges } = routeFree(model, nodes)

  return { ...bounds(nodes, edges), nodes, edges, rows: [], loopBadges }
}

/** Every line again from where its ends are now. */
function routeFree(
  model: FlowModel,
  nodes: ReadonlyMap<string, Placed>,
): { edges: Routed[]; loopBadges: number } {
  const edges: Routed[] = []
  let loopBadges = 0

  for (const e of model.edges) {
    const s = nodes.get(e.source)
    const t = nodes.get(e.target)

    if (!s || !t) continue

    const dy = s.outputs.find((o) => o.edgeId === e.id)?.dy ?? s.shape.h / 2
    const sx = s.x + s.shape.x + s.shape.w
    const sy = s.y + dy
    const tx = t.x + t.shape.x
    const ty = t.y + t.shape.h / 2

    if (tx < sx) {
      if (e.loop && sx - tx > LOOP_SPAN) {
        s.node.loopBadges.push(t.node.name)
        loopBadges++
        continue
      }

      const floor = Math.max(s.y + s.h, t.y + t.h) + 10
      const c = underCurve({ sx, sy, tx, ty, floor })

      edges.push({
        edge: e,
        sx,
        sy,
        tx,
        ty,
        path: c.path,
        labelAt: c.mid,
        labelAlign: "center",
        points: c.points,
        wrap: false,
      })
      continue
    }

    const c = forwardCurve({ sx, sy, tx, ty })
    const labelAt = e.label ? { x: sx + 6, y: sy } : null

    edges.push({
      edge: e,
      sx,
      sy,
      tx,
      ty,
      path: c.path,
      labelAt,
      labelAlign: "start",
      points: c.points,
      wrap: false,
    })
  }

  return { edges, loopBadges }
}

function bounds(nodes: ReadonlyMap<string, Placed>, edges: readonly Routed[]) {
  let x0 = Infinity
  let y0 = Infinity
  let x1 = -Infinity
  let y1 = -Infinity

  for (const p of nodes.values()) {
    x0 = Math.min(x0, p.x)
    y0 = Math.min(y0, p.y)
    x1 = Math.max(x1, p.x + p.w)
    y1 = Math.max(y1, p.y + p.h)
  }

  for (const r of edges) for (const pt of r.points) y1 = Math.max(y1, pt.y)

  if (!Number.isFinite(x0)) return { x0: 0, y0: 0, width: 0, height: 0 }

  return { x0, y0, width: x1 - x0, height: y1 - y0 }
}

/** Where the drawn steps are now (step id → top-left), for "pin the drawing as it is". */
export function drawnPositions(laid: Laid): Map<string, Point> {
  const out = new Map<string, Point>()

  for (const p of laid.nodes.values()) if (movable(p)) out.set(p.node.stepId, { x: p.x, y: p.y })

  return out
}

interface OpenPositionInput {
  open: Laid
  shown: Laid
  at: Point
  stepId?: string
}

/**
 * A point of a closed-up drawing (stages collapsed in the automatic layout) in the open one: moved
 * by the offset (open − shown) of `stepId`, else of the shown step nearest to it. Stored
 * positions are always those of the open drawing.
 */
export function openPosition({ open, shown, at, stepId }: OpenPositionInput): Point {
  const offsetOf = (id: string) => {
    const o = open.nodes.get(id)
    const s = shown.nodes.get(id)

    return o && s ? { x: o.x - s.x, y: o.y - s.y } : null
  }
  let off = stepId ? offsetOf(stepId) : null

  if (!off) {
    let best = Infinity

    for (const p of shown.nodes.values()) {
      if (p.node.kind !== "step") continue

      const d = Math.hypot(p.x - at.x, p.y - at.y)
      const o = d < best ? offsetOf(p.node.id) : null

      if (o) {
        best = d
        off = o
      }
    }
  }

  return off ? { x: at.x + off.x, y: at.y + off.y } : at
}

interface FreeSpotNearInput {
  laid: Laid
  at: Point
  size?: { width: number; height: number }
  pending?: ReadonlyMap<string, Point>
}

/**
 * A free spot near `at` for a new step of the usual size. `pending` are steps just added whose
 * card is not drawn yet (a second add before the layout caught up): their stored spots count as
 * taken, so quick successive adds never land on each other. Nothing existing moves.
 */
export function freeSpotNear({
  laid,
  at,
  size = NEW_STEP_SIZE,
  pending = new Map(),
}: FreeSpotNearInput): Point {
  const drawn = new Set([...laid.nodes.values()].map((p) => p.node.stepId))
  const boxes = [...laid.nodes.values()].map(boxOf)

  for (const [id, spot] of pending)
    if (!drawn.has(id))
      boxes.push({
        id,
        position: spot,
        measured: { width: NEW_STEP_SIZE.width, height: NEW_STEP_SIZE.height },
        data: {},
      })

  return freeSpot({ start: at, size, others: boxes })
}

/** A new step's box before it is drawn (a step with one or two exits). */
export const NEW_STEP_SIZE = { width: 140, height: 108 }
