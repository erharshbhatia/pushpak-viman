/**
 * "Duplicate this branch" (for long drafts, where
 * eight near-identical refusal branches took 347 of 903 actions). Pure edit on the
 * working document.
 *
 * - The branch is the node plus every node reachable only from it: a node joins when each way into
 *   it comes from the branch. A node something else also leads to, the start, and the shared
 *   "Conversation ended" ending stay out; the copy's exits to them go to those same nodes.
 * - Copies keep their settings (messages and fields); each gets a new id from its new name,
 *   "<name> (copy)" (`clipboard.copyName`), so the author renames it. Exits between branch nodes
 *   lead to the copies; the copied root has no way in until the caller attaches it.
 * - The copy is placed beside the original: the whole branch moves by one offset to the nearest
 *   free spot (right, then below, then further out) that covers no other node.
 */
import type { Point } from "@/entities/flow"
import {
  copyName,
  isConversationEnd,
  edgesJson,
  outgoingOf,
  withFlowPositions,
  type FlowCopy,
  nodeIdFromName,
  TITLE_PROPERTY,
  titleOf,
  hasNode,
  nodeIds,
  specNode,
  specNodes,
} from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject } from "@/shared/lib/json"

/** A drawn node's box (left, top, width, height). */
export interface Box {
  x: number
  y: number
  w: number
  h: number
}

/** Space kept between the branch and its copy. */
export const BRANCH_GAP = 48

const typeOf = (node: JsonObject) => (typeof node.type === "string" ? node.type : "")

/** The node and every node reachable only from it, the node first. Empty when it is not a node. */
export function branchOf(spec: JsonObject, rootId: string): string[] {
  if (!hasNode(spec, rootId)) return []

  const ids = nodeIds(spec)
  const known = new Set(ids)
  const targets = new Map<string, string[]>()
  const incoming = new Map<string, Set<string>>()

  for (const id of ids) {
    const to = [...new Set(outgoingOf(spec, id).flatMap((g) => g.targets.map((t) => t.to)))].filter(
      (t) => known.has(t),
    )

    targets.set(id, to)

    for (const t of to) incoming.set(t, (incoming.get(t) ?? new Set()).add(id))
  }

  const reachable = new Set<string>()
  const queue = [rootId]

  while (queue.length) {
    for (const t of targets.get(defined(queue.pop(), "queue.pop()")) ?? []) {
      if (t !== rootId && !reachable.has(t)) {
        reachable.add(t)
        queue.push(t)
      }
    }
  }

  const shared = (id: string) => {
    const node = specNode(spec, id)

    return (
      id === spec.entry ||
      (node !== null && isConversationEnd({ id, type: node.type, config: node.stored }))
    )
  }
  const inside = new Set([rootId, ...[...reachable].filter((id) => !shared(id))])

  // A node with a way in from outside the branch is shared, and so is everything only it leads to.
  for (let changed = true; changed;) {
    changed = false

    // Deleting the entry being visited leaves the rest of a Set's iteration as it was.
    for (const id of inside) {
      if (id !== rootId && [...(incoming.get(id) ?? [])].some((from) => !inside.has(from))) {
        inside.delete(id)
        changed = true
      }
    }
  }

  return [rootId, ...ids.filter((id) => id !== rootId && inside.has(id))]
}

const overlaps = (a: Box, b: Box) =>
  a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h

interface BranchOffsetInput {
  branch: readonly Box[]
  others: readonly Box[]
}

/**
 * How far to move `branch` (the boxes of its nodes) so it covers none of `others`: beside it, else
 * below, else further out.
 */
export function branchOffset({ branch, others }: BranchOffsetInput): Point {
  if (branch.length === 0) return { x: 0, y: 0 }

  const left = Math.min(...branch.map((b) => b.x))
  const top = Math.min(...branch.map((b) => b.y))
  const width = Math.max(...branch.map((b) => b.x + b.w)) - left + BRANCH_GAP
  const height = Math.max(...branch.map((b) => b.y + b.h)) - top + BRANCH_GAP
  const free = (o: Point) =>
    !branch.some((b) => others.some((x) => overlaps({ ...b, x: b.x + o.x, y: b.y + o.y }, x)))
  const tries: Point[] = []

  for (let k = 1; k <= 12; k++) {
    tries.push({ x: k * width, y: 0 }, { x: 0, y: k * height }, { x: k * width, y: k * height })
  }

  return tries.find(free) ?? defined(tries[tries.length - 1], "tries[tries.length - 1]")
}

/** A copied branch: the document with the copy, and which node became which. */
export interface BranchCopy {
  copy: FlowCopy
  /** Original id → the copy's id, for every node copied. */
  ids: ReadonlyMap<string, string>
  /** The copy of the node that was asked for: the one to attach to an exit. */
  root: string
}

interface DuplicateBranchInput {
  source: FlowCopy
  rootId: string
  nameOf: (id: string) => string
  boxes: ReadonlyMap<string, Box>
}

/**
 * Copy the branch at `rootId`. `nameOf` gives the name a node goes by (its card name) when it has
 * no title; `boxes` are the nodes as drawn (those missing are left unplaced). Null when `rootId` is
 * not a node.
 */
export function duplicateBranch({
  source,
  rootId,
  nameOf,
  boxes,
}: DuplicateBranchInput): BranchCopy | null {
  const branch = branchOf(source.spec, rootId)

  if (branch.length === 0) return null

  const stored = new Map(specNodes(source.spec).map((node) => [node.id, node.stored]))
  const takenIds = new Set(stored.keys())
  const takenNames = new Set(
    [...stored.keys()].map(
      (id) => titleOf({ spec: source.spec, layout: source.layout, id }) ?? nameOf(id),
    ),
  )
  const ids = new Map<string, string>()
  const titles = new Map<string, string>()

  for (const id of branch) {
    const title = copyName(
      titleOf({ spec: source.spec, layout: source.layout, id }) ?? nameOf(id),
      takenNames,
    )

    takenNames.add(title)
    const newId = nodeIdFromName({
      name: title,
      taken: takenIds,
      fallback: typeOf(stored.get(id) ?? {}).toLowerCase() || "step",
    })

    takenIds.add(newId)
    ids.set(id, newId)
    titles.set(id, title)
  }

  const added: JsonObject = {}

  for (const id of branch) {
    const node: JsonObject = {
      ...structuredClone(stored.get(id) ?? {}),
      [TITLE_PROPERTY]: defined(titles.get(id), "titles.get(id)"),
    }

    if ("edges" in (stored.get(id) ?? {})) {
      // outgoingOf reads fresh labels on every call, so they can be retargeted in place.
      const labels = outgoingOf(source.spec, id)

      for (const g of labels) for (const t of g.targets) t.to = ids.get(t.to) ?? t.to

      node.edges = edgesJson(labels)
    }

    added[defined(ids.get(id), "ids.get(id)")] = node
  }

  const spec = { ...source.spec, nodes: { ...asObject(source.spec.nodes), ...added } }
  const inBranch = new Set(branch)
  const drawn = branch.flatMap((id) =>
    boxes.has(id) ? [defined(boxes.get(id), "boxes.get(id)")] : [],
  )
  const others = [...boxes].flatMap(([id, b]) => (inBranch.has(id) ? [] : [b]))
  const offset = branchOffset({ branch: drawn, others })
  const placed = new Map<string, Point>()

  for (const id of branch) {
    const box = boxes.get(id)

    if (box)
      placed.set(defined(ids.get(id), "ids.get(id)"), { x: box.x + offset.x, y: box.y + offset.y })
  }

  const layout = placed.size > 0 ? withFlowPositions(source.layout, placed) : source.layout

  return { copy: { spec, layout }, ids, root: defined(ids.get(rootId), "ids.get(rootId)") }
}
