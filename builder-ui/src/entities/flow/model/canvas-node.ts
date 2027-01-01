/**
 * The canvas model: plain nodes and edges in the shape xyflow (and so the SDK) draws, kept
 * free of SDK imports so converters, layout and declutter stay pure and testable in Node.
 * The flow canvas (`features/flow-canvas`) draws them.
 */
import type { JsonObject } from "@/shared/lib/json"

/** A position on the canvas, in canvas pixels. */
export interface Point {
  x: number
  y: number
}

/** A node's editable values: id/label, description, one entry per form field. */
export interface NodeProperties {
  label: string
  description?: string
  /** Fields whose stored value was a non-string literal in a CEL field (re-parsed on save). */
  _literal?: string[]
  /** Keys the form cannot represent faithfully; written back unchanged. */
  _extra?: JsonObject
  [field: string]: unknown
}

/** A node as the canvas draws it: its id, type, position and editable properties. */
export interface CanvasNode {
  id: string
  type: string
  position: Point
  data: { type: string; properties: NodeProperties }
  selected?: boolean
}

/** What a canvas edge carries besides source and target (`edge.data`). */
export interface EdgeMeta {
  /** Text drawn on the edge (a guard, or "(else)"); empty for a plain labelled edge. */
  label: string
  /** The edge label in the document (`yes`, `next`, `business_error.NOT_FOUND`, ...). */
  edgeLabel: string
  /** `single`: `label: target`; `list`: one entry of a guarded list. */
  form: "single" | "list"
  /** The list entry without `to` (e.g. `{when: "..."}`), written back as-is. */
  entry?: JsonObject
}

/** An edge as the canvas draws it, from a source handle (the edge label) to a node. */
export interface CanvasEdge {
  id: string
  source: string
  target: string
  sourceHandle?: string | null
  targetHandle?: string | null
  data?: EdgeMeta
  hidden?: boolean
}

/** The target handle every node has (centred on its top edge). */
export const TARGET_HANDLE = "target"
