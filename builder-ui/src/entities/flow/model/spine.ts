/**
 * The main path of a flow: what happens when everything goes well, drawn as one
 * straight column down the middle of the canvas.
 *
 * From the entry, follow the "success-like" exit of each step: `next`, "It worked", "Yes", the
 * first answer or case, "Identified", "Found"… An exit that reads as a failure ("If something
 * goes wrong", "If time runs out", "No", "Not identified", "Anything else"…) costs more, and so
 * does a later exit in business order. A path that ends in a failure ending (a FAIL, a hand-off
 * to a person, a finish whose outcome reads as a failure such as NOT_PAID or EXPIRED) or in a
 * dead end costs more than one that ends well. The main path is the cheapest path from the
 * entry; loops back are never followed. Pure and engine-generic: it reads only edge labels,
 * node types and outcomes.
 */
import { defined } from "@/shared/lib/defined"

/** The part of a node the main path reads. */
export interface SpineNode {
  id: string
  type: string
  /** A finish's outcome code (`PAID`, `NOT_PAID`), when it has one. */
  outcome?: string | undefined
}

/** The part of an edge the main path reads. */
export interface SpineEdge {
  id: string
  source: string
  target: string
  /** The edge label (`next`, `yes`, `IDENTIFIED`, `business_error.NOT_FOUND`). */
  label: string
}

/** Node types that end a conversation, or hand it to a person. */
export const TERMINAL_TYPES = new Set(["COMPLETE", "FAIL", "HANDOFF"])

const FAILURE_LABELS = new Set([
  "error",
  "timeout",
  "failed",
  "unknown",
  "no",
  "false",
  "exhausted",
  "skip",
  "default",
  "turn",
  "release",
  "sla_breach",
  "low_confidence",
  "attachment",
])
const FAILURE_PREFIXES = ["business_error.", "hint."]
/** Words that make a code (an exit or an outcome) read as a failure. */
const FAILURE_WORDS =
  /(^|_)(NOT|NO|FAIL|FAILED|FAILURE|ERROR|EXPIRED|ABANDONED|DECLINED|CANCELLED|CANCELED|LOCKED|MANUAL|DISPUTE|LOST|TIMEOUT|BREACH|BREACHED|UNRESOLVED|ESCALATE|ESCALATED|REJECTED|INVALID|DENIED|HANDED)(_|$)/

/** Whether an exit label reads as something going wrong. */
export function isFailureLabel(label: string): boolean {
  if (FAILURE_LABELS.has(label)) return true

  if (FAILURE_PREFIXES.some((p) => label.startsWith(p))) return true

  return FAILURE_WORDS.test(label.toUpperCase())
}

/** Whether a node is an ending that went wrong (a FAIL, a hand-off, a finish like NOT_PAID). */
export function isFailureEnding(node: SpineNode): boolean {
  if (node.type === "FAIL" || node.type === "HANDOFF") return true

  if (node.type !== "COMPLETE") return false

  return typeof node.outcome === "string" && FAILURE_WORDS.test(node.outcome.toUpperCase())
}

const FAILURE_EXIT_COST = 3
const ORDER_COST = 0.1
const BAD_END_COST = 4

/** The main path: its nodes from the entry, and the edges between them. */
export interface MainPath {
  /** Node ids from the entry, in order. */
  nodes: string[]
  /** The ids of the edges between them. */
  edges: string[]
}

export const NO_PATH: MainPath = { nodes: [], edges: [] }

interface MainPathInput {
  nodes: readonly SpineNode[]
  edges: readonly SpineEdge[]
  entry: string | null
  rankOf?: (edge: SpineEdge) => number
}

/**
 * The main path from `entry` over `edges` (loops back already left out). `rankOf` is an exit's
 * place in its step's business order (0 first); edges of one label keep their list order.
 */
export function mainPath({ nodes, edges, entry, rankOf = () => 0 }: MainPathInput): MainPath {
  const byId = new Map(nodes.map((n) => [n.id, n]))

  if (entry === null || !byId.has(entry)) return NO_PATH

  const out = new Map<string, SpineEdge[]>()

  for (const e of edges) {
    if (!byId.has(e.target) || e.source === e.target) continue

    out.set(e.source, [...(out.get(e.source) ?? []), e])
  }

  const edgeCost = (e: SpineEdge) =>
    (isFailureLabel(e.label) ? FAILURE_EXIT_COST : 0) + ORDER_COST * rankOf(e)

  // Cheapest cost to an ending from each node, by a depth-first walk (iterative: a long chain
  // must not overflow the stack). A node met again while still open is a cycle: not followed.
  const best = new Map<string, { cost: number; via: SpineEdge | null }>()
  const open = new Set<string>()
  const stack: { id: string; next: number }[] = [{ id: entry, next: 0 }]

  open.add(entry)

  while (stack.length > 0) {
    const top = defined(stack[stack.length - 1], "stack[stack.length - 1]")
    const exits = out.get(top.id) ?? []

    if (top.next < exits.length) {
      const e = defined(exits[top.next++], "exits[top.next++]")

      if (!best.has(e.target) && !open.has(e.target)) {
        open.add(e.target)
        stack.push({ id: e.target, next: 0 })
      }

      continue
    }

    stack.pop()
    open.delete(top.id)
    const node = defined(byId.get(top.id), "byId.get(top.id)")
    let choice: { cost: number; via: SpineEdge | null } | null = null

    if (TERMINAL_TYPES.has(node.type)) {
      // An ending (a hand-off included) ends the main path there.
      choice = { cost: isFailureEnding(node) ? BAD_END_COST : 0, via: null }
    } else {
      for (const e of exits) {
        const after = best.get(e.target)

        if (!after) continue

        const cost = edgeCost(e) + after.cost

        if (!choice || cost < choice.cost - 1e-9) choice = { cost, via: e }
      }
    }

    best.set(top.id, choice ?? { cost: BAD_END_COST, via: null })
  }

  const path: MainPath = { nodes: [entry], edges: [] }
  const seen = new Set([entry])

  for (let at = best.get(entry)?.via; at; at = best.get(at.target)?.via) {
    if (seen.has(at.target)) break

    seen.add(at.target)
    path.nodes.push(at.target)
    path.edges.push(at.id)
  }

  return path
}
