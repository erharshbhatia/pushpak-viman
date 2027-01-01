/**
 * Which output handles (edge labels) a node shows: the node type's required and optional
 * labels from the catalog, a SUBGRAPH node's outcomes from the pinned subgraph's interface, the
 * common labels (`error`, `timeout`, `unknown`, `skip`), and any label its edges already use
 * (dotted ones such as `business_error.NOT_FOUND`, BRANCH `switch` values).
 *
 * Compact (the default view): required labels, the ones in use, and the ones the node's own
 * settings call for (`configured`: a time limit → `timeout`, a 'run only if' condition →
 * `skip`, a CHOOSE's fixed answers → one `choice.<answer>` exit each).
 * Expanded ("+ more exits" on the card) shows every label it may take, so a new edge can start
 * from any of them. Once every answer of a CHOOSE has its own exit, `next` ("any other answer")
 * is no longer required.
 */
import type { NodeTypeInfo, SubgraphInfo } from "./catalog"
import type { StubKind, Stubs } from "./declutter"

/** One output handle of a node: its label, and whether it is required or common. */
interface HandleSpec {
  label: string
  required: boolean
  common: boolean
}

/** Node types and reusable flows by name, for working out handles. */
export interface HandleCatalog {
  types: ReadonlyMap<string, NodeTypeInfo>
  subgraphs: ReadonlyMap<string, SubgraphInfo>
}

export function handleCatalog(
  nodeTypes: readonly NodeTypeInfo[],
  subgraphs: readonly SubgraphInfo[],
): HandleCatalog {
  return {
    types: new Map(nodeTypes.map((t) => [t.type, t])),
    subgraphs: new Map(subgraphs.map((s) => [s.ref, s])),
  }
}

const SINKS = new Set(["COMPLETE", "FAIL"])
const NEXT = "next"

/** The exit of one fixed answer of a CHOOSE: `choice.<answer>`, the answer as listed. */
export const CHOICE_PREFIX = "choice."

/**
 * One exit per fixed answer of a CHOOSE, from its `choices` (a list, or the list as JSON text
 * the way canvas properties hold it); none for options from data or an unreadable value.
 */
export function answerExits(choices: unknown): string[] {
  let list = choices

  if (typeof list === "string") {
    try {
      list = JSON.parse(list)
    } catch {
      return []
    }
  }

  if (!Array.isArray(list)) return []

  return list.flatMap((c) => (typeof c === "string" && c !== "" ? [`${CHOICE_PREFIX}${c}`] : []))
}

interface HandlesForInput {
  catalog: HandleCatalog
  type: string
  subgraphRef: string | undefined
  usedLabels: Iterable<string>
  compact?: boolean
  configured?: readonly string[]
}

interface AddInput {
  label: string
  required: boolean
  common?: boolean
}

/** The output handles a node shows: required, configured, used, then the common ones. */
export function handlesFor({
  catalog,
  type,
  subgraphRef,
  usedLabels,
  compact = false,
  configured = [],
}: HandlesForInput): HandleSpec[] {
  const info = catalog.types.get(type)

  if (!info || SINKS.has(type)) return []

  const out = new Map<string, HandleSpec>()
  const add = ({ label, required, common = false }: AddInput) => {
    if (!out.has(label)) out.set(label, { label, required, common })
  }

  info.required_edges.forEach((l) => add({ label: l, required: true }))

  if (type === "SUBGRAPH" && subgraphRef) {
    catalog.subgraphs.get(subgraphRef)?.outcomes.forEach((l) => add({ label: l, required: true }))
  }

  if (!compact) info.optional_edges.forEach((l) => add({ label: l, required: false }))

  configured.forEach((l) =>
    add({ label: l, required: false, common: info.common_edges.includes(l) }),
  )
  const used = [...usedLabels]

  for (const label of used)
    add({ label, required: false, common: info.common_edges.includes(label) })

  if (!compact) info.common_edges.forEach((l) => add({ label: l, required: false, common: true }))

  const answers = configured.filter((l) => l.startsWith(CHOICE_PREFIX))
  const next = out.get(NEXT)

  if (next && answers.length > 0 && answers.every((a) => used.includes(a))) {
    // Every answer has its own exit, so `next` is optional (hidden when compact and unused).
    if (compact && !used.includes(NEXT)) out.delete(NEXT)
    else out.set(NEXT, { ...next, required: false })
  }

  return [...out.values()]
}

/** The part of an edge handles read. */
interface EdgeLike {
  id: string
  source: string
  target: string
  sourceHandle?: string | null | undefined
}

/** "→ target" for an edge into a shared end point, "↺ target" for a loop back. */
function stubNote(kind: StubKind, target: string): string {
  return `${kind === "loop" ? "↺" : "→"} ${target}`
}

interface NoteForInput {
  edges: readonly EdgeLike[]
  stubs: Stubs
  nodeId: string
  label: string
}

/** The note a chip shows when the edge leaving it is drawn as a stub. */
export function noteFor({ edges, stubs, nodeId, label }: NoteForInput): string | undefined {
  for (const e of edges) {
    if (e.source !== nodeId || (e.sourceHandle ?? "") !== label) continue

    const kind = stubs.edges.get(e.id)

    if (kind) return stubNote(kind, e.target)
  }

  return undefined
}
