/**
 * Direct calls to the throwaway backend (E2E_ENGINE_API) for test setup and assertions:
 * start a fresh draft, save it, run a check to the end, read graphs. The UI under test goes
 * through the Vite proxy; these bypass it.
 */
import { type JsonObject, type JsonValue } from "@/shared/lib/json"

import { numberAt, objectAt, objectsAt, readJsonBody, textAt } from "../../unit/support/json"

export const API = `${process.env.E2E_ENGINE_API ?? "http://127.0.0.1:18110"}/v1/builder`
const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }

type Json = JsonObject

async function call(
  method: string,
  path: string,
  body?: unknown,
  headers: Record<string, string> = {},
): Promise<Response> {
  return fetch(`${API}${path}`, {
    method,
    headers: method === "GET" ? headers : { ...WRITE, ...headers },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
}

async function json(response: Response, what: string): Promise<JsonValue> {
  if (!response.ok) throw new Error(`${what}: HTTP ${response.status} ${await response.text()}`)

  return readJsonBody(response)
}

export async function discardDraft(graphId: string): Promise<void> {
  const response = await call("DELETE", `/drafts/${graphId}`)

  if (!response.ok && response.status !== 404)
    throw new Error(`DELETE draft: HTTP ${response.status}`)
}

export interface DraftOut {
  revision: number
  spec: Json
  layout: Json | null
  scenarios: Json[]
}

/** A draft as the builder API returns it. */
export function parseDraftOut(value: JsonValue): DraftOut {
  const draft = objectAt(value, "draft")

  return {
    revision: numberAt(draft.revision, "draft.revision"),
    spec: objectAt(draft.spec, "draft.spec"),
    layout: draft.layout === null || draft.layout === undefined ? null : objectAt(draft.layout),
    scenarios: objectsAt(draft.scenarios, "draft.scenarios"),
  }
}

/**
 * A fresh draft of `graphId` from its first version: the imported content, whatever versions
 * earlier runs of publish.spec published, activated or retired.
 */
export async function freshDraft(graphId: string): Promise<DraftOut> {
  await discardDraft(graphId)
  const graph = (await graphs()).find((g) => g.graph_id === graphId)

  if (!graph) throw new Error(`no graph ${graphId}`)

  const base = Math.min(...graph.versions.map((v) => v.version))

  return parseDraftOut(
    await json(
      await call("POST", "/drafts", { graph_id: graphId, kind: graph.kind, from_version: base }),
      "create draft",
    ),
  )
}

export async function getDraft(graphId: string): Promise<DraftOut> {
  return parseDraftOut(await json(await call("GET", `/drafts/${graphId}`), "get draft"))
}

export async function saveDraft(
  graphId: string,
  draft: DraftOut,
  patch: Partial<DraftOut>,
): Promise<DraftOut> {
  const body = { spec: draft.spec, layout: draft.layout, scenarios: draft.scenarios, ...patch }

  return parseDraftOut(
    await json(
      await call("PUT", `/drafts/${graphId}`, body, { "If-Match": `"${draft.revision}"` }),
      "save draft",
    ),
  )
}

export interface GraphRow {
  graph_id: string
  kind: "ROOT" | "SUBGRAPH"
  active: number | null
  versions: { version: number; status: string }[]
}

function parseGraphRow(value: JsonObject): GraphRow {
  const kind = value.kind
  const active = value.active

  if (kind !== "ROOT" && kind !== "SUBGRAPH")
    throw new TypeError(`not a graph kind: ${JSON.stringify(kind)}`)

  return {
    graph_id: textAt(value.graph_id, "graph_id"),
    kind,
    active: active === null || active === undefined ? null : numberAt(active, "active"),
    versions: objectsAt(value.versions, "versions").map((v) => ({
      version: numberAt(v.version, "version"),
      status: textAt(v.status, "status"),
    })),
  }
}

export async function graphs(): Promise<GraphRow[]> {
  return objectsAt(await json(await call("GET", "/graphs"), "list graphs"), "graphs").map(
    parseGraphRow,
  )
}

/**
 * Discard the drafts of never-published graph ids that a name generated in earlier runs ("E2E
 * copy" makes `e2e_copy`, then `e2e_copy_2`, ...), so a run starts from the plain id.
 */
export async function discardGenerated(base: string): Promise<void> {
  for (const g of await graphs()) {
    const generated = g.graph_id === base || new RegExp(`^${base}_\\d+$`).test(g.graph_id)

    if (generated && g.versions.length === 0) await discardDraft(g.graph_id)
  }
}

/** The graph id of the draft a page shows (`/graphs/<id>/draft…`); ids are generated from names. */
export function draftIdOfUrl(url: string): string {
  const match = /\/graphs\/([^/]+)\/draft/.exec(new URL(url).pathname)

  if (!match?.[1]) throw new Error(`not on a draft page: ${url}`)

  return decodeURIComponent(match[1])
}

/** Request a check of the saved draft and wait until it is terminal. */
export async function checkToEnd(graphId: string): Promise<{ status: string }> {
  const checkId = textAt(
    objectAt(await json(await call("POST", `/drafts/${graphId}/checks`, {}), "request check"))
      .check_id,
    "check_id",
  )

  for (let i = 0; i < 120; i++) {
    const status = textAt(
      objectAt(await json(await call("GET", `/checks/${checkId}`), "get check")).status,
      "status",
    )

    if (["PASSED", "FAILED", "ERROR"].includes(status)) return { status }

    await new Promise((resolve) => setTimeout(resolve, 500))
  }

  throw new Error("check did not finish")
}

/**
 * The scenarios of `draft` with these ids. The throwaway backend runs without GOOGLE_API_KEY,
 * so a scenario that needs a model ends ERROR; see `EMERGENCY_TEST` for one that needs none.
 */
export function scenariosById(draft: DraftOut, ids: string[]): Json[] {
  return draft.scenarios.filter((s) => typeof s.id === "string" && ids.includes(s.id))
}

/**
 * A test of `emergency` that passes without a model: the menu button starts it and a timer
 * drives it. Its contact is a customer the mock systems know.
 */
export const EMERGENCY_TEST: Json = {
  id: "E2",
  title: "No answer about the place never holds up the call",
  fixture: "healthy",
  contact: { channel: "WEB", mobile: "5550100001" },
  script: [
    { user: "menu" },
    { user: { button: "DATA_HALL_EMERGENCY" } },
    { expect: { cursor: "ask_place" } },
    { advance: "2m" },
    { expect: { cursor: "call_person_with_ticket", status: "WAITING_HUMAN" } },
  ],
  assert: { visited: ["ask_place", "no_place", "find_contact", "open_urgent_ticket"] },
}

/** Retire a published version (test cleanup; the UI's own retire is covered by publish.spec). */
export async function retire(graphId: string, version: number): Promise<void> {
  await json(
    await call("POST", `/graphs/${graphId}/versions/${version}/retire`, { confirm: true }),
    "retire",
  )
}
