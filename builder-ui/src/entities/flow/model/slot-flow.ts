import { defined } from "@/shared/lib/defined"
/**
 * Which saved values exist when a node runs: the builder's copy of
 * the engine's data-flow analysis (`engine/graph/analysis/dataflow.py`, graph-format V006), so
 * the panel offers and auto-fills only what the conversation has actually saved by then.
 *
 * - A slot is **always** set before a node when every path from the start writes it first (the
 *   linter's definite assignment: the writing edges dominate the node).
 * - It is **sometimes** set when at least one path does (a writing edge reaches the node).
 * - Otherwise it is **never** set there (a sibling branch, a later step, a refusal path).
 *
 * Writes are per exit, as in the engine: a lookup saves on `next` (not on `error` or a refusal,
 * and an optional call only maybe), an action on `confirmed`, a question on `next` or an answer's
 * own exit, `SET` its keys on `next`. Starts are the entry and `defaults.on_prompt_expired`. A
 * node no start reaches (just dropped, not connected yet) has no answer: `null`. Pure;
 * engine-generic.
 *
 * A ready-made flow saved whole (`SUBGRAPH` with `save_as: ctx`) writes what it gives back on
 * each outcome, as the engine's `SubgraphSpec.writes` does: the
 * names its Finish cards for that outcome all return (`outputsByOutcome`, the engine's
 * `SubgraphSummary.of`), read from the flow's published document (`FlowFacts`). While that
 * document is not loaded, the flow's declared outputs count as saved *sometimes*, so they are
 * offered (never called "not saved") but never filled in by themselves.
 */
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { entryOf } from "./entry"
import { nodeIds, specDefaults, specNodes, type NodeSpec } from "./spec"

/** Whether a slot is saved before a node on every path, some, or none. */
type Availability = "always" | "sometimes" | "never"

/** The slots saved before a node, on every path and on some. */
export interface SlotFlow {
  /** Slots written on every path into the node. */
  always: ReadonlySet<string>
  /** Slots written on at least one path into the node (includes `always`). */
  sometimes: ReadonlySet<string>
}

/** An exit of node `from` (read as `source`) to the node `to`. */
type Edge = { from: string; source: NodeSpec; label: string; to: string }

/** What the builder knows about the ready-made flows a document uses. */
export interface FlowFacts {
  /** The names flow `ref` (`id@version`) gives back when it ends with `outcome`; null: not known. */
  outputsOn(ref: string, outcome: string): readonly string[] | null
  /** The names flow `ref` declares it gives back (its interface); null: not known. */
  declaredOutputs(ref: string): readonly string[] | null
}

/** No facts about reused flows. */
export const NO_FLOW_FACTS: FlowFacts = { outputsOn: () => null, declaredOutputs: () => null }

/**
 * Outcome → the names every Finish card ending with it returns (the intersection when several
 * do), from a flow's document: the engine's `SubgraphSummary.of`.
 */
export function outputsByOutcome(spec: JsonObject): Map<string, string[]> {
  const out = new Map<string, string[]>()

  for (const node of specNodes(spec)) {
    if (node.type !== "COMPLETE" || node.outcome === null || node.outcome === "") continue

    const names = Object.keys(asObject(node.stored.output))
    const seen = out.get(node.outcome)

    out.set(node.outcome, seen ? seen.filter((n) => names.includes(n)) : names)
  }

  return out
}

/**
 * Facts from the flows catalog (declared outputs by ref) and the flow documents loaded so far
 * (by ref). A loaded document's outcome with no Finish card gives back nothing.
 */
export function flowFacts(
  subgraphs: readonly { ref: string; outputs: readonly { name: string }[] }[],
  documents: ReadonlyMap<string, JsonObject>,
): FlowFacts {
  const byOutcome = new Map<string, Map<string, string[]>>()

  for (const [ref, spec] of documents) byOutcome.set(ref, outputsByOutcome(spec))

  return {
    outputsOn: (ref, outcome) => {
      const found = byOutcome.get(ref)

      return found ? (found.get(outcome) ?? []) : null
    },
    declaredOutputs: (ref) =>
      subgraphs.find((s) => s.ref === ref)?.outputs.map((o) => o.name) ?? null,
  }
}

function slotOf(path: JsonValue | undefined): string | null {
  return typeof path === "string"
    ? (/^ctx\.([A-Za-z_][A-Za-z0-9_]*)/.exec(path)?.[1] ?? null)
    : null
}

function targetsOf(value: JsonValue | undefined): string[] {
  if (typeof value === "string") return value ? [value] : []

  if (!Array.isArray(value)) return []

  return value.flatMap((item) => {
    if (typeof item === "string") return [item]

    const to = asObject(item).to

    return typeof to === "string" && to ? [to] : []
  })
}

/** Every edge of the document whose source and target are nodes. */
function edgesOf(spec: JsonObject): Edge[] {
  const ids = new Set(nodeIds(spec))
  const out: Edge[] = []

  for (const source of specNodes(spec)) {
    for (const [label, value] of Object.entries(source.edges)) {
      for (const to of targetsOf(value))
        if (ids.has(to)) out.push({ from: source.id, source, label, to })
    }
  }

  return out
}

interface WritesOfInput {
  node: NodeSpec
  label: string
  facts?: FlowFacts
}

/**
 * The slots `node` writes when it leaves by `label`: `definite` on every such visit, `maybe`
 * on some (an optional lookup).
 */
export function writesOf({ node, label, facts = NO_FLOW_FACTS }: WritesOfInput): {
  definite: string[]
  maybe: string[]
} {
  const one = (ok: boolean): { definite: string[]; maybe: string[] } => {
    const slot = slotOf(node.saveAs)

    return { definite: ok && slot ? [slot] : [], maybe: [] }
  }

  // A node type this page does not know, or no type at all, writes nothing (the default).
  switch (node.type) {
    case "FETCH": {
      if (label !== "next") return { definite: [], maybe: [] }

      const definite: string[] = []
      const maybe: string[] = []

      for (const raw of Object.values(asObject(node.stored.calls))) {
        const call = asObject(raw)
        const slot = slotOf(call.save_as)

        if (slot) (call.optional === true ? maybe : definite).push(slot)
      }

      return { definite, maybe }
    }

    case "ACT":
      return one(label === "confirmed")
    case "CHOOSE":
      return one(label === "next" || label.startsWith("choice."))
    case "SET":
      return {
        definite:
          label === "next"
            ? Object.keys(asObject(node.stored.set)).flatMap((p) => slotOf(p) ?? [])
            : [],
        maybe: [],
      }
    case "SUBGRAPH": {
      if (node.saveAs !== "ctx") return one(true)

      // A whole-context save writes what the flow gives back on this outcome.
      const ref = node.graph ?? ""
      const known = facts.outputsOn(ref, label)

      if (known) return { definite: [...known], maybe: [] }

      return { definite: [], maybe: [...(facts.declaredOutputs(ref) ?? [])] }
    }

    case "AGENT":
    case "COLLECT":
    case "EXTRACT":
    case "DECIDE":
    case "WAIT_EVENT":
      return one(label === "next")
    default:
      return { definite: [], maybe: [] }
  }
}

function startsOf(spec: JsonObject): string[] {
  const ids = new Set(nodeIds(spec))
  const expired = specDefaults(spec).on_prompt_expired

  return [entryOf(spec) ?? "", typeof expired === "string" ? expired : ""].filter(
    (id) => id !== "" && ids.has(id),
  )
}

function intersect(a: ReadonlySet<string>, b: ReadonlySet<string>): Set<string> {
  return new Set([...a].filter((s) => b.has(s)))
}

function reachableFrom(starts: readonly string[], edges: readonly Edge[]): Set<string> {
  const seen = new Set(starts)
  const queue = [...starts]

  while (queue.length > 0) {
    const at = defined(queue.shift(), "queue.shift()")

    for (const e of edges) {
      if (e.from === at && !seen.has(e.to)) {
        seen.add(e.to)
        queue.push(e.to)
      }
    }
  }

  return seen
}

/** Every `id@version` a document's whole-context ready-made flows use (the documents to load). */
export function flowRefsOf(spec: JsonObject): string[] {
  const out = new Set<string>()

  for (const node of specNodes(spec)) {
    if (node.type === "SUBGRAPH" && node.saveAs === "ctx" && node.graph) out.add(node.graph)
  }

  return [...out]
}

/** What is saved before every node a start reaches (nodes it doesn't reach are absent). */
export function slotFlows(
  spec: JsonObject,
  facts: FlowFacts = NO_FLOW_FACTS,
): Map<string, SlotFlow> {
  const starts = startsOf(spec)
  const all = edgesOf(spec)
  const reachable = reachableFrom(starts, all)
  const edges = all.filter((e) => reachable.has(e.from) && reachable.has(e.to))
  const written = new Map<string, { definite: string[]; maybe: string[] }>()
  const writes = (e: Edge) => {
    const key = `${e.from}\u0000${e.label}`
    let found = written.get(key)

    if (!found) {
      found = writesOf({ node: e.source, label: e.label, facts })
      written.set(key, found)
    }

    return found
  }
  const everySlot = new Set<string>()

  for (const e of edges) {
    const w = writes(e)

    for (const s of [...w.definite, ...w.maybe]) everySlot.add(s)
  }

  const incoming = new Map<string, Edge[]>()

  for (const id of reachable) incoming.set(id, [])

  for (const e of edges) defined(incoming.get(e.to), "incoming.get(e.to)").push(e)

  const isStart = new Set(starts)

  // Must (intersection, starting from "everything") and may (union, starting from nothing),
  // iterated to a fixed point as the linter does.
  const must = new Map<string, Set<string>>()
  const may = new Map<string, Set<string>>()

  for (const id of reachable) {
    must.set(id, isStart.has(id) ? new Set() : new Set(everySlot))
    may.set(id, new Set())
  }

  let changed = true

  while (changed) {
    changed = false

    for (const id of reachable) {
      const into = defined(incoming.get(id), "incoming.get(id)")

      if (!isStart.has(id) && into.length > 0) {
        const next = into
          .map(
            (e) =>
              new Set<string>([
                ...defined(must.get(e.from), "must.get(e.from)"),
                ...writes(e).definite,
              ]),
          )
          .reduce((a, b) => intersect(a, b))

        if (next.size !== defined(must.get(id), "must.get(id)").size) {
          must.set(id, next)
          changed = true
        }
      }

      const union = new Set(may.get(id))

      for (const e of into) {
        const w = writes(e)

        for (const s of [...defined(may.get(e.from), "may.get(e.from)"), ...w.definite, ...w.maybe])
          union.add(s)
      }

      if (union.size !== defined(may.get(id), "may.get(id)").size) {
        may.set(id, union)
        changed = true
      }
    }
  }

  const out = new Map<string, SlotFlow>()

  for (const id of reachable) {
    const always = defined(must.get(id), "must.get(id)")

    out.set(id, { always, sometimes: new Set([...defined(may.get(id), "may.get(id)"), ...always]) })
  }

  return out
}

interface SlotFlowAtInput {
  spec: JsonObject
  nodeId: string
  facts?: FlowFacts
}

/** What is saved before `nodeId`, or null when no start reaches it. */
export function slotFlowAt({
  spec,
  nodeId,
  facts = NO_FLOW_FACTS,
}: SlotFlowAtInput): SlotFlow | null {
  return slotFlows(spec, facts).get(nodeId) ?? null
}

/** Whether `slot` is saved before the node on every path, some, or none. */
export function availabilityOf(flow: SlotFlow, slot: string): Availability {
  if (flow.always.has(slot)) return "always"

  return flow.sometimes.has(slot) ? "sometimes" : "never"
}

interface SkippedSaveInput {
  spec: JsonObject
  reader: string
  slot: string
  facts?: FlowFacts
}

/**
 * A way into `reader` on which `slot` has not been saved: the exit (`label`) of `node` that
 * leaves without saving it, nearest the reader first. Null when every way in saves it, or the
 * reader is not reached from a start. Sends a "read before every path has saved it" finding to
 * the exit that needs fixing.
 */
export function skippedSave({
  spec,
  reader,
  slot,
  facts = NO_FLOW_FACTS,
}: SkippedSaveInput): { node: string; label: string } | null {
  const flows = slotFlows(spec, facts)
  const all = edgesOf(spec)
  const seen = new Set<string>([reader])
  const queue = [reader]

  while (queue.length > 0) {
    const at = defined(queue.shift(), "queue.shift()")

    for (const e of all) {
      if (e.to !== at || !flows.has(e.from)) continue

      const written = writesOf({ node: e.source, label: e.label, facts }).definite
      const saved = new Set([...defined(flows.get(e.from), "flows.get(e.from)").always, ...written])

      if (!saved.has(slot)) return { node: e.from, label: e.label }

      if (!seen.has(e.from)) {
        seen.add(e.from)
        queue.push(e.from)
      }
    }
  }

  return null
}
