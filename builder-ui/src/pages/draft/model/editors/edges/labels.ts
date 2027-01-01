/**
 * The edge labels a node may take, for the edge editor: the catalog's labels for its type
 * (required, optional, common), a SUBGRAPH's outcomes from the pinned subgraph, labels its own
 * config adds (the editor definition's `edgeLabels`), and `skip`, required while a guard is set.
 */
import { textOf, handleCatalog, handlesFor } from "@/entities/flow"
import type { NodeTypeOut, SubgraphOut } from "@/shared/api/builder/dto"
import type { JsonObject } from "@/shared/lib/json"

import type { LabelOption, NodeEditorDefinition } from "../types"

/** The way out a node takes when its run-only-if condition is false. */
export const SKIP_LABEL = "skip"

interface LabelOptionsInput {
  type: string
  config: JsonObject
  usedLabels: readonly string[]
  nodeTypes: readonly NodeTypeOut[]
  subgraphs: readonly SubgraphOut[]
  definition: Pick<NodeEditorDefinition, "edgeLabels"> | null
}

/** The edge labels a node may add, each marked required or common. */
export function labelOptions({
  type,
  config,
  usedLabels,
  nodeTypes,
  subgraphs,
  definition,
}: LabelOptionsInput): LabelOption[] {
  const catalog = handleCatalog(nodeTypes, subgraphs)
  const graph = typeof config.graph === "string" ? config.graph : undefined
  const out = new Map<string, LabelOption>()
  const configured = definition?.edgeLabels?.(config) ?? []

  for (const h of handlesFor({
    catalog,
    type,
    subgraphRef: graph,
    usedLabels,
    compact: false,
    configured,
  }))
    out.set(h.label, h)

  for (const label of configured) {
    if (!out.has(label)) out.set(label, { label, required: false, common: false })
  }

  if (textOf(config.guard).trim() !== "")
    out.set(SKIP_LABEL, { label: SKIP_LABEL, required: true, common: true })

  return [...out.values()]
}
