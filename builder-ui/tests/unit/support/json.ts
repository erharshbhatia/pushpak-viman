/**
 * Checked readers for JSON that tests read from documents, responses and fixture files. Each
 * reader checks the value at runtime and throws naming what it expected, so a test that walks
 * into a document fails at the step that is wrong instead of reading a missing field.
 * The unit tests and the e2e specs both use these.
 */
import { readFileSync } from "node:fs"

import { isJsonValue, parseJson, type JsonObject, type JsonValue } from "@/shared/lib/json"

/** The JSON object `value` is; throws when it is anything else (missing included). */
export function objectAt(value: unknown, what = "value"): JsonObject {
  if (!isJsonValue(value) || value === null || typeof value !== "object" || Array.isArray(value))
    throw new TypeError(`${what} is not a JSON object: ${JSON.stringify(value)?.slice(0, 120)}`)

  return value
}

/** The JSON list `value` is; throws when it is anything else. */
export function listAt(value: unknown, what = "value"): JsonValue[] {
  if (!isJsonValue(value) || !Array.isArray(value))
    throw new TypeError(`${what} is not a JSON list: ${JSON.stringify(value)?.slice(0, 120)}`)

  return value
}

/** The JSON objects the list `value` holds; throws when it is not a list of objects. */
export function objectsAt(value: unknown, what = "value"): JsonObject[] {
  return listAt(value, what).map((item, i) => objectAt(item, `${what}[${i}]`))
}

/**
 * The JSON object `value` is, keyed by its keys, each entry checked to be a JSON object (a spec's
 * `nodes`, a node's `calls`); throws naming the entry that is not. The entries are the document's
 * own objects, so a test may edit them in place.
 */
export function objectMapAt(value: unknown, what = "value"): Record<string, JsonObject> {
  return Object.fromEntries(
    Object.entries(objectAt(value, what)).map(([key, entry]) => [
      key,
      objectAt(entry, `${what}.${key}`),
    ]),
  )
}

/** The text `value` is; throws when it is anything else. */
export function textAt(value: unknown, what = "value"): string {
  if (typeof value !== "string")
    throw new TypeError(`${what} is not text: ${JSON.stringify(value)?.slice(0, 120)}`)

  return value
}

/** The number `value` is; throws when it is anything else. */
export function numberAt(value: unknown, what = "value"): number {
  if (typeof value !== "number")
    throw new TypeError(`${what} is not a number: ${JSON.stringify(value)?.slice(0, 120)}`)

  return value
}

/** Any value as JSON; throws when it holds something JSON can't (a function, undefined, ...). */
export function jsonAt(value: unknown, what = "value"): JsonValue {
  if (!isJsonValue(value)) throw new TypeError(`${what} is not JSON`)

  return value
}

/** A deep copy of a JSON value, at the same type. */
export function cloneJson<T extends JsonValue>(value: T): T {
  return structuredClone(value)
}

/** The JSON a fixture file holds. */
export function readJsonFile(path: string): JsonValue {
  return parseJson(readFileSync(path, "utf8"))
}

/** The JSON body of a response (fetch's `Response` or Playwright's `APIResponse`). */
export async function readJsonBody(response: { json(): Promise<unknown> }): Promise<JsonValue> {
  return jsonAt(await response.json(), "response body")
}
