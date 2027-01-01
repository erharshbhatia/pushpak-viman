/** Reading what a mock `fetch` was called with. */
import { parseJson, type JsonValue } from "@/shared/lib/json"

import { textAt } from "./json"

/** The request's headers by the names the caller gave them. */
export function headersOf(init: RequestInit | undefined): Record<string, string> {
  const headers = init?.headers

  if (headers === undefined) return {}

  if (headers instanceof Headers) return Object.fromEntries(headers)

  if (Array.isArray(headers)) return Object.fromEntries(headers)

  return { ...headers }
}

/** The request's JSON body; throws when the body is not text. */
export function jsonBodyOf(init: RequestInit | undefined): JsonValue {
  return parseJson(textAt(init?.body, "request body"))
}
