/**
 * The editor catalog for tests: node types and schemas from `fixtures/catalog.json`, and the
 * other catalog parts (tools, types, subgraphs, event sources, enums, functions) from
 * `fixtures/editor-catalog.json`, both built by the engine's own code. Plus one sample node
 * per node type: the first stored one, or a hand-written one for types no stored graph uses.
 */
import path from "node:path"

import type { EditorCatalog } from "@/entities/flow/api/editor-catalog"
import { NODE_TYPES, type NodeTypeName } from "@/entities/flow/model/node-types"
import { defined } from "@/shared/lib/defined"
import { isOneOf } from "@/shared/lib/guards"
import type { JsonObject } from "@/shared/lib/json"

import { catalogFixture, graphFixtures } from "./fixtures"
import { editorCatalogPartsAt } from "./support/catalog-readers"
import { objectAt, readJsonFile } from "./support/json"

const root = path.join(import.meta.dirname, "../fixtures/")

export function editorCatalogFixture(): EditorCatalog {
  const base = catalogFixture()
  const parts = editorCatalogPartsAt(
    readJsonFile(`${root}editor-catalog.json`),
    "editor-catalog.json",
  )

  return { ...parts, nodeTypes: base.nodeTypes, schemas: base.schemas }
}

/** Types no stored graph uses. */
const HAND_WRITTEN: Partial<Record<NodeTypeName, JsonObject>> = {
  FAIL: { type: "FAIL", reason: "'unexpected state'" },
}

export interface SampleNode {
  graphId: string
  nodeId: string
  spec: JsonObject
  node: JsonObject
}

export function sampleNodes(): Record<NodeTypeName, SampleNode> {
  const found: Partial<Record<NodeTypeName, SampleNode>> = {}

  for (const graph of graphFixtures()) {
    const nodes = objectAt(graph.spec.nodes, `${graph.graph_id}.nodes`)

    for (const [nodeId, value] of Object.entries(nodes)) {
      const raw = objectAt(value, `${graph.graph_id}.nodes.${nodeId}`)
      const type = raw.type

      if (!isOneOf(NODE_TYPES, type))
        throw new Error(`${graph.graph_id}.${nodeId}: type ${JSON.stringify(type)}`)

      found[type] ??= { graphId: graph.graph_id, nodeId, spec: graph.spec, node: raw }
    }
  }

  const spec = defined(graphFixtures()[0], "first graph fixture").spec

  for (const type of NODE_TYPES) {
    const node = HAND_WRITTEN[type]

    if (node)
      found[type] ??= {
        graphId: "hand_written",
        nodeId: `sample_${type.toLowerCase()}`,
        spec,
        node,
      }
  }

  const sample = (type: NodeTypeName): SampleNode => {
    const s = found[type]

    if (!s) throw new Error(`no sample ${type}`)

    return s
  }

  return {
    ACT: sample("ACT"),
    AGENT: sample("AGENT"),
    BRANCH: sample("BRANCH"),
    CHOOSE: sample("CHOOSE"),
    COLLECT: sample("COLLECT"),
    COMPLETE: sample("COMPLETE"),
    CONFIRM: sample("CONFIRM"),
    DECIDE: sample("DECIDE"),
    EXTRACT: sample("EXTRACT"),
    FAIL: sample("FAIL"),
    FETCH: sample("FETCH"),
    HANDOFF: sample("HANDOFF"),
    INFORM: sample("INFORM"),
    RESPOND: sample("RESPOND"),
    SET: sample("SET"),
    SUBGRAPH: sample("SUBGRAPH"),
    WAIT_EVENT: sample("WAIT_EVENT"),
    WAIT_TIMER: sample("WAIT_TIMER"),
  }
}
