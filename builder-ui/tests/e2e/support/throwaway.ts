/**
 * Throwaway drafts for specs that must never touch anyone else's drafts: a copy of a stored
 * graph (or any spec) under an id with the spec's own prefix, deleted by the spec, and a guard that
 * every other draft is unchanged at the end.
 */
import { defined } from "@/shared/lib/defined"
import { isObject } from "@/shared/lib/guards"
import { type JsonObject, type JsonValue } from "@/shared/lib/json"

import { numberAt, objectAt, objectsAt, readJsonBody, textAt } from "../../unit/support/json"
import { API } from "./backend"

const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }

export type Json = JsonObject
export interface Draft {
  revision: number
  kind: "ROOT" | "SUBGRAPH"
  spec: Json
  layout: Json | null
  scenarios: Json[]
}
export interface Version {
  kind: "ROOT" | "SUBGRAPH"
  checksum: string
  spec: Json
  layout: Json | null
  scenarios: Json[]
}

function kindAt(value: JsonValue | undefined): "ROOT" | "SUBGRAPH" {
  if (value === "ROOT" || value === "SUBGRAPH") return value

  throw new TypeError(`not a graph kind: ${JSON.stringify(value)}`)
}

const layoutAt = (value: JsonValue | undefined): Json | null =>
  value === null || value === undefined ? null : objectAt(value, "layout")

/** A draft as the builder API returns it. */
export function parseDraft(value: JsonValue): Draft {
  const draft = objectAt(value, "draft")

  return {
    revision: numberAt(draft.revision, "draft.revision"),
    kind: kindAt(draft.kind),
    spec: objectAt(draft.spec, "draft.spec"),
    layout: layoutAt(draft.layout),
    scenarios: objectsAt(draft.scenarios, "draft.scenarios"),
  }
}

/** A stored graph version as the builder API returns it. */
export function parseVersion(value: JsonValue): Version {
  const stored = objectAt(value, "version")

  return {
    kind: kindAt(stored.kind),
    checksum: textAt(stored.checksum, "version.checksum"),
    spec: objectAt(stored.spec, "version.spec"),
    layout: layoutAt(stored.layout),
    scenarios: objectsAt(stored.scenarios, "version.scenarios"),
  }
}

/** A call to the builder API; the JSON it answers, or an error naming the HTTP status. */
export async function call(
  method: string,
  path: string,
  body?: unknown,
  headers: Record<string, string> = {},
): Promise<JsonValue> {
  const response = await fetch(`${API}${path}`, {
    method,
    headers: { ...WRITE, ...headers },
    body: body === undefined ? undefined : JSON.stringify(body),
  })

  if (!response.ok)
    throw new Error(`${method} ${path}: HTTP ${response.status} ${await response.text()}`)

  return readJsonBody(response)
}

/** A call to the builder API that answers a draft. */
export async function callDraft(
  method: string,
  path: string,
  body?: unknown,
  headers: Record<string, string> = {},
): Promise<Draft> {
  return parseDraft(await call(method, path, body, headers))
}

export async function discard(graphId: string): Promise<void> {
  const response = await fetch(`${API}/drafts/${graphId}`, { method: "DELETE", headers: WRITE })

  if (!response.ok && response.status !== 404)
    throw new Error(`DELETE draft ${graphId}: HTTP ${response.status}`)
}

const versions = new Map<string, Version>()

/** Version 1 of a stored graph (read once per spec run). */
export async function version(graphId: string): Promise<Version> {
  if (!versions.has(graphId))
    versions.set(graphId, parseVersion(await call("GET", `/graphs/${graphId}/versions/1`)))

  return defined(versions.get(graphId), `version ${graphId}`)
}

/** A fresh throwaway draft `id` holding `spec` (its `graph.id` set to `id`). */
export async function seed(
  id: string,
  spec: Json,
  options: { kind?: "ROOT" | "SUBGRAPH"; layout?: Json | null; scenarios?: Json[] } = {},
): Promise<Draft> {
  await discard(id)
  const created = await callDraft("POST", "/drafts", {
    graph_id: id,
    kind: options.kind ?? "ROOT",
    from_version: null,
  })

  return callDraft(
    "PUT",
    `/drafts/${id}`,
    {
      spec: { ...spec, graph: { ...objectAt(spec.graph, "spec.graph"), id } },
      layout: options.layout ?? null,
      scenarios: options.scenarios ?? [],
    },
    { "If-Match": `"${created.revision}"` },
  )
}

/** A throwaway copy of a stored graph's v1 (spec, scenarios, kind). */
export async function seedCopy(
  id: string,
  graphId: string,
  layout: Json | null = null,
): Promise<Draft> {
  const v = await version(graphId)

  return seed(id, v.spec, { kind: v.kind, layout, scenarios: v.scenarios })
}

export const draftOf = (id: string) => callDraft("GET", `/drafts/${id}`)

/** Every draft whose id does not start with `prefix`: revision and content, for "unchanged". */
export async function otherDrafts(prefix: string): Promise<Map<string, string>> {
  const items = objectsAt(objectAt(await call("GET", "/drafts")).items, "drafts")
  const out = new Map<string, string>()

  for (const item of items) {
    const graph_id = textAt(item.graph_id, "graph_id")

    if (graph_id.startsWith(prefix)) continue

    const d = await draftOf(graph_id)

    out.set(
      graph_id,
      JSON.stringify(sortKeys({ r: d.revision, s: d.spec, l: d.layout, c: d.scenarios })),
    )
  }

  return out
}

export function sortKeys(v: unknown): unknown {
  if (Array.isArray(v)) return v.map(sortKeys)

  if (isObject(v))
    return Object.fromEntries(
      Object.keys(v)
        .toSorted()
        .map((k) => [k, sortKeys(v[k])]),
    )

  return v
}
