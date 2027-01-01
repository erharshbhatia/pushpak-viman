/**
 * What the canvas needs to know about the engine: node types (palette, handles, colours),
 * each type's form (field plan), and the published subgraphs (a SUBGRAPH node's outcomes).
 * Loaded once from `/v1/builder/catalog/*` (src/entities/flow/api/catalog.ts).
 */
import type { NodeForm } from "./schema-form"

/** A node type as `GET /catalog/node-types` lists it. */
export interface NodeTypeInfo {
  type: string
  group: string
  traits: string[]
  required_edges: string[]
  optional_edges: string[]
  optional_edge_prefixes: string[]
  any_label: boolean
  common_edges: string[]
  runnable: boolean
}

/** A published flow another flow can reuse, as the catalog lists it. */
export interface SubgraphInfo {
  ref: string
  graph_id: string
  version: number
  title: string
  outcomes: string[]
}

/** Everything the canvas draws with: node types, their forms, and the reusable flows. */
export interface BuilderCatalog {
  nodeTypes: NodeTypeInfo[]
  /** Node type → its form (from `GET /catalog/node-types/{type}/schema`). */
  forms: Record<string, NodeForm>
  subgraphs: SubgraphInfo[]
}

/** Node type → field plan: what the document converter needs from the forms. */
export type Forms = Record<string, NodeForm["fields"]>

/** Node type → the fields of its form. */
export function formsOf(catalog: BuilderCatalog): Forms {
  return Object.fromEntries(
    Object.entries(catalog.forms).map(([type, form]) => [type, form.fields]),
  )
}
