/**
 * Read-only views of a graph document for the version viewer: a node's spec and its
 * outgoing edges, the subgraphs a graph pins (`SUBGRAPH` nodes, `graph: id@version`), and a
 * summary of every non-node section. Pure: no React, no SDK.
 */
import { type JsonObject, type JsonValue } from "@/shared/lib/json"

import { exitsOf, specNodes } from "./spec"

/** A pinned graph: its id and version. */
interface GraphRef {
  graphId: string
  version: number
}

/** `find_account@1` → `{graphId, version}`; anything else → null. */
export function parseRef(ref: unknown): GraphRef | null {
  if (typeof ref !== "string") return null

  const match = /^([a-z][a-z0-9_]*)@([1-9][0-9]*)$/.exec(ref)

  if (!match?.[1] || !match[2]) return null

  return { graphId: match[1], version: Number(match[2]) }
}

/** A `SUBGRAPH` node and the graph version it pins. */
interface SubgraphUse extends GraphRef {
  nodeId: string
  ref: string
}

/** Every `SUBGRAPH` node and the version it pins, in node order. */
export function subgraphUses(spec: JsonObject): SubgraphUse[] {
  const out: SubgraphUse[] = []

  for (const { id: nodeId, type, stored: node } of specNodes(spec)) {
    if (type !== "SUBGRAPH") continue

    const ref = parseRef(node.graph)

    if (ref && typeof node.graph === "string") out.push({ nodeId, ref: node.graph, ...ref })
  }

  return out
}

/** One outgoing edge of a node, as the version viewer lists it. */
interface OutEdge {
  label: string
  /** Position in a guarded list (0 for a plain target). */
  index: number
  to: string
  /** The guard of a guarded entry; null for the fallback or a plain target. */
  when: string | null
  guarded: boolean
}

/** A node's outgoing edges, label by label, guarded entries in order. */
export function outEdges(node: JsonObject): OutEdge[] {
  const out: OutEdge[] = []

  for (const { label, target } of exitsOf(node.edges)) {
    if (target.form === "single")
      out.push({ label, index: 0, to: target.to, when: null, guarded: false })
    else {
      target.entries.forEach(({ to, when }, index) => {
        out.push({ label, index, to, when, guarded: true })
      })
    }
  }

  return out
}

/** A node's own fields (without `type` and `edges`), dropping unset (`null`) ones. */
export function nodeFields(node: JsonObject): JsonObject {
  const out: JsonObject = {}

  for (const [key, value] of Object.entries(node)) {
    if (key === "type" || key === "edges" || value === null) continue

    out[key] = value
  }

  return out
}

/** A top-level section of a document, summarised for the version viewer. */
export interface SectionSummary {
  name: string
  /** `empty` for null, `{}` or `[]`. */
  shape: "object" | "list" | "value" | "empty"
  /** Entries of an object or list section; 1 for a value. */
  size: number
  /** Top-level keys of an object section (e.g. the response names). */
  keys: string[]
  value: JsonValue
}

/** Order the graph format lists sections in (graph-format.md §2); others follow by name. */
const SECTION_ORDER = [
  "graph",
  "entry",
  "interface",
  "intents",
  "requires",
  "params",
  "context",
  "types",
  "responses",
  "prompts",
  "policies",
  "defaults",
]

/** Every top-level section except `nodes`, in a stable reading order. */
export function sectionSummaries(spec: JsonObject): SectionSummary[] {
  const names = Object.keys(spec)
    .filter((k) => k !== "nodes")
    .toSorted((x, y) => sectionRank(x) - sectionRank(y) || x.localeCompare(y))

  return names.map((name) => summarise(name, spec[name] ?? null))
}

function sectionRank(name: string): number {
  const i = SECTION_ORDER.indexOf(name)

  return i < 0 ? SECTION_ORDER.length : i
}

function summarise(name: string, value: JsonValue): SectionSummary {
  if (Array.isArray(value)) {
    return { name, shape: value.length ? "list" : "empty", size: value.length, keys: [], value }
  }

  if (value !== null && typeof value === "object") {
    const keys = Object.keys(value)

    return { name, shape: keys.length ? "object" : "empty", size: keys.length, keys, value }
  }

  return {
    name,
    shape: value === null ? "empty" : "value",
    size: value === null ? 0 : 1,
    keys: [],
    value,
  }
}

/** Indented JSON for read-only display. */
export function pretty(value: JsonValue | undefined): string {
  return JSON.stringify(value ?? null, null, 2)
}
