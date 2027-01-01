/**
 * Pure rules for edits made on the canvas, shared by both canvases. No SDK
 * import, so they are unit-tested in Node; the old canvas applies them to the SDK store, the flow
 * canvas to the document (`flow-edits.ts`).
 *
 * - A node dropped from the palette starts with no description: the SDK copies the palette
 *   caption into it, which would be saved into the graph and shown in traces.
 * - A new node lands where it was dropped; if that spot is taken it moves down to the nearest
 *   free spot, so it never covers another node. A node added as the
 *   next step of another ("+ new node here", "What happens next?") goes below its source.
 * - Deleting a node removes the edges that pointed to it; the nodes those edges left from are
 *   reported so the author can be told before and shown after.
 */

import type { Point } from "@/entities/flow/model/canvas-node"
import { COMPACT_HEIGHT, COMPACT_WIDTH } from "@/entities/flow/model/card"

/** The parts of an SDK node these rules read and write. */
export interface NodeLike {
  id: string
  position: Point
  measured?: { width?: number; height?: number }
  selected?: boolean
  data: { properties?: Record<string, unknown> }
}

export interface NodeSize {
  width: number
  height: number
}

/** A new card's size before it is drawn: a compact card. */
export const NEW_NODE_SIZE: NodeSize = { width: COMPACT_WIDTH, height: COMPACT_HEIGHT }
/** Room left between a placed node and its neighbours. */
export const PLACEMENT_GAP = 40
const MAX_PLACEMENT_TRIES = 60

interface Box {
  x: number
  y: number
  width: number
  height: number
}

function boxOf(node: NodeLike): Box {
  return {
    x: node.position.x,
    y: node.position.y,
    width: node.measured?.width ?? NEW_NODE_SIZE.width,
    height: node.measured?.height ?? NEW_NODE_SIZE.height,
  }
}

function overlaps(a: Box, b: Box): boolean {
  return a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height
}

interface FreeSpotInput {
  start: Point
  size: NodeSize
  others: readonly NodeLike[]
}

/**
 * The free spot nearest `start` straight below it (then below and to the right), clear of every
 * box in `others` by PLACEMENT_GAP / 2, so the node lands as close as possible to where it was put.
 */
export function freeSpot({ start, size, others }: FreeSpotInput): Point {
  const margin = PLACEMENT_GAP / 2
  const taken = others.map(boxOf).map((b) => ({
    x: b.x - margin,
    y: b.y - margin,
    width: b.width + 2 * margin,
    height: b.height + 2 * margin,
  }))

  for (let i = 0; i < MAX_PLACEMENT_TRIES; i++) {
    const spot = {
      x: start.x + Math.floor(i / 20) * (size.width + PLACEMENT_GAP),
      y: start.y + (i % 20) * PLACEMENT_GAP,
    }
    const box = { ...spot, ...size }
    const hit = taken.find((t) => overlaps(box, t))

    if (!hit) return spot
  }

  return { x: start.x, y: start.y + MAX_PLACEMENT_TRIES * PLACEMENT_GAP }
}

/** An edge into a node, as the delete confirmation names it. */
export interface IncomingEdge {
  /** Canvas id of the node the edge leaves. */
  source: string
  /** That node's name (its label, or id). */
  sourceName: string
  /** The edge label (`next`, `yes`, ...). */
  edgeLabel: string
}

interface MergeBrokenInput {
  current: ReadonlyMap<string, string[]>
  added: ReadonlyMap<string, string[]>
}

/** Merge new broken-edge marks into existing ones. */
export function mergeBroken({ current, added }: MergeBrokenInput) {
  const next = new Map(current)

  for (const [node, labels] of added)
    next.set(node, [...new Set([...(next.get(node) ?? []), ...labels])])

  return next
}

interface StillBrokenInput {
  lost: readonly string[] | undefined
  present: readonly string[]
}

/** The labels a node still lacks: those it lost, minus those it has an edge for again. */
export function stillBroken({ lost, present }: StillBrokenInput): string[] {
  if (!lost) return []

  return lost.filter((label) => !present.includes(label))
}
