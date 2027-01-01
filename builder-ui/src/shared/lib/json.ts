/** JSON values as the builder API carries them, and the helpers every converter shares. */
import { childAt, isArray, isObject } from "./guards"

export type JsonValue =
  | string
  | number
  | boolean
  | null
  | JsonValue[]
  | { [key: string]: JsonValue }
export type JsonObject = { [key: string]: JsonValue }

/** `value` if it is a JSON object, else `{}` (missing sections read as empty). */
export function asObject(value: JsonValue | undefined): JsonObject {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? value : {}
}

/** Whether a value is JSON all the way down (text, a number, true/false, null, lists and objects of those). */
export function isJsonValue(value: unknown): value is JsonValue {
  if (value === null) return true

  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean")
    return true

  if (Array.isArray(value)) return value.every(isJsonValue)

  return isObject(value) && Object.values(value).every(isJsonValue)
}

/** JSON text as the value it spells; throws a `SyntaxError` when the text is not JSON. */
export function parseJson(text: string): JsonValue {
  const value: unknown = JSON.parse(text)

  // JSON.parse with no reviver only builds JSON values; the check makes that visible to the types.
  if (!isJsonValue(value)) throw new SyntaxError("JSON.parse gave a value that is not JSON")

  return value
}

/** Key-order-insensitive JSON text (Postgres JSONB does not keep key order). */
export function canonical(value: unknown): string {
  return JSON.stringify(sortKeys(value))
}

function sortKeys(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(sortKeys)

  if (isObject(value)) {
    return Object.fromEntries(
      Object.keys(value)
        .toSorted()
        .map((key) => [key, sortKeys(value[key])]),
    )
  }

  return value
}

interface FirstDifferenceInput {
  a: unknown
  b: unknown
  path?: string
}

/** The first path where `a` and `b` differ (key order ignored), or null when equal. */
export function firstDifference({ a, b, path = "" }: FirstDifferenceInput): string | null {
  if (canonical(a) === canonical(b)) return null

  if (hasChildren(a) && hasChildren(b)) {
    for (const key of new Set([...Object.keys(a), ...Object.keys(b)])) {
      const found = firstDifference({
        a: childAt(a, key),
        b: childAt(b, key),
        path: `${path}.${key}`,
      })

      if (found) return found
    }
  }

  return `${path || "."}: ${JSON.stringify(a)?.slice(0, 120)} != ${JSON.stringify(b)?.slice(0, 120)}`
}

function hasChildren(value: unknown): value is unknown[] | Record<string, unknown> {
  return isArray(value) || isObject(value)
}
