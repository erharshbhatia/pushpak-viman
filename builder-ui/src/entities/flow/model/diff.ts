/**
 * Structural diff of two graph documents (graph-format.md §2, §6), for the version diff:
 * nodes added, removed or changed (field level, edges excluded), edges added,
 * removed or changed per `(source node, edge label)` (guarded branch lists entry by entry),
 * and every non-node section field by field. Pure: no React, no SDK.
 *
 * Equality ignores key order (JSONB keeps none) and treats `null` like an absent key: stored
 * versions spell unset optional fields as `null` while a hand-written draft may leave them out,
 * and the engine reads both the same way.
 */
import { asObject, canonical, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { edgeTarget } from "./spec"

export type ChangeKind = "added" | "removed" | "changed"

/** One changed value at a dotted path (`tool`, `input.account`, `[1].when`, `graph.title`). */
export interface FieldChange {
  path: string
  kind: ChangeKind
  before?: JsonValue
  after?: JsonValue
}

export interface NodeDiff {
  id: string
  kind: ChangeKind
  /** The node type (b's when present, else a's). */
  type: string
  /** The type changed from this one. */
  typeBefore?: string
  /** Field changes outside `type` and `edges` (empty for added and removed nodes). */
  fields: FieldChange[]
  /** True when only the node's edges changed. */
  edgesOnly: boolean
}

/** One guarded-list entry's fate, by its index in a and in b. */
export interface BranchChange {
  kind: ChangeKind
  /** Index in a (removed, changed). */
  indexA?: number
  /** Index in b (added, changed). */
  indexB?: number
  to?: string
  fields: FieldChange[]
}

export interface EdgeDiff {
  source: string
  label: string
  kind: ChangeKind
  before?: JsonValue
  after?: JsonValue
  /** For guarded lists (either side a list): entry by entry. Empty for single targets. */
  branches: BranchChange[]
  /** The guarded entries kept their content but not their order. */
  reordered: boolean
}

export interface SectionDiff {
  /** Top-level key of the document (`graph`, `intents`, `responses`, `entry`, ...). */
  section: string
  kind: ChangeKind
  /** Paths are relative to the section (empty path: the section's own value). */
  fields: FieldChange[]
}

export interface GraphDiff {
  nodes: NodeDiff[]
  edges: EdgeDiff[]
  sections: SectionDiff[]
}

export interface DiffCounts {
  added: number
  removed: number
  changed: number
}

interface DiffDocumentsInput {
  a: JsonObject
  b: JsonObject
}

/** Diff two graph documents (`a` the older side, `b` the newer). */
export function diffDocuments({ a, b }: DiffDocumentsInput): GraphDiff {
  const nodesA = asObject(a.nodes)
  const nodesB = asObject(b.nodes)
  const nodes: NodeDiff[] = []
  const edges: EdgeDiff[] = []

  for (const id of unionKeys(nodesA, nodesB)) {
    const inA = present(nodesA[id])
    const inB = present(nodesB[id])
    const nodeA = asObject(nodesA[id])
    const nodeB = asObject(nodesB[id])
    const nodeEdges = diffEdges({
      source: id,
      edgesA: asObject(nodeA.edges),
      edgesB: asObject(nodeB.edges),
    })

    edges.push(...nodeEdges)

    if (!inA || !inB) {
      nodes.push({
        id,
        kind: inB ? "added" : "removed",
        type: typeOf(inB ? nodeB : nodeA),
        fields: [],
        edgesOnly: false,
      })
      continue
    }

    const fields = diffValues({
      before: withoutKeys(nodeA, "type", "edges"),
      after: withoutKeys(nodeB, "type", "edges"),
    })
    const typeA = typeOf(nodeA)
    const typeB = typeOf(nodeB)

    if (fields.length === 0 && nodeEdges.length === 0 && typeA === typeB) continue

    nodes.push({
      id,
      kind: "changed",
      type: typeB,
      ...(typeA !== typeB ? { typeBefore: typeA } : {}),
      fields,
      edgesOnly: fields.length === 0 && typeA === typeB,
    })
  }

  const sections: SectionDiff[] = []

  for (const section of unionKeys(withoutKeys(a, "nodes"), withoutKeys(b, "nodes"))) {
    const before = a[section]
    const after = b[section]

    if (same(before, after)) continue

    const kind = changeKind({ before, after })

    sections.push({ section, kind, fields: diffValues({ before, after }) })
  }

  return { nodes, edges, sections }
}

export function isEmptyDiff(diff: GraphDiff): boolean {
  return diff.nodes.length === 0 && diff.edges.length === 0 && diff.sections.length === 0
}

export function countNodes(diff: GraphDiff): DiffCounts {
  return count(diff.nodes)
}

export function countEdges(diff: GraphDiff): DiffCounts {
  return count(diff.edges)
}

function count(items: readonly { kind: ChangeKind }[]): DiffCounts {
  const out: DiffCounts = { added: 0, removed: 0, changed: 0 }

  for (const item of items) out[item.kind] += 1

  return out
}

interface DiffEdgesInput {
  source: string
  edgesA: JsonObject
  edgesB: JsonObject
}

/** Edges of one node, label by label (label order of b, then labels only in a). */
function diffEdges({ source, edgesA, edgesB }: DiffEdgesInput): EdgeDiff[] {
  const out: EdgeDiff[] = []

  for (const label of unionKeys(edgesB, edgesA)) {
    const before = edgesA[label]
    const after = edgesB[label]

    if (same(before, after)) continue

    const kind = changeKind({ before, after })
    const guarded = Array.isArray(before) || Array.isArray(after)
    const { branches, reordered } = guarded
      ? diffBranches({ entriesA: branchList(before), entriesB: branchList(after) })
      : { branches: [], reordered: false }

    out.push({
      source,
      label,
      kind,
      ...(present(before) ? { before } : {}),
      ...(present(after) ? { after } : {}),
      branches,
      reordered,
    })
  }

  return out
}

/** A label's value as guarded entries: a plain `label: target` is one entry `{to}`. */
export function branchList(value: JsonValue | undefined): JsonObject[] {
  const target = edgeTarget(value)

  if (target === null) return []

  return target.form === "single" ? [{ to: target.to }] : target.entries.map((e) => e.stored)
}

interface DiffBranchesInput {
  entriesA: readonly JsonObject[]
  entriesB: readonly JsonObject[]
}

/**
 * Match guarded entries: identical entries first (in order), then entries with the same
 * target (`to`) as changed, then what is left of b as added and of a as removed.
 */
export function diffBranches({ entriesA, entriesB }: DiffBranchesInput): {
  branches: BranchChange[]
  reordered: boolean
} {
  const matchedA = new Map<number, number>() // index in a → index in b
  const matchedB = new Set<number>()
  const keysA = entriesA.map((e) => canonical(normalise(e)))
  const keysB = entriesB.map((e) => canonical(normalise(e)))

  keysB.forEach((key, ib) => {
    const ia = keysA.findIndex((k, i) => k === key && !matchedA.has(i))

    if (ia >= 0) {
      matchedA.set(ia, ib)
      matchedB.add(ib)
    }
  })
  const identical = [...matchedA.entries()].toSorted(([x], [y]) => x - y).map(([, ib]) => ib)
  const reordered = identical.some((ib, i) => i > 0 && ib < (identical[i - 1] ?? -1))

  const branches: BranchChange[] = []
  const pairedA = new Set<number>()

  entriesB.forEach((entryB, ib) => {
    if (matchedB.has(ib)) return

    const to = entryB.to
    const ia = entriesA.findIndex((e, i) => !matchedA.has(i) && !pairedA.has(i) && same(e.to, to))

    if (ia >= 0) {
      pairedA.add(ia)
      branches.push({
        kind: "changed",
        indexA: ia,
        indexB: ib,
        ...targetOf(entryB),
        fields: diffValues({ before: entriesA[ia], after: entryB }),
      })
    } else {
      branches.push({ kind: "added", indexB: ib, ...targetOf(entryB), fields: [] })
    }
  })
  entriesA.forEach((entryA, ia) => {
    if (matchedA.has(ia) || pairedA.has(ia)) return

    branches.push({ kind: "removed", indexA: ia, ...targetOf(entryA), fields: [] })
  })

  return { branches, reordered }
}

function targetOf(entry: JsonObject): { to?: string } {
  return typeof entry.to === "string" ? { to: entry.to } : {}
}

interface DiffValuesInput {
  before: JsonValue | undefined
  after: JsonValue | undefined
  path?: string
}

/**
 * Field-level changes between two values. Objects recurse key by key; arrays of the same
 * length recurse index by index; arrays of different lengths and scalars change as a whole.
 */
export function diffValues({ before, after, path = "" }: DiffValuesInput): FieldChange[] {
  if (same(before, after)) return []

  if (!present(before)) return [{ path, kind: "added", after }]

  if (!present(after)) return [{ path, kind: "removed", before }]

  if (isObject(before) && isObject(after)) {
    return unionKeys(before, after).flatMap((key) =>
      diffValues({ before: before[key], after: after[key], path: join({ path, key }) }),
    )
  }

  if (Array.isArray(before) && Array.isArray(after) && before.length === after.length) {
    return before.flatMap((item, i) =>
      diffValues({ before: item, after: after[i], path: `${path}[${i}]` }),
    )
  }

  return [{ path, kind: "changed", before, after }]
}

interface JoinPathInput {
  prefix: string
  path: string
}

/** A change's path for display: `prefix.path` (`prefix[i]` for an index), or the part given. */
export function joinPath({ prefix, path }: JoinPathInput): string {
  if (!path) return prefix

  if (!prefix) return path

  return path.startsWith("[") ? `${prefix}${path}` : `${prefix}.${path}`
}

interface JoinInput {
  path: string
  key: string
}

function join({ path, key }: JoinInput): string {
  const safe = /^[A-Za-z_][A-Za-z0-9_-]*$/.test(key) ? key : JSON.stringify(key)

  return path ? `${path}.${safe}` : safe
}

interface ChangeKindInput {
  before: JsonValue | undefined
  after: JsonValue | undefined
}

/** Added when only `after` has a value, removed when only `before` has one, else changed. */
function changeKind({ before, after }: ChangeKindInput): ChangeKind {
  if (!present(before)) return "added"

  return present(after) ? "changed" : "removed"
}

function present(value: JsonValue | undefined): value is JsonValue {
  return value !== undefined && value !== null
}

function same(a: JsonValue | undefined, b: JsonValue | undefined): boolean {
  return canonical(normalise(a ?? null)) === canonical(normalise(b ?? null))
}

/** Drop `null` object members (null ≡ absent), recursively. */
function normalise(value: JsonValue): JsonValue {
  if (Array.isArray(value)) return value.map(normalise)

  if (isObject(value)) {
    const out: JsonObject = {}

    for (const [key, item] of Object.entries(value)) if (item !== null) out[key] = normalise(item)

    return out
  }

  return value
}

function isObject(value: JsonValue | undefined): value is JsonObject {
  return value !== null && typeof value === "object" && !Array.isArray(value)
}

/** Keys of both objects: `first`'s order, then the ones only in `second`. */
function unionKeys(first: JsonObject, second: JsonObject): string[] {
  return [...new Set([...Object.keys(first), ...Object.keys(second)])]
}

function withoutKeys(object: JsonObject, ...keys: string[]): JsonObject {
  const out: JsonObject = { ...object }

  for (const key of keys) delete out[key]

  return out
}

function typeOf(node: JsonObject): string {
  return typeof node.type === "string" ? node.type : "UNKNOWN"
}
