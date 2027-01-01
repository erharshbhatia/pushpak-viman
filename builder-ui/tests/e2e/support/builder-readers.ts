/**
 * Checked readers for the e2e specs that walk into a draft's document (a spec's `nodes`, a
 * node's `edges`) and read the builder API's small answers (preview lists, validation results).
 */
import { type JsonObject, type JsonValue } from "@/shared/lib/json"

import { objectAt, objectsAt, readJsonBody, textAt } from "../../unit/support/json"
import { API } from "./backend"

/**
 * The object at `keys` under `value` (`objectIn(spec, "nodes", "check")` is `spec.nodes.check`),
 * each step checked to be a JSON object; throws naming the first step that is not. The result is
 * the document's own object, so writing to it edits the document.
 */
export function objectIn(value: unknown, ...keys: string[]): JsonObject {
  let at = objectAt(value)
  let path = "value"

  for (const key of keys) {
    path = `${path}.${key}`
    at = objectAt(at[key], path)
  }

  return at
}

/** The ids of the previews a `GET /previews` answer lists. */
export function previewIdsAt(value: JsonValue): string[] {
  return objectsAt(objectAt(value, "previews").items, "previews.items").map((item, i) =>
    textAt(item.preview_id, `previews.items[${i}].preview_id`),
  )
}

/**
 * The title of graph `graphId` as `GET /graphs` lists it (the parsed `GraphRow` leaves titles
 * out); throws when the graph is not listed or has no title.
 */
export async function graphTitle(graphId: string): Promise<string> {
  const response = await fetch(`${API}/graphs`)

  if (!response.ok) throw new Error(`list graphs: HTTP ${response.status}`)

  const row = objectsAt(await readJsonBody(response), "graphs").find((g) => g.graph_id === graphId)

  if (!row) throw new Error(`no graph ${graphId}`)

  return textAt(row.title, `${graphId}.title`)
}

/**
 * The test chat's label for the customer of fixture `fixtureId`, from a `GET /previews/options`
 * answer: the customer's label and the fixture's summary (its title when it has none). Throws
 * when the answer lists no such fixture or customer.
 */
export function customerOptionLabel(options: JsonValue, fixtureId: string): string {
  const answer = objectAt(options, "preview options")
  const fixture = objectsAt(answer.fixtures, "fixtures").find((f) => f.id === fixtureId)
  const customer = objectsAt(answer.customers, "customers").find((c) => c.fixture === fixtureId)

  if (!fixture || !customer) throw new Error(`no fixture and customer ${fixtureId}`)

  const summary = typeof fixture.summary === "string" ? fixture.summary.trim() : ""

  return `${textAt(customer.label, "customer.label")} — ${summary || textAt(fixture.title, "fixture.title")}`
}
