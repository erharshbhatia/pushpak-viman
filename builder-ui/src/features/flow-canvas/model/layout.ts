/**
 * Left-to-right layout with ELK (layered), and the geometry every line is drawn with. The same
 * geometry feeds the renderer and the metrics, so what is measured is what is drawn.
 *
 * - Each node is a box: the shape (square, circle) on top, its name underneath. ELK sees one
 *   port on each side at the shape's middle, so shapes line up, not boxes.
 * - Main-path lines get a high straightness priority, so the main path reads as a straight line.
 * - "One line": the whole flow in one row. "Rows": one row per suggested stage, stacked like
 *   lines of text; the main path wraps from the end of a row to the start of the next.
 * - Loops are left out of the layout, then drawn as a short dashed curve underneath, or turned
 *   into a "↺ back to X" badge when they would run far back across the flow or across rows.
 */
import ELK, { type ElkExtendedEdge, type ElkNode } from "elkjs/lib/elk.bundled.js"

import { stageIndex, type Point } from "@/entities/flow"
import { defined } from "@/shared/lib/defined"

import type { Box } from "./duplicate-branch"
import type { FlowEdge, FlowModel, FlowNode, NodeKind } from "./flow-model"
import { CANVAS, fitZoomFor, type CanvasSize } from "./metrics"

/** A step's square shape, in canvas px. */
export const SQUARE = 64
/** A collapsed stage's card: its name, step count, summary and ways out sit inside. */
export const STAGE_CARD = { width: 232, height: 124 }
const BOX_W = {
  step: 140,
  end: 120,
  marker: 104,
  jump: 112,
  stage: STAGE_CARD.width,
} satisfies Record<NodeKind, number>
const SHAPE = {
  step: SQUARE,
  end: 40,
  marker: 20,
  jump: 20,
  stage: STAGE_CARD.height,
} satisfies Record<NodeKind, number>
const LABEL_H = {
  step: 44,
  end: 34,
  marker: 30,
  jump: 30,
  stage: 6,
} satisfies Record<NodeKind, number>
const OUT_GAP = 17
/** Room to the right of a step for its output labels. */
const LABEL_ROOM = 32

/** How far back (in px) a loop may run and still be drawn as a line. */
export const LOOP_SPAN = 640
/** A frame's padding round its nodes, and the name bar above them. */
export const FRAME_PAD = 14
/** The height of a frame's name bar. */
export const FRAME_HEADER = 30
/**
 * Clear space between a stage's frame and an ending that no stage owns; names are drawn larger
 * than their box when the canvas is zoomed out.
 */
const FRAME_CLEAR = 20
const ROW_GAP = 58
const ROW_TITLE = 30

/** An output handle: the line it starts, and its height inside the shape. */
export interface OutputPort {
  edgeId: string
  dy: number
}

/** A node placed on the canvas: its box, the shape inside it, its name width and outputs. */
export interface Placed {
  node: FlowNode
  x: number
  y: number
  w: number
  h: number
  /** The shape inside the box. */
  shape: Box
  /** The name's width, centred under the shape from the box's left edge. */
  nameW: number
  /** Output handle offsets (y inside the shape), by edge id, in drawn order. */
  outputs: OutputPort[]
}

/** A line routed on the canvas: its ends, its SVG path, its label's place and its points. */
export interface Routed {
  edge: FlowEdge
  sx: number
  sy: number
  tx: number
  ty: number
  path: string
  /** Where the label sits: its left end at the output (`start`), or centred (`center`, loops). */
  labelAt: Point | null
  labelAlign: "start" | "center"
  /** Points along the drawn curve, for the metrics. */
  points: Point[]
  /** A main-path line that wraps to the next row. */
  wrap: boolean
}

/** A titled row's frame (a stage laid out as a row). */
export interface RowBox {
  title: string
  x: number
  y: number
  w: number
  h: number
}

/** A laid-out flow: placed nodes, routed lines, row frames, and the drawing's extent. */
export interface Laid {
  nodes: Map<string, Placed>
  edges: Routed[]
  rows: RowBox[]
  /** Loops shown as a badge instead of a line. */
  loopBadges: number
  /** The drawing's top-left corner (0, 0 for a computed layout; placed steps may sit anywhere). */
  x0: number
  y0: number
  width: number
  height: number
}

function shapeSize(node: FlowNode, outputs: number): { w: number; h: number } {
  const base = SHAPE[node.kind]

  if (node.kind === "stage")
    return { w: STAGE_CARD.width, h: Math.max(base, outputs * OUT_GAP + 16) }

  if (node.kind !== "step") return { w: base, h: base }

  return { w: base, h: Math.max(base, outputs * OUT_GAP + 16) }
}

interface CubicInput {
  p0: number
  p1: number
  p2: number
  p3: number
  t: number
}

function cubic({ p0, p1, p2, p3, t }: CubicInput): number {
  const u = 1 - t

  return u * u * u * p0 + 3 * u * u * t * p1 + 3 * u * t * t * p2 + t * t * t * p3
}

interface ForwardCurveInput {
  sx: number
  sy: number
  tx: number
  ty: number
}

/** A forward line: React Flow's bezier from a right handle to a left handle. */
export function forwardCurve({ sx, sy, tx, ty }: ForwardCurveInput) {
  const dx = tx - sx
  const off = dx >= 0 ? 0.5 * dx : 0.25 * 25 * Math.sqrt(-dx)
  const c1x = sx + off
  const c2x = tx - off
  const at = (t: number) => ({
    x: cubic({ p0: sx, p1: c1x, p2: c2x, p3: tx, t }),
    y: cubic({ p0: sy, p1: sy, p2: ty, p3: ty, t }),
  })
  const points = Array.from({ length: 33 }, (_, i) => at(i / 32))

  return { path: `M ${sx},${sy} C ${c1x},${sy} ${c2x},${ty} ${tx},${ty}`, points, at }
}

interface UnderCurveInput {
  sx: number
  sy: number
  tx: number
  ty: number
  floor: number
  r?: number
}

/** Out to the right, down to `floor`, back left, and into the target from the left. */
export function underCurve({ sx, sy, tx, ty, floor, r = 36 }: UnderCurveInput) {
  const path =
    `M ${sx},${sy} C ${sx + r},${sy} ${sx + r},${floor} ${sx},${floor} ` +
    `L ${tx},${floor} C ${tx - r},${floor} ${tx - r},${ty} ${tx},${ty}`
  const points: Point[] = []

  for (let i = 0; i <= 12; i++)
    points.push({
      x: cubic({ p0: sx, p1: sx + r, p2: sx + r, p3: sx, t: i / 12 }),
      y: cubic({ p0: sy, p1: sy, p2: floor, p3: floor, t: i / 12 }),
    })

  for (let i = 1; i < 12; i++) points.push({ x: sx + ((tx - sx) * i) / 12, y: floor })

  for (let i = 0; i <= 12; i++)
    points.push({
      x: cubic({ p0: tx, p1: tx - r, p2: tx - r, p3: tx, t: i / 12 }),
      y: cubic({ p0: floor, p1: floor, p2: ty, p3: ty, t: i / 12 }),
    })

  return { path, points, mid: { x: (sx + tx) / 2, y: floor } }
}

const elk = new ELK()

/** How hard ELK keeps a line straight: the main path most, failure lines not at all. */
function straightness(e: FlowEdge): string {
  if (e.spine) return "50"

  return e.failure ? "0" : "1"
}

type Sizes = Map<
  string,
  { box: { w: number; h: number }; shape: { x: number; w: number; h: number }; nameW: number }
>

interface LayoutRowInput {
  nodes: readonly FlowNode[]
  edges: readonly FlowEdge[]
  sizes: Sizes
}

/** One row (or the whole flow) through ELK; positions relative to the row. */
async function layoutRow({ nodes, edges, sizes }: LayoutRowInput) {
  const ids = new Set(nodes.map((n) => n.id))
  const graph: ElkNode = {
    id: "root",
    layoutOptions: {
      "elk.algorithm": "layered",
      "elk.direction": "RIGHT",
      "elk.layered.spacing.nodeNodeBetweenLayers": "26",
      "elk.spacing.nodeNode": "18",
      "elk.spacing.componentComponent": "20",
      "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
      "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
      "elk.layered.thoroughness": "30",
    },
    children: nodes.map((n) => {
      const s = defined(sizes.get(n.id), "sizes.get(n.id)")
      const sx = s.shape.x
      const py = s.shape.h / 2

      return {
        id: n.id,
        width: s.box.w,
        height: s.box.h,
        layoutOptions: { "elk.portConstraints": "FIXED_POS" },
        ports: [
          {
            id: `${n.id}:in`,
            x: sx,
            y: py,
            width: 1,
            height: 1,
            layoutOptions: { "elk.port.side": "WEST" },
          },
          {
            id: `${n.id}:out`,
            x: sx + s.shape.w - 1,
            y: py,
            width: 1,
            height: 1,
            layoutOptions: { "elk.port.side": "EAST" },
          },
        ],
      }
    }),
    edges: edges.flatMap((e): ElkExtendedEdge[] => {
      if (!ids.has(e.source) || !ids.has(e.target)) return []

      return [
        {
          id: e.id,
          sources: [`${e.source}:out`],
          targets: [`${e.target}:in`],
          layoutOptions: {
            "elk.layered.priority.straightness": straightness(e),
            "elk.layered.priority.direction": e.spine ? "10" : "1",
          },
        },
      ]
    }),
  }
  const out = await elk.layout(graph)

  return new Map((out.children ?? []).map((c) => [c.id, { x: c.x ?? 0, y: c.y ?? 0 }]))
}

/** The box, shape and name width of every node, by id. */
function measureSizes(model: FlowModel): Sizes {
  const outCount = new Map<string, number>()

  for (const e of model.edges) outCount.set(e.source, (outCount.get(e.source) ?? 0) + 1)

  const sizes: Sizes = new Map()

  for (const n of model.nodes) {
    const shape = shapeSize(n, outCount.get(n.id) ?? 0)
    const nameW = n.kind === "stage" ? shape.w : Math.max(BOX_W[n.kind], shape.w + 8)
    // A step with labelled outputs keeps room on its right for the labels (they sit at the
    // output, n8n-style), so they never run into the next column's names.
    const labelled = model.edges.some((e) => e.source === n.id && e.label)

    sizes.set(n.id, {
      shape: { ...shape, x: (nameW - shape.w) / 2 },
      nameW,
      box: { w: nameW + (labelled ? LABEL_ROOM : 0), h: shape.h + LABEL_H[n.kind] },
    })
  }

  return sizes
}

/**
 * The edges ELK sees. Loops are drawn by hand; ELK sees them turned around (target → source), so
 * it still keeps the two ends near each other without bending the flow backwards.
 */
function elkEdges(model: FlowModel): FlowEdge[] {
  return model.edges.map((e) =>
    e.loop ? { ...e, id: `${e.id}#rev`, source: e.target, target: e.source, spine: false } : e,
  )
}

/** The endings that several stages lead to: no stage owns them, so no frame is drawn round them. */
function sharedEndings(model: FlowModel): Set<string> {
  const stageOf = stageIndex(model.flowStages)

  return new Set(
    model.nodes.flatMap((n) => {
      if (n.kind !== "end") return []

      const from = new Set(
        model.edges.flatMap((e) => (e.target === n.id ? [stageOf.get(e.source)] : [])),
      )

      return from.size === 1 ? [] : [n.id]
    }),
  )
}

interface ClearFrameInput {
  pos: ReadonlyMap<string, Point>
  shared: ReadonlySet<string>
  sizes: Sizes
}

/**
 * A row with its shared endings clear of the stage's frame. ELK stacks an ending that nothing in
 * the row leads to right above (or below) the steps, and knows nothing of the frame drawn round
 * them later: its padding, and the name bar on top.
 */
function clearFrame({ pos, shared, sizes }: ClearFrameInput): Map<string, Point> {
  const bottomOf = (id: string, p: Point) => p.y + defined(sizes.get(id), "sizes.get(id)").box.h
  const framed = [...pos].filter(([id]) => !shared.has(id))

  if (framed.length === 0 || framed.length === pos.size) return new Map(pos)

  const top = Math.min(...framed.map(([, p]) => p.y))
  const bottom = Math.max(...framed.map(([id, p]) => bottomOf(id, p)))
  const outside = [...pos].filter(([id]) => shared.has(id))
  const above = outside.filter(([id, p]) => bottomOf(id, p) <= top)
  const below = outside.filter(([, p]) => p.y >= bottom)
  const roomAbove = top - Math.max(...above.map(([id, p]) => bottomOf(id, p)))
  const roomBelow = Math.min(...below.map(([, p]) => p.y)) - bottom
  // With nothing above (or below) the room is infinite, so nothing moves.
  const down = Math.max(0, FRAME_HEADER + FRAME_PAD + FRAME_CLEAR - roomAbove)
  const further = Math.max(0, FRAME_PAD + FRAME_CLEAR - roomBelow)
  const aboveIds = new Set(above.map(([id]) => id))
  const belowIds = new Set(below.map(([id]) => id))

  return new Map(
    [...pos].map(([id, p]) => {
      if (aboveIds.has(id)) return [id, p]

      return [id, { x: p.x, y: p.y + down + (belowIds.has(id) ? further : 0) }]
    }),
  )
}

/** One row of the drawing: a stage's title and its nodes. */
interface RowGroup {
  title: string
  nodes: FlowNode[]
}

/** Rows: one per stage (only stages that have nodes), or one row for everything. */
function rowGroups(model: FlowModel): RowGroup[] {
  if (model.stages.length <= 1) return [{ title: "", nodes: [...model.nodes] }]

  return model.stages.flatMap((st, i) => {
    const nodes = model.nodes.filter((n) => n.stage === i)

    return nodes.length > 0 ? [{ title: st.title, nodes }] : []
  })
}

/** A row's or a line's width and height. */
interface Extent {
  w: number
  h: number
}

interface RowSizesInput {
  model: FlowModel
  groups: readonly RowGroup[]
  laidRows: readonly Map<string, Point>[]
  sizes: Sizes
  titled: boolean
}

/** Each row's own size (title on top, room under it for its loops). */
function rowSizes({ model, groups, laidRows, sizes, titled }: RowSizesInput): Extent[] {
  return groups.map((g, i) => {
    const pos = defined(laidRows[i], "laidRows[i]")
    let w = 0
    let h = 0

    for (const n of g.nodes) {
      const sz = defined(sizes.get(n.id), "sizes.get(n.id)")
      const p = pos.get(n.id) ?? { x: 0, y: 0 }

      w = Math.max(w, p.x + sz.box.w)
      h = Math.max(h, p.y + sz.box.h)
    }

    const loops = model.edges.some((e) => e.loop && g.nodes.some((n) => n.id === e.source))

    if (!titled) return { w, h }

    return { w: w + 32, h: ROW_TITLE + h + (loops ? 26 : 0) + 10 }
  })
}

/** Rows packed into lines: the row indexes on each line, and the size of the whole. */
interface PackedRows {
  lines: number[][]
  width: number
  height: number
}

/**
 * Rows flow like words in a paragraph: left to right, wrapping to a new line when the next row
 * would pass `limit`.
 */
function packRows(rowSize: readonly Extent[], limit: number): PackedRows {
  const lines: number[][] = []
  let used = 0

  rowSize.forEach((r, i) => {
    const line = lines[lines.length - 1]

    if (line && used + ROW_GAP + r.w <= limit) {
      line.push(i)
      used += ROW_GAP + r.w
    } else {
      lines.push([i])
      used = r.w
    }
  })
  const width = Math.max(
    ...lines.map(
      (l) =>
        l.reduce((a, i) => a + defined(rowSize[i], "rowSize[i]").w, 0) + ROW_GAP * (l.length - 1),
    ),
  )
  const height =
    lines.reduce((a, l) => a + Math.max(...l.map((i) => defined(rowSize[i], "rowSize[i]").h)), 0) +
    ROW_GAP * (lines.length - 1)

  return { lines, width, height }
}

interface BestPackingInput {
  rowSize: readonly Extent[]
  titled: boolean
  canvas: CanvasSize
}

interface FitScoreInput {
  w: number
  h: number
}

/**
 * The rows packed at the width that fits the screen best (the main path reads on, row after row);
 * untitled rows (one row for everything) stay on one line.
 */
function bestPacking({ rowSize, titled, canvas }: BestPackingInput): PackedRows {
  const fitScore = ({ w, h }: FitScoreInput) => fitZoomFor({ width: w, height: h, canvas })
  let packed = packRows(rowSize, Infinity)

  if (titled) {
    packed = packRows(rowSize, 0)
    let best = fitScore({ w: packed.width, h: packed.height })

    for (const limit of new Set(
      rowSize.map((_, i) => rowSize.slice(0, i + 1).reduce((a, r) => a + r.w + ROW_GAP, -ROW_GAP)),
    )) {
      for (const extra of [0, ...rowSize.map((r) => r.w)]) {
        const p = packRows(rowSize, limit + extra)
        const z = fitScore({ w: p.width, h: p.height })

        if (z > best + 1e-6) {
          best = z
          packed = p
        }
      }
    }
  }

  return packed
}

/** The nodes placed on the packed lines, the row frames, and which line each row is on. */
interface PlacedRows {
  nodes: Map<string, Placed>
  rows: RowBox[]
  /** The line each row is on, by row index. */
  lineOf: number[]
  /** The bottom of each line, by line index. */
  lineBottom: number[]
}

interface PlaceRowsInput {
  groups: readonly RowGroup[]
  laidRows: readonly Map<string, Point>[]
  sizes: Sizes
  rowSize: readonly Extent[]
  packed: PackedRows
  titled: boolean
}

/**
 * Every node at its place on the canvas: its row's place on its line, plus its place in the row.
 */
function placeRows({
  groups,
  laidRows,
  sizes,
  rowSize,
  packed,
  titled,
}: PlaceRowsInput): PlacedRows {
  const nodes = new Map<string, Placed>()
  const rows: RowBox[] = []
  const lineOf: number[] = []
  const lineBottom: number[] = []
  let top = 0

  packed.lines.forEach((line, li) => {
    let left = 0
    const lineH = Math.max(...line.map((i) => defined(rowSize[i], "rowSize[i]").h))

    for (const i of line) {
      const g = defined(groups[i], "groups[i]")
      const pos = defined(laidRows[i], "laidRows[i]")
      const x0 = left + (titled ? 16 : 0)
      const y0 = top + (titled ? ROW_TITLE : 0)

      for (const n of g.nodes) {
        const sz = defined(sizes.get(n.id), "sizes.get(n.id)")
        const p = pos.get(n.id) ?? { x: 0, y: 0 }

        nodes.set(n.id, {
          node: { ...n, loopBadges: [] },
          x: x0 + p.x,
          y: y0 + p.y,
          w: sz.box.w,
          h: sz.box.h,
          shape: { x: sz.shape.x, y: 0, w: sz.shape.w, h: sz.shape.h },
          nameW: sz.nameW,
          outputs: [],
        })
      }

      if (titled)
        rows[i] = {
          title: g.title,
          x: left,
          y: top,
          w: defined(rowSize[i], "rowSize[i]").w,
          h: defined(rowSize[i], "rowSize[i]").h,
        }

      lineOf[i] = li
      left += defined(rowSize[i], "rowSize[i]").w + ROW_GAP
    }

    lineBottom[li] = top + lineH
    top += lineH + ROW_GAP
  })

  return { nodes, rows, lineOf, lineBottom }
}

interface IsSameRowInput {
  e: FlowEdge
  nodes: ReadonlyMap<string, Placed>
  rowCount: number
}

/** Whether a line stays in one row (always, when everything is one row). */
function isSameRow({ e, nodes, rowCount }: IsSameRowInput): boolean {
  return nodes.get(e.source)?.node.stage === nodes.get(e.target)?.node.stage || rowCount === 1
}

/** Where an output handle goes in its step's order: loops last, then lines to another row. */
function lateness(e: FlowEdge, sameRow: boolean): number {
  if (e.loop) return 2

  return sameRow ? 0 : 1
}

interface PlaceOutputsInput {
  model: FlowModel
  nodes: ReadonlyMap<string, Placed>
  rowCount: number
}

/**
 * Sets each placed step's output handles in the order of where their lines go (top to bottom);
 * wraps and loops last.
 */
function placeOutputs({ model, nodes, rowCount }: PlaceOutputsInput) {
  const portY = (id: string) => {
    const p = defined(nodes.get(id), "nodes.get(id)")

    return p.y + p.shape.h / 2
  }
  const bySource = new Map<string, FlowEdge[]>()

  for (const e of model.edges) {
    const list = bySource.get(e.source)

    if (list) list.push(e)
    else bySource.set(e.source, [e])
  }

  for (const [source, list] of bySource) {
    const p = nodes.get(source)

    if (!p) continue

    const late = (e: FlowEdge) => lateness(e, isSameRow({ e, nodes, rowCount }))
    const sorted = list.toSorted((a, b) => late(a) - late(b) || portY(a.target) - portY(b.target))
    const k = sorted.length
    const gap = Math.min(OUT_GAP, (p.shape.h - 16) / Math.max(1, k - 1))

    p.outputs = sorted.map((e, i) => ({
      edgeId: e.id,
      dy: p.shape.h / 2 + (i - (k - 1) / 2) * gap,
    }))
  }
}

/** The main path's height in each row, by stage. */
function spineHeights(nodes: ReadonlyMap<string, Placed>): Map<number, number> {
  const spineYOf = new Map<number, number>()

  for (const p of nodes.values()) {
    if (!p.node.spine || p.node.kind !== "step" || spineYOf.has(p.node.stage)) continue

    spineYOf.set(p.node.stage, p.y + p.shape.h / 2)
  }

  return spineYOf
}

/** The drawn lines, and how many loops became a "↺ back to X" badge instead. */
interface RoutedLines {
  edges: Routed[]
  loopBadges: number
}

interface RouteEdgesInput {
  model: FlowModel
  nodes: ReadonlyMap<string, Placed>
  groups: readonly RowGroup[]
  placed: PlacedRows
}

/**
 * Every line's curve: a forward bezier, a loop under (or over) the main path, or the main path
 * wrapping to the next line. A loop that runs too far back, or across rows, becomes a badge on
 * its source step instead.
 */
function routeEdges({ model, nodes, groups, placed }: RouteEdgesInput): RoutedLines {
  const { lineOf, lineBottom } = placed
  const rowIndexOf = new Map<string, number>()

  groups.forEach((g, i) => g.nodes.forEach((n) => rowIndexOf.set(n.id, i)))

  const spineYOf = spineHeights(nodes)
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
    const crossRow = !isSameRow({ e, nodes, rowCount: groups.length })

    if (e.loop && (tx < sx || crossRow)) {
      if (crossRow || sx - tx > LOOP_SPAN) {
        s.node.loopBadges.push(t.node.name)
        loopBadges++
        continue
      }

      // Run the loop on the side of the main path its source is on, so it never cuts the main
      // path.
      const spineY = spineYOf.get(s.node.stage)
      const above = spineY !== undefined && sy < spineY - 1
      const floor = above ? Math.min(s.y, t.y) - 14 : Math.max(s.y + s.h, t.y + t.h) + 10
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

    const sameLine =
      lineOf[defined(rowIndexOf.get(e.source), "rowIndexOf.get(e.source)")] ===
      lineOf[defined(rowIndexOf.get(e.target), "rowIndexOf.get(e.target)")]

    if (crossRow && !(sameLine && tx > sx)) {
      // The main path wrapping to the next line: down the right side, along the gap, into the
      // next row's start.
      const floor =
        defined(
          lineBottom[
            defined(
              lineOf[defined(rowIndexOf.get(e.source), "rowIndexOf.get(e.source)")],
              "lineOf[rowIndexOf.get(e.source)]",
            )
          ],
          "lineBottom[lineOf[rowIndexOf.get(e.source)]]",
        ) +
        ROW_GAP / 2 -
        4
      const c = underCurve({ sx, sy, tx, ty, floor, r: 40 })

      edges.push({
        edge: e,
        sx,
        sy,
        tx,
        ty,
        path: c.path,
        labelAt: e.label ? { x: sx + 6, y: sy } : null,
        labelAlign: "start",
        points: c.points,
        wrap: true,
      })
      continue
    }

    const c = forwardCurve({ sx, sy, tx, ty })
    // As n8n does for IF and Switch: the label sits at the output, on the start of the line.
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

interface DrawingSizeInput {
  nodes: ReadonlyMap<string, Placed>
  rows: readonly RowBox[]
  edges: readonly Routed[]
}

/** The drawing's size: every node, row frame and line point inside it. */
function drawingSize({ nodes, rows, edges }: DrawingSizeInput): Extent {
  let width = 0
  let height = 0

  for (const p of nodes.values()) {
    width = Math.max(width, p.x + p.w)
    height = Math.max(height, p.y + p.h)
  }

  for (const r of rows) {
    width = Math.max(width, r.x + r.w)
    height = Math.max(height, r.y + r.h)
  }

  for (const r of edges) for (const pt of r.points) height = Math.max(height, pt.y)

  return { w: width, h: height }
}

/** Lays `model` out; rows of stages wrap at the width that fits `canvas` best. */
export async function layoutModel(model: FlowModel, canvas: CanvasSize = CANVAS): Promise<Laid> {
  const sizes = measureSizes(model)
  const forward = elkEdges(model)
  const groups = rowGroups(model)
  const shared = model.flowStages.length > 1 ? sharedEndings(model) : new Set<string>()
  const laidRows = await Promise.all(
    groups.map(async (g) =>
      clearFrame({
        pos: await layoutRow({ nodes: g.nodes, edges: forward, sizes }),
        shared,
        sizes,
      }),
    ),
  )
  const titled = groups.length > 1
  const rowSize = rowSizes({ model, groups, laidRows, sizes, titled })
  const packed = bestPacking({ rowSize, titled, canvas })
  const placed = placeRows({ groups, laidRows, sizes, rowSize, packed, titled })
  const { nodes, rows } = placed

  placeOutputs({ model, nodes, rowCount: groups.length })

  const { edges, loopBadges } = routeEdges({ model, nodes, groups, placed })
  const size = drawingSize({ nodes, rows, edges })

  return { nodes, edges, rows, loopBadges, x0: 0, y0: 0, width: size.w, height: size.h }
}
