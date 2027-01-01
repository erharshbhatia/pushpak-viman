/**
 * Import a graph document the author pastes or picks (a `graph.yaml`, or the JSON a version or
 * draft carries as `spec`): parse it, and read the graph id and kind the draft will be created
 * under. The document itself is then validated by the API (`POST /validate`) before any draft
 * is created; this module only turns text into a document.
 */
import { parse as parseYaml } from "yaml"

import { specHeader } from "@/entities/flow"
import { isObject } from "@/shared/lib/guards"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { isGraphId } from "./graph-id"

/** Whether `value` is a valid graph id, re-exported from `graph-id.ts` for the unit tests. */
export { isGraphId }

/** A parsed document with the id and kind it names, or why the text is not one. */
export type ImportResult =
  | {
      ok: true
      document: JsonObject
      graphId: string | null
      kind: "ROOT" | "SUBGRAPH" | null
      /** Tests the document carries (a whole draft or version as JSON has `scenarios`). */
      scenarios: JsonValue[]
    }
  | { ok: false; error: string }

/** Parse pasted or picked text (YAML or JSON) into a graph document. */
export function parseGraphDocument(text: string): ImportResult {
  if (text.trim() === "") return { ok: false, error: "the document is empty" }

  let parsed: unknown

  try {
    // YAML is a superset of JSON, so one parser reads both. Dates stay text, as in the API.
    parsed = parseYaml(text, { schema: "core", uniqueKeys: true, maxAliasCount: 100 })
  } catch (error) {
    return {
      ok: false,
      error: `not valid YAML or JSON: ${error instanceof Error ? error.message : String(error)}`,
    }
  }

  if (!isObject(parsed)) {
    return { ok: false, error: "the document must be a mapping (graph, nodes, ...)" }
  }

  const candidate = parsed
  // A whole draft or version answer (`{graph_id, spec, ...}`): import its `spec`.
  const document: unknown =
    isJson(candidate.spec) && typeof candidate.spec === "object" && candidate.spec !== null
      ? asObject(candidate.spec)
      : candidate

  if (!isJsonObject(document))
    return { ok: false, error: "the document holds values that are not JSON (e.g. dates)" }

  const graph = specHeader(document)
  const id = graph.id !== null && isGraphId(graph.id) ? graph.id : null
  const kind = graph.kind === "ROOT" || graph.kind === "SUBGRAPH" ? graph.kind : null
  const scenarios =
    Array.isArray(candidate.scenarios) && isJson(candidate.scenarios) ? candidate.scenarios : []

  return { ok: true, document, graphId: id, kind, scenarios }
}

function isJson(value: unknown): value is JsonValue {
  if (value === null || ["string", "number", "boolean"].includes(typeof value)) {
    return typeof value !== "number" || Number.isFinite(value)
  }

  if (Array.isArray(value)) return value.every(isJson)

  if (typeof value === "object") {
    if (Object.getPrototypeOf(value) !== Object.prototype) return false

    return isObject(value) && Object.values(value).every(isJson)
  }

  return false
}

/** A JSON value that is a mapping (not a list). */
function isJsonObject(value: unknown): value is JsonObject {
  return isObject(value) && isJson(value)
}

interface RetargetInput {
  document: JsonObject
  graphId: string
  kind: "ROOT" | "SUBGRAPH"
}

/** A document for `graphId`/`kind`: the imported one with `graph.id`/`graph.kind` set to match. */
export function retarget({ document, graphId, kind }: RetargetInput): JsonObject {
  return { ...document, graph: { ...asObject(document.graph), id: graphId, kind } }
}
