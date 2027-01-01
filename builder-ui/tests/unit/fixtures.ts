/**
 * The committed fixtures: every stored graph version, the catalog and the engine's codes, all
 * written by `npm run build:fixtures` from the graphs under `fixtures/engine/graphs`.
 */
import { readdirSync } from "node:fs"
import path from "node:path"

import type { BuilderCatalog, NodeTypeInfo, SubgraphInfo } from "@/entities/flow/model/catalog"
import { nodeForm, type NodeForm } from "@/entities/flow/model/schema-form"
import type { PydanticSchema } from "@/shared/api/builder/json-schema"
import type { JsonObject, JsonValue } from "@/shared/lib/json"

import { catalogFileAt } from "./support/catalog-readers"
import { listAt, numberAt, objectAt, readJsonFile, textAt } from "./support/json"

const root = path.join(import.meta.dirname, "../fixtures/")

export interface GraphFixture {
  graph_id: string
  version: number
  kind: "ROOT" | "SUBGRAPH"
  spec: JsonObject
  layout: JsonObject | null
}

/** A stored graph version as `build:fixtures` writes it. */
export function parseGraphFixture(value: JsonValue, what = "graph fixture"): GraphFixture {
  const file = objectAt(value, what)
  const kind = file.kind

  if (kind !== "ROOT" && kind !== "SUBGRAPH")
    throw new TypeError(`${what}: kind is ${JSON.stringify(kind)}`)

  return {
    graph_id: textAt(file.graph_id, `${what}.graph_id`),
    version: numberAt(file.version, `${what}.version`),
    kind,
    spec: objectAt(file.spec, `${what}.spec`),
    layout:
      file.layout === null || file.layout === undefined
        ? null
        : objectAt(file.layout, `${what}.layout`),
  }
}

function graphsIn(folder: string): GraphFixture[] {
  return readdirSync(`${root}${folder}`)
    .filter((name) => name.endsWith(".json"))
    .toSorted()
    .map((name) => parseGraphFixture(readJsonFile(`${root}${folder}/${name}`), name))
}

export function graphFixtures(): GraphFixture[] {
  return graphsIn("graphs")
}

/** The repo's demo graphs (`../graphs`), which change on their own: assert no names from them. */
export function demoGraphs(): GraphFixture[] {
  return graphsIn("demo")
}

export function graphFixture(graphId: string): GraphFixture {
  const found = graphFixtures().find((g) => g.graph_id === graphId)

  if (!found) throw new Error(`no fixture ${graphId}`)

  return found
}

interface CatalogFile {
  nodeTypes: NodeTypeInfo[]
  schemas: Record<string, PydanticSchema>
  subgraphs: SubgraphInfo[]
}

export function catalogFixture(): BuilderCatalog & { schemas: Record<string, PydanticSchema> } {
  const file: CatalogFile = catalogFileAt(readJsonFile(`${root}catalog.json`), "catalog.json")
  const forms: Record<string, NodeForm> = {}

  for (const [type, schema] of Object.entries(file.schemas)) forms[type] = nodeForm(schema)

  return { nodeTypes: file.nodeTypes, forms, subgraphs: file.subgraphs, schemas: file.schemas }
}

/** The source graphs: `<id>/graph.yaml` and, for most, `<id>/tests.yaml`. */
export const engineGraphsDir = `${root}engine/graphs/`

export interface EngineCodes {
  refusal: string[]
  problem: string[]
  validation: string[]
}

/** Every refusal, problem and validation code the engine had when the fixtures were built. */
export function engineCodes(): EngineCodes {
  const file = objectAt(readJsonFile(`${root}engine/codes.json`), "engine/codes.json")
  const codesAt = (key: keyof EngineCodes) =>
    listAt(file[key], `engine/codes.json ${key}`).map((code, i) =>
      textAt(code, `engine/codes.json ${key}[${i}]`),
    )

  return {
    refusal: codesAt("refusal"),
    problem: codesAt("problem"),
    validation: codesAt("validation"),
  }
}
