/**
 * Edits the flow canvas makes, as pure functions on the working document:
 * each takes `{spec, layout}` and returns the next one, so the draft session's `edit` stores it
 * and undo restores it. The canvas keeps no graph state of its own.
 *
 * - Positions: the flow canvas lays a workflow out by itself (rows, ELK). A step the author
 *   placed keeps its spot in `layout.nodes.<id>.flow: {x, y}`. That is layout only: never the
 *   spec, so never the checksum. It sits beside the old canvas's `x`/`y`, which are drawn for
 *   other card sizes and direction and so are not reused.
 * - Exits: a node's `edges` are read and written through the edge editor's outgoing model
 *   (`outgoing.ts`) and the safe-connection rule (`connect.ts`), so a used exit is never turned
 *   into `next: [{to: a}, {to: b}]` and lists keep their conditions and extra keys.
 * - New nodes get ids as a save would give them (`assignIds` in `document.ts`): from the name,
 *   else `<type>_<n>`; the first node placed is the start (`entry.ts`).
 * - Deleting a node drops (or moves, with reconnect) the edges into it, its position, and moves
 *   the start to the first node left when it was the start; the nodes that lost an exit are
 *   reported so the canvas can mark them (`canvas-edits.ts`).
 */
import type { NodeProperties, Point } from "@/entities/flow/model/canvas-node"
import type { Forms } from "@/entities/flow/model/catalog"
import {
  documentToCanvas,
  LAYOUT_DIRECTION,
  LAYOUT_FORMAT,
  nodeConfigOf,
  nodePropertiesOf,
} from "@/entities/flow/model/document"
import { withAutomaticEntry } from "@/entities/flow/model/entry"
import { nodeIdFromName } from "@/entities/flow/model/ids"
import { TITLE_PROPERTY, titleOf } from "@/entities/flow/model/node-title"
import type { FieldPlan } from "@/entities/flow/model/schema-form"
import { asObject, canonical, type JsonObject } from "@/shared/lib/json"

import { copyNode, pasteNode, type CopiedNode } from "./clipboard"
import { connectLabels, type ConnectChoice } from "./connect"
import { readOutgoing, removeBranch, setTarget, type OutgoingLabel } from "./outgoing"
import { retarget, type IncomingEdge } from "./reconnect"
import { hasNode, nodeIds, specNode } from "./spec"

/** The parts of the working copy the canvas edits. */
export interface FlowCopy {
  spec: JsonObject
  layout: JsonObject | null
}

/** The key under `layout.nodes.<id>` that holds the flow canvas's position. */
export const FLOW_POSITION = "flow"

// --- positions (layout only) -------------------------------------------------------------

/** The flow positions the author placed, by node id. */
export function flowPositions(layout: JsonObject | null): Map<string, Point> {
  const out = new Map<string, Point>()

  for (const [id, raw] of Object.entries(asObject(layout?.nodes))) {
    const p = asObject(asObject(raw)[FLOW_POSITION])

    if (typeof p.x === "number" && typeof p.y === "number") out.set(id, { x: p.x, y: p.y })
  }

  return out
}

/** `layout` with these nodes placed (rounded); other keys and other nodes' entries kept. */
export function withFlowPositions(
  layout: JsonObject | null,
  positions: ReadonlyMap<string, Point>,
): JsonObject {
  const base: JsonObject = layout ?? {
    format: LAYOUT_FORMAT,
    direction: LAYOUT_DIRECTION,
    nodes: {},
  }
  const nodes: JsonObject = { ...asObject(base.nodes) }

  for (const [id, p] of positions) {
    nodes[id] = {
      ...asObject(nodes[id]),
      [FLOW_POSITION]: { x: Math.round(p.x), y: Math.round(p.y) },
    }
  }

  return { ...base, nodes }
}

/** "Tidy up": every flow position forgotten, so the canvas lays the whole flow out again. */
export function clearFlowPositions(layout: JsonObject | null): JsonObject | null {
  if (!layout || flowPositions(layout).size === 0) return layout

  const nodes: JsonObject = {}

  for (const [id, raw] of Object.entries(asObject(layout.nodes))) {
    const { [FLOW_POSITION]: _gone, ...rest } = asObject(raw)

    if (Object.keys(rest).length > 0) nodes[id] = rest
  }

  return { ...layout, nodes }
}

/** Moving nodes: their positions only, so the spec (and its checksum) never changes. */
export function moveNodes(copy: FlowCopy, positions: ReadonlyMap<string, Point>): FlowCopy {
  if (positions.size === 0) return copy

  return { spec: copy.spec, layout: withFlowPositions(copy.layout, positions) }
}

// --- exits ---------------------------------------------------------------------------------

/** A node's exits as the edge editor sees them. */
export function outgoingOf(spec: JsonObject, nodeId: string): OutgoingLabel[] {
  const node = specNode(spec, nodeId)

  if (!node || !("edges" in node.stored)) return []

  return readOutgoing(
    nodeId,
    documentToCanvas({ spec: { nodes: { [nodeId]: node.stored } }, layout: null, forms: {} }).edges,
  )
}

/** Outgoing labels → a node's `edges` value; labels with no target are left out. */
export function edgesJson(labels: readonly OutgoingLabel[]): JsonObject {
  const out: JsonObject = {}

  for (const group of labels) {
    if (group.targets.length === 0) continue

    const only = group.targets[0]

    if (group.form !== "list" && group.targets.length === 1 && only) {
      out[group.label] = only.to
      continue
    }

    const entries: JsonObject[] = []

    for (const t of group.targets) {
      const entry: JsonObject = { ...t.extra }

      if (t.when !== undefined) entry.when = t.when

      entry.to = t.to
      entries.push(entry)
    }

    out[group.label] = entries
  }

  return out
}

interface WithOutgoingInput {
  spec: JsonObject
  nodeId: string
  labels: readonly OutgoingLabel[]
}

/**
 * `spec` with `nodeId`'s exits set to `labels` (its `edges` key kept, as `{}` when none are left).
 */
export function withOutgoing({ spec, nodeId, labels }: WithOutgoingInput): JsonObject {
  const node = specNode(spec, nodeId)

  if (!node) return spec

  return {
    ...spec,
    nodes: { ...asObject(spec.nodes), [nodeId]: { ...node.stored, edges: edgesJson(labels) } },
  }
}

interface ExitTargetInput {
  spec: JsonObject
  source: string
  label: string
}

/** Where `source`'s exit `label` goes now (its first target), or null when it is free. */
export function exitTarget({ spec, source, label }: ExitTargetInput): string | null {
  return outgoingOf(spec, source).find((g) => g.label === label)?.targets[0]?.to ?? null
}

interface ConnectExitInput {
  spec: JsonObject
  source: string
  label: string
  target: string
  choice?: ConnectChoice
}

/**
 * Connect `source`'s exit `label` to `target`. A free exit just connects; a used one does what
 * the author chose (`replace` the target, or add a `condition` to choose between them).
 */
export function connectExit({
  spec,
  source,
  label,
  target,
  choice = "replace",
}: ConnectExitInput): JsonObject {
  if (!hasNode(spec, source) || !hasNode(spec, target)) return spec

  return withOutgoing({
    spec,
    nodeId: source,
    labels: connectLabels({ labels: outgoingOf(spec, source), label, target, choice }),
  })
}

/** One exit of a node, as an edge id names it (`<source>--<label>--<index>`, `document.ts`). */
export interface ExitRef {
  label: string
  index: number
}

interface ExitOfEdgeIdInput {
  source: string
  edgeId: string
}

/** The exit an edge id of `source` names, or null when the id is not one of its edges. */
export function exitOfEdgeId({ source, edgeId }: ExitOfEdgeIdInput): ExitRef | null {
  const prefix = `${source}--`

  if (!edgeId.startsWith(prefix)) return null

  const rest = edgeId.slice(prefix.length)
  const cut = rest.lastIndexOf("--")

  if (cut <= 0) return null

  const index = Number(rest.slice(cut + 2))

  return Number.isInteger(index) && index >= 0 ? { label: rest.slice(0, cut), index } : null
}

interface RetargetExitsInput {
  spec: JsonObject
  source: string
  edgeIds: readonly string[]
  to: string
}

/** These exits of `source` (by edge id) sent to `to`: a line moved to another step (reconnect). */
export function retargetExits({ spec, source, edgeIds, to }: RetargetExitsInput): JsonObject {
  if (!hasNode(spec, to)) return spec

  let labels = outgoingOf(spec, source)

  for (const id of edgeIds) {
    const exit = exitOfEdgeId({ source, edgeId: id })

    if (exit) labels = setTarget({ labels, label: exit.label, index: exit.index, to })
  }

  return withOutgoing({ spec, nodeId: source, labels })
}

interface RemoveExitsInput {
  spec: JsonObject
  source: string
  edgeIds: readonly string[]
}

/** These exits of `source` (by edge id) removed; a list keeps its other branches. */
export function removeExits({ spec, source, edgeIds }: RemoveExitsInput): JsonObject {
  const exits = edgeIds
    .flatMap((id) => {
      const exit = exitOfEdgeId({ source, edgeId: id })

      return exit ? [exit] : []
    })
    .toSorted((a, b) => b.index - a.index)

  if (exits.length === 0) return spec

  let labels = outgoingOf(spec, source)

  for (const e of exits) labels = removeBranch({ labels, label: e.label, index: e.index })

  return withOutgoing({ spec, nodeId: source, labels })
}

// --- nodes ---------------------------------------------------------------------------------

/**
 * A node to add: its type, and where it goes (left out, the canvas places it: the automatic layout,
 * or a free spot in a drawing placed by hand); a name, settings and a fixed id when known.
 */
export interface NewNode {
  type: string
  at?: Point
  /** The name the author gave it (its `title`), which also makes its id. */
  title?: string
  /** Its settings (no `type`); `edges` included when it comes with exits. */
  config?: JsonObject
  /** A fixed id (the shared ending): used when free. */
  id?: string
}

/**
 * The id a new node gets, as a save would give it: a free fixed id, its name's slug,
 * else `<type>_<n>`.
 */
export function newNodeId(spec: JsonObject, node: Pick<NewNode, "type" | "title" | "id">): string {
  const taken = new Set(nodeIds(spec))

  if (node.id && !taken.has(node.id)) return node.id

  const fallback = node.type.toLowerCase()

  if (node.title?.trim()) return nodeIdFromName({ name: node.title.trim(), taken, fallback })

  for (let n = 1; ; n++) if (!taken.has(`${fallback}_${n}`)) return `${fallback}_${n}`
}

/** A node an edit added: the document after the edit, and the new node's id. */
export interface AddedNode {
  copy: FlowCopy
  id: string
}

/** Add a node (placed at `at`); the first node of a graph becomes its start. */
export function addNode(copy: FlowCopy, node: NewNode): AddedNode {
  const id = newNodeId(copy.spec, node)
  const { type: _type, ...settings } = node.config ?? {}
  const entry: JsonObject = { type: node.type, ...settings }
  const title = node.title?.trim()

  if (title) entry[TITLE_PROPERTY] = title

  const spec = withAutomaticEntry({
    ...copy.spec,
    nodes: { ...asObject(copy.spec.nodes), [id]: entry },
  })
  const layout = node.at ? withFlowPositions(copy.layout, new Map([[id, node.at]])) : copy.layout

  return { copy: { spec, layout }, id }
}

interface InsertNodeBeforeInput {
  copy: FlowCopy
  target: string
  node: NewNode
}

/**
 * "Add a lookup before it" on the document: a new node in front of `target`. Every way
 * into `target` from another node goes to the new one, whose `next` leads on to `target`, and the
 * start moves to it when `target` was the start. Null when `target` is not a node.
 */
export function insertNodeBefore({ copy, target, node }: InsertNodeBeforeInput): AddedNode | null {
  if (!hasNode(copy.spec, target)) return null

  const added = addNode(copy, {
    ...node,
    config: { ...node.config, edges: { next: target } },
  })
  let spec = added.copy.spec

  for (const source of new Set(incomingOf(copy.spec, target).map((e) => e.source))) {
    spec = withOutgoing({
      spec,
      nodeId: source,
      labels: retarget({ labels: outgoingOf(spec, source), from: target, to: added.id }),
    })
  }

  if (copy.spec.entry === target) spec = { ...spec, entry: added.id }

  return { copy: { ...added.copy, spec }, id: added.id }
}

/** The exit a new next step is connected from, and what to do when that exit is in use. */
export interface NextFrom {
  source: string
  label: string
  choice?: ConnectChoice
}

interface AddNextNodeInput {
  copy: FlowCopy
  node: NewNode
  from: NextFrom
}

/** Add a node and connect `from`'s exit to it ("What happens next?"). */
export function addNextNode({ copy, node, from }: AddNextNodeInput): AddedNode {
  const added = addNode(copy, node)
  const spec = connectExit({
    spec: added.copy.spec,
    source: from.source,
    label: from.label,
    target: added.id,
    choice: from.choice ?? "replace",
  })

  return { copy: { ...added.copy, spec }, id: added.id }
}

/** What a deletion did to the nodes left: by source node, the exits that now lead nowhere. */
export type BrokenExits = Map<string, string[]>

/** What `deleteNodes` gives back: the document after the deletion, and the exits it broke. */
export interface DeletedNodes {
  copy: FlowCopy
  broken: BrokenExits
}

interface DeleteNodesInput {
  copy: FlowCopy
  ids: readonly string[]
  reconnectTo?: string | null
}

/**
 * Delete nodes. Edges from other nodes into them move to `reconnectTo` when given, else they
 * are dropped and reported in `broken`. Their positions go too, and the start moves to the
 * first node left when it was deleted.
 */
export function deleteNodes({ copy, ids, reconnectTo = null }: DeleteNodesInput): DeletedNodes {
  const gone = new Set(ids.filter((id) => hasNode(copy.spec, id)))
  const broken: BrokenExits = new Map()

  if (gone.size === 0) return { copy, broken }

  const to = reconnectTo !== null && !gone.has(reconnectTo) ? reconnectTo : null
  const nodes: JsonObject = {}

  for (const [id, raw] of Object.entries(asObject(copy.spec.nodes))) {
    if (gone.has(id)) continue

    const labels = outgoingOf(copy.spec, id)
    const hits = labels.some((g) => g.targets.some((t) => gone.has(t.to)))

    if (!hits) {
      nodes[id] = raw
      continue
    }

    let next: OutgoingLabel[]

    if (to !== null) {
      next = labels

      for (const target of gone) next = retarget({ labels: next, from: target, to })
    } else {
      const lost = labels.flatMap((g) => (g.targets.some((t) => gone.has(t.to)) ? [g.label] : []))

      broken.set(id, [...new Set(lost)])
      next = labels.flatMap((g) => {
        const targets = g.targets.filter((t) => !gone.has(t.to))

        return targets.length > 0 ? [{ ...g, targets }] : []
      })
    }

    nodes[id] = { ...asObject(raw), edges: edgesJson(next) }
  }

  const spec = withAutomaticEntry({ ...copy.spec, nodes })
  let layout = copy.layout

  if (layout) {
    const placed = asObject(layout.nodes)

    if ([...gone].some((id) => id in placed)) {
      layout = {
        ...layout,
        nodes: Object.fromEntries(Object.entries(placed).filter(([id]) => !gone.has(id))),
      }
    }
  }

  return { copy: { spec, layout }, broken }
}

/** The edges from other nodes into `nodeId`: what deleting it would drop or move. */
export function incomingOf(spec: JsonObject, nodeId: string): IncomingEdge[] {
  const out: IncomingEdge[] = []

  for (const id of nodeIds(spec)) {
    if (id === nodeId) continue

    for (const g of outgoingOf(spec, id)) {
      for (const t of g.targets) if (t.to === nodeId) out.push({ source: id, label: g.label })
    }
  }

  return out
}

interface CopyOfInput {
  copy: FlowCopy
  nodeId: string
  forms: Forms
  at: Point
  name?: string
}

/** The node as the clipboard copies it: type, settings (no exits), position and name. */
export function copyOf({ copy, nodeId, forms, at, name }: CopyOfInput): CopiedNode | null {
  const node = documentToCanvas({ spec: copy.spec, layout: copy.layout, forms }).nodes.find(
    (n) => n.id === nodeId,
  )

  return node ? copyNode({ ...node, position: at }, name) : null
}

interface PasteCopiedInput {
  copy: FlowCopy
  clip: CopiedNode
  at: Point
  forms: Forms
  takenNames: ReadonlySet<string>
}

/**
 * Paste the clipboard's node at `at`: "<name> (copy)" (unique among `takenNames`), an id from
 * that name, the original's settings and no exits.
 */
export function pasteCopied({ copy, clip, at, forms, takenNames }: PasteCopiedInput): AddedNode {
  const pasted = pasteNode({
    copy: clip,
    taken: new Set(nodeIds(copy.spec)),
    position: at,
    takenNames,
  })
  const { config } = nodeConfigOf(pasted.data.properties, forms[pasted.type] ?? [])
  const { [TITLE_PROPERTY]: title, ...settings } = config

  const node: NewNode = { type: pasted.type, at, id: pasted.id, config: settings }

  if (typeof title === "string") node.title = title

  return addNode(copy, node)
}

interface SetNodeTitleInput {
  spec: JsonObject
  nodeId: string
  title: string
}

/** `spec` with the node's name (`title`) set; a blank name removes it. */
export function setNodeTitle({ spec, nodeId, title }: SetNodeTitleInput): JsonObject {
  const node = specNode(spec, nodeId)

  if (!node) return spec

  const { [TITLE_PROPERTY]: _old, ...rest } = node.stored
  const trimmed = title.trim()
  const next: JsonObject = trimmed ? { ...rest, [TITLE_PROPERTY]: trimmed } : rest

  return { ...spec, nodes: { ...asObject(spec.nodes), [nodeId]: next } }
}

// --- node settings (the side panel) -------------------------------------------------

/** A node's type and its settings as the side panel's editors read them. */
export interface TypedProperties {
  type: string
  properties: NodeProperties
}

interface NodePropertiesInInput {
  copy: FlowCopy
  nodeId: string
  forms: Forms
}

/**
 * A node's settings as the side panel's editors read them (canvas properties, `document.ts`): what
 * `documentToCanvas` would give the node, its name included. Null when there is no such node.
 */
export function nodePropertiesIn({
  copy,
  nodeId,
  forms,
}: NodePropertiesInInput): TypedProperties | null {
  const node = specNode(copy.spec, nodeId)

  if (!node) return null

  const { type, stored } = node
  const title = titleOf({ spec: copy.spec, layout: copy.layout, id: nodeId })
  const config = title !== null ? { ...stored, [TITLE_PROPERTY]: title } : stored

  return { type, properties: nodePropertiesOf({ id: nodeId, config, plan: forms[type] ?? [] }) }
}

/** What writing a node's settings gives: the next spec, or the fields that did not decode. */
export interface PropertiesEdit {
  spec: JsonObject
  problems: string[]
}

interface WithNodePropertiesInput {
  spec: JsonObject
  nodeId: string
  properties: NodeProperties
  plan: readonly FieldPlan[]
}

/**
 * `spec` with the node's settings taken from the panel's `properties` (decoded as a save decodes
 * them, `nodeConfigOf`); its type and exits are kept. While a field does not decode the spec
 * is left as it is and the field is named in `problems` (`<node>.<field>: <reason>`, as a
 * save names it).
 */
export function withNodeProperties({
  spec,
  nodeId,
  properties,
  plan,
}: WithNodePropertiesInput): PropertiesEdit {
  const node = specNode(spec, nodeId)

  if (!node) return { spec, problems: [] }

  const { config, problems } = nodeConfigOf(properties, plan)

  if (problems.length > 0) return { spec, problems: problems.map((p) => `${nodeId}.${p}`) }

  const old = node.stored
  const { type: _type, edges: _edges, ...settings } = config
  const next: JsonObject = { type: old.type ?? "UNKNOWN", ...settings }

  if ("edges" in old) next.edges = old.edges ?? {}

  if (canonical(next) === canonical(old)) return { spec, problems: [] }

  return { spec: { ...spec, nodes: { ...asObject(spec.nodes), [nodeId]: next } }, problems: [] }
}

/**
 * The node's stored settings (everything but its type and exits), canonical; '' when it is gone.
 */
export function settingsKey(spec: JsonObject, nodeId: string): string {
  const node = specNode(spec, nodeId)

  if (!node) return ""

  const { type: _type, edges: _edges, ...settings } = node.stored

  return canonical(settings)
}
