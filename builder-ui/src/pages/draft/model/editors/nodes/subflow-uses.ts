/** Which ready-made flows a document uses, and which flows are helpers internal to another. */
import { specNodes } from "@/entities/flow"
import type { SubgraphOut } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

const REF = /^([a-z][a-z0-9_]*)@([1-9][0-9]*)$/

interface InternalFlowsInput {
  uses: ReadonlyMap<string, ReadonlySet<string>>
  subgraphs: readonly SubgraphOut[]
  graphId: string
}

/**
 * Subgraph ids marked internal, or used by exactly one root graph other than `graphId` (helpers
 * of that flow).
 */
export function internalFlows({ uses, subgraphs, graphId }: InternalFlowsInput): Set<string> {
  const out = new Set<string>()

  for (const sub of subgraphs) {
    if ("internal" in sub && sub.internal === true) out.add(sub.graph_id)

    const users = uses.get(sub.graph_id)

    if (users && users.size === 1 && !users.has(graphId)) out.add(sub.graph_id)
  }

  return out
}

/** Every subgraph id a document's SUBGRAPH nodes use. */
export function flowsUsedBy(spec: JsonObject): string[] {
  const out = new Set<string>()

  for (const node of specNodes(spec)) {
    const match = node.type === "SUBGRAPH" && node.graph !== null ? REF.exec(node.graph) : null

    if (match) out.add(defined(match[1], "match[1]"))
  }

  return [...out]
}
