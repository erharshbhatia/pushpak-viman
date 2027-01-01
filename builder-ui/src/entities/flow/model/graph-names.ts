/**
 * How a graph is called on screen: its title, never its id
 * (the id shows only under Advanced or as a tooltip), and who starts it in words instead of
 * ROOT / SUBGRAPH. Pure.
 */
import { lookup } from "@/shared/lib/guards"

import { humanize } from "./ids"

/** A graph's name: its title, or (for an untitled graph) its id read as words. */
export function graphTitle(graph: { graph_id: string; title?: string | null }): string {
  const title = graph.title?.trim()

  return title ? title : humanize(graph.graph_id)
}

/** Who starts a graph of each kind. */
const STARTED_BY = {
  ROOT: "Customers",
  SUBGRAPH: "Other workflows",
} satisfies Record<string, string>

/** The kind in words, for a badge or a column. */
export function startedBy(kind: string): string {
  return lookup(STARTED_BY, kind) ?? kind
}

/** The kind as a group heading: customer workflows and reusable parts. */
export function kindGroup(kind: string): string {
  return kind === "SUBGRAPH" ? "Reusable parts" : "Customer workflows"
}

/** A name as compared for clashes: trimmed, spaces collapsed, case ignored. */
function nameKey(name: string): string {
  return name.trim().replace(/\s+/g, " ").toLowerCase()
}

/**
 * The workflow already called `name`, if any: two workflows with one
 * name read as two identical rows in the library and the pickers.
 */
export function workflowNamed<G extends { graph_id: string; title?: string | null }>(
  name: string,
  graphs: readonly G[],
): G | undefined {
  const key = nameKey(name)

  return key ? graphs.find((g) => nameKey(graphTitle(g)) === key) : undefined
}
