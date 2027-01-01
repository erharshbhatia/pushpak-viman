/**
 * The canvas picture of a diff: one document holding both sides, so removed nodes and
 * edges stay visible, plus the marks the canvas draws over it (`CanvasHighlight`).
 *
 * The union is b (the newer side) with what only a had put back:
 * - nodes only in a are added back unchanged (marked removed, with all their edges);
 * - an edge label only in a is added back to its node (its edges marked removed);
 * - a guarded list keeps b's entries in b's order and gets a's removed entries appended
 *   (marked removed); b's entries are marked added or changed per `diffBranches`;
 * - a single target that changed shows b's target, marked changed (the side panel names both).
 *
 * The union is for drawing only; it is never saved.
 */
import { edgeId, LAYOUT_DIRECTION, LAYOUT_FORMAT } from "@/entities/flow/model/document"
import type { CanvasHighlight, HighlightKind, NodeHighlight } from "@/entities/flow/model/highlight"
import { edgeTarget, targetsOf } from "@/entities/flow/model/spec"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

import {
  branchList,
  diffDocuments,
  joinPath,
  type EdgeDiff,
  type FieldChange,
  type GraphDiff,
} from "./diff"

export interface DiffOverlay {
  document: JsonObject
  /** Stored positions when they cover every node of the union, else null (auto-layout). */
  layout: JsonObject | null
  highlight: CanvasHighlight
  diff: GraphDiff
}

const SYMBOL: Record<HighlightKind, string> = {
  added: "+",
  removed: "−",
  changed: "~",
  error: "!",
  warning: "!",
}

interface DiffOverlayInput {
  a: JsonObject
  b: JsonObject
  layoutA?: JsonObject | null
  layoutB?: JsonObject | null
}

/** The diff from `a` (older) to `b` (newer) as one canvas: the union, its layout and marks. */
export function diffOverlay({
  a,
  b,
  layoutA = null,
  layoutB = null,
}: DiffOverlayInput): DiffOverlay {
  const diff = diffDocuments({ a, b })
  const nodesA = asObject(a.nodes)
  const nodesB = asObject(b.nodes)
  const edgeDiffs = new Map(diff.edges.map((e) => [`${e.source}\u0000${e.label}`, e]))
  const nodeMarks = new Map<string, NodeHighlight>()
  const edgeMarks = new Map<string, HighlightKind>()
  const union: JsonObject = {}

  for (const node of diff.nodes) {
    nodeMarks.set(node.id, {
      kind: node.kind,
      messages: nodeMessages({ fields: node.fields, typeBefore: node.typeBefore, type: node.type }),
    })
  }

  for (const [id, raw] of Object.entries(nodesB)) {
    const node = asObject(raw)
    const edges: JsonObject = { ...asObject(node.edges) }
    const addedNode = !(id in nodesA) || nodesA[id] === null

    for (const [label, value] of Object.entries(edges)) {
      const change = edgeDiffs.get(`${id}\u0000${label}`)

      if (addedNode) {
        markAll({ marks: edgeMarks, source: id, label, value, kind: "added" })
      } else if (change) {
        edges[label] = mergeLabel({ marks: edgeMarks, change, value })
      }
    }

    // Labels only a had: put them back so the removed edges are drawn.
    for (const [label, value] of Object.entries(asObject(asObject(nodesA[id]).edges))) {
      if (label in edges || value === null) continue

      edges[label] = value
      markAll({ marks: edgeMarks, source: id, label, value, kind: "removed" })
    }

    for (const label of Object.keys(edges)) {
      const change = edgeDiffs.get(`${id}\u0000${label}`)

      if (change && !addedNode)
        appendMessage({ marks: nodeMarks, id, message: edgeMessage(change) })
    }

    union[id] = {
      ...node,
      ...(Object.keys(edges).length > 0 || node.edges !== undefined ? { edges } : {}),
    }
  }

  for (const [id, raw] of Object.entries(nodesA)) {
    if (id in union || raw === null) continue

    const node = asObject(raw)

    union[id] = node

    for (const [label, value] of Object.entries(asObject(node.edges)))
      markAll({ marks: edgeMarks, source: id, label, value, kind: "removed" })
  }

  return {
    document: { ...b, nodes: union },
    layout: unionLayout({ ids: Object.keys(union), layoutA, layoutB }),
    highlight: { nodes: nodeMarks, edges: edgeMarks },
    diff,
  }
}

interface MergeLabelInput {
  marks: Map<string, HighlightKind>
  change: EdgeDiff
  value: JsonValue
}

/** b's value for a changed label, with a's removed guarded entries appended; marks set. */
function mergeLabel({ marks, change, value }: MergeLabelInput): JsonValue {
  const { source, label } = change

  if (change.kind === "added") {
    markAll({ marks, source, label, value, kind: "added" })

    return value
  }

  if (change.branches.length === 0 && !change.reordered) {
    // A single target that changed (or a value that is no edge target at all).
    markAll({ marks, source, label, value, kind: "changed" })

    return value
  }

  const entriesB = branchList(value)
  const removed = change.branches.filter((br) => br.kind === "removed")

  if (change.reordered)
    entriesB.forEach((_, i) => marks.set(edgeId({ source, edgeLabel: label, index: i }), "changed"))

  for (const br of change.branches) {
    if (br.indexB !== undefined && br.kind !== "removed")
      marks.set(edgeId({ source, edgeLabel: label, index: br.indexB }), br.kind)
  }

  if (removed.length === 0) return value

  const entriesA = branchList(change.before)
  const appended = removed.flatMap((br) => entriesA[br.indexA ?? -1] ?? [])

  appended.forEach((_, k) =>
    marks.set(edgeId({ source, edgeLabel: label, index: entriesB.length + k }), "removed"),
  )

  return [...entriesB, ...appended]
}

/** How many edges a route value draws: one per list item, one for a single target, else none. */
function targetCount(value: JsonValue | undefined): number {
  const target = edgeTarget(value)

  return target === null ? 0 : targetsOf(target).length
}

interface MarkAllInput {
  marks: Map<string, HighlightKind>
  source: string
  label: string
  value: JsonValue | undefined
  kind: HighlightKind
}

function markAll({ marks, source, label, value, kind }: MarkAllInput): void {
  const n = targetCount(value)

  for (let i = 0; i < n; i++) marks.set(edgeId({ source, edgeLabel: label, index: i }), kind)
}

interface NodeMessagesInput {
  fields: readonly FieldChange[]
  typeBefore: string | undefined
  type: string
}

function nodeMessages({ fields, typeBefore, type }: NodeMessagesInput): string[] {
  const out = typeBefore ? [`~ type: ${typeBefore} → ${type}`] : []

  return [...out, ...fields.map((f) => `${SYMBOL[f.kind]} ${f.path || "(value)"}`)]
}

function edgeMessage(change: EdgeDiff): string {
  return `${SYMBOL[change.kind]} ${joinPath({ prefix: "edges", path: change.label })}`
}

interface AppendMessageInput {
  marks: Map<string, NodeHighlight>
  id: string
  message: string
}

function appendMessage({ marks, id, message }: AppendMessageInput): void {
  const mark = marks.get(id)

  if (mark && !mark.messages?.includes(message))
    marks.set(id, { ...mark, messages: [...(mark.messages ?? []), message] })
}

interface UnionLayoutInput {
  ids: readonly string[]
  layoutA: JsonObject | null
  layoutB: JsonObject | null
}

function unionLayout({ ids, layoutA, layoutB }: UnionLayoutInput): JsonObject | null {
  const positions: JsonObject = {}

  for (const layout of [layoutA, layoutB]) {
    if (!layout || layout.format !== LAYOUT_FORMAT) continue

    Object.assign(positions, asObject(layout.nodes))
  }

  if (ids.length === 0 || !ids.every((id) => id in positions)) return null

  return { format: LAYOUT_FORMAT, direction: LAYOUT_DIRECTION, nodes: positions }
}
