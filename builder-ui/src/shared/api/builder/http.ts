/**
 * The transport under the builder client. Applies the builder API's rules for every call
 * (local_only.py): `X-Builder-Client` on every POST/PUT/DELETE, a JSON body on every
 * POST/PUT (`{}` when the call has nothing to send), `If-Match` when given, and the `ETag` of
 * the answer handed back. Every JSON answer is checked against the shape the call expects before
 * it is typed. It never throws: the result is a value (`ok` or an `ApiError`).
 */
import type { ResponseCheck } from "@/shared/api/wire-schema"

import { ApiError, BAD_RESPONSE, errorFromResponse, networkError } from "./errors"

export const CLIENT_HEADER = "X-Builder-Client"
export const CLIENT_NAME = "builder-ui"
export const DEFAULT_BASE_URL = "/v1/builder"

export type Method = "GET" | "POST" | "PUT" | "DELETE"

/**
 * A call's outcome as a value. `etag` is the answer's `ETag` header; `pathsTruncated` is set only
 * when the answer has an `X-Paths-Truncated` header.
 */
export type ApiResult<T> =
  | { ok: true; data: T; etag: string | null; pathsTruncated?: boolean }
  | { ok: false; error: ApiError }

export interface RequestOptions {
  body?: unknown
  ifMatch?: string
  query?: Record<string, string | number | boolean | null | undefined>
}

/** A JSON call's options: what to send, and the check its answer must pass. */
export interface JsonRequestOptions<T> extends RequestOptions {
  check: ResponseCheck<T>
}

export type FetchLike = (input: string, init: RequestInit) => Promise<Response>

export interface Http {
  readonly baseUrl: string
  /** A JSON call; an answer that fails `options.check` is a `BAD_RESPONSE` error. */
  request<T>(input: RequestInput<T>): Promise<ApiResult<T>>
  /** The same call for a non-JSON answer (YAML export): the body comes back as text. */
  requestText(input: RequestTextInput): Promise<ApiResult<string>>
}

/** An answered call before its body is read as JSON or text. */
type Sent =
  | { ok: true; text: string; etag: string | null; headers: Headers; status: number }
  | { ok: false; error: ApiError }

const BODY_METHODS = new Set<Method>(["POST", "PUT"])

interface SendInput {
  method: Method
  path: string
  options: RequestOptions
}

export interface RequestInput<T> {
  method: Method
  path: string
  options: JsonRequestOptions<T>
}

export interface RequestTextInput {
  method: Method
  path: string
  options?: RequestOptions
}

export function createHttp(baseUrl: string = DEFAULT_BASE_URL, fetchImpl?: FetchLike): Http {
  const base = baseUrl.replace(/\/$/, "")
  const doFetch: FetchLike = fetchImpl ?? ((input, init) => fetch(input, init))

  async function send({ method, path, options }: SendInput): Promise<Sent> {
    const headers: Record<string, string> = { Accept: "application/json, application/problem+json" }

    if (method !== "GET") headers[CLIENT_HEADER] = CLIENT_NAME

    if (options.ifMatch !== undefined) headers["If-Match"] = options.ifMatch

    let body: string | undefined

    if (BODY_METHODS.has(method)) {
      headers["Content-Type"] = "application/json"
      body = JSON.stringify(options.body ?? {})
    }

    let response: Response

    try {
      response = await doFetch(`${base}${path}${queryString(options.query)}`, {
        method,
        headers,
        body,
      })
    } catch (cause) {
      return { ok: false, error: networkError(cause) }
    }

    const text = await response.text()

    if (!response.ok)
      return {
        ok: false,
        error: errorFromResponse({
          status: response.status,
          statusText: response.statusText,
          bodyText: text,
        }),
      }

    return {
      ok: true,
      text,
      etag: response.headers.get("ETag"),
      headers: response.headers,
      status: response.status,
    }
  }

  async function request<T>({ method, path, options }: RequestInput<T>): Promise<ApiResult<T>> {
    const sent = await send({ method, path, options })

    if (!sent.ok) return sent

    const { text, etag, headers, status } = sent
    let data: unknown

    try {
      // An empty body (204) reads as null.
      data = text ? JSON.parse(text) : null
    } catch {
      return {
        ok: false,
        error: new ApiError({
          status,
          code: BAD_RESPONSE,
          detail: `${method} ${path}: the answer is not JSON`,
        }),
      }
    }

    const problems: string[] = []

    if (!options.check(data, problems)) {
      return {
        ok: false,
        error: new ApiError({
          status,
          code: BAD_RESPONSE,
          detail: `${method} ${path}: the answer does not have the expected shape (at ${problems.join(", ") || "$"})`,
        }),
      }
    }

    const result: Extract<ApiResult<T>, { ok: true }> = { ok: true, data, etag }

    if (headers.has("X-Paths-Truncated"))
      result.pathsTruncated = headers.get("X-Paths-Truncated") === "true"

    return result
  }

  async function requestText({
    method,
    path,
    options = {},
  }: RequestTextInput): Promise<ApiResult<string>> {
    const sent = await send({ method, path, options })

    if (!sent.ok) return sent

    return { ok: true, data: sent.text, etag: sent.etag }
  }

  return { baseUrl: base, request, requestText }
}

function queryString(query: RequestOptions["query"]): string {
  if (!query) return ""

  const params = new URLSearchParams()

  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== null) params.set(key, String(value))
  }

  const text = params.toString()

  return text ? `?${text}` : ""
}

/** The data of an ok result, or throw its `ApiError` (for TanStack Query `queryFn`s). */
export async function unwrap<T>(result: Promise<ApiResult<T>>): Promise<T> {
  const settled = await result

  if (!settled.ok) throw settled.error

  return settled.data
}
