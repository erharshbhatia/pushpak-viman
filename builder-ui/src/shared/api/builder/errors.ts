/**
 * Every failed `/v1/builder` call becomes one `ApiError`: the problem+json body's `status`,
 * `code` (`NOT_FOUND`, `CONFLICT`, `PRECONDITION_REQUIRED`, `NOT_LOCAL`, a refusal code such as
 * `INVALID`, ...), `detail` and `diagnostics`. A body that is not a problem, or no response at
 * all, still maps to an `ApiError` (code `HTTP_ERROR` / `NETWORK`), so callers branch on one type.
 */
import { isObject } from "@/shared/lib/guards"

import type { Diagnostic } from "./dto"

export const NETWORK = "NETWORK"
export const HTTP_ERROR = "HTTP_ERROR"
/** The code of an answer that is not JSON or not the shape the call expects. */
export const BAD_RESPONSE = "BAD_RESPONSE"

export class ApiError extends Error {
  override readonly name = "ApiError"
  readonly status: number
  readonly code: string
  readonly detail: string
  readonly diagnostics: readonly Diagnostic[]

  constructor({
    status,
    code,
    detail,
    diagnostics = [],
  }: {
    status: number
    code: string
    detail: string
    diagnostics?: readonly Diagnostic[]
  }) {
    super(`${status ? `${status} ` : ""}${code}: ${detail}`)
    this.status = status
    this.code = code
    this.detail = detail
    this.diagnostics = diagnostics
  }

  /** A stale `If-Match`: someone else saved the draft; reload it. */
  get isConflict(): boolean {
    return this.status === 409
  }

  get isNotFound(): boolean {
    return this.status === 404
  }
}

export function isApiError(value: unknown): value is ApiError {
  return value instanceof ApiError
}

function isDiagnostic(value: unknown): value is Diagnostic {
  return (
    isObject(value) &&
    typeof value.code === "string" &&
    (value.severity === "error" || value.severity === "warning") &&
    typeof value.message === "string" &&
    typeof value.yaml_path === "string"
  )
}

interface ErrorFromResponseInput {
  status: number
  statusText: string
  bodyText: string
}

/** The `ApiError` for a non-2xx response with its (already read) body text. */
export function errorFromResponse({
  status,
  statusText,
  bodyText,
}: ErrorFromResponseInput): ApiError {
  const body = parseJson(bodyText)

  if (isObject(body) && typeof body.status === "number" && typeof body.title === "string") {
    const code = typeof body.code === "string" ? body.code : HTTP_ERROR
    const detail = typeof body.detail === "string" ? body.detail : body.title
    const diagnostics = Array.isArray(body.diagnostics) ? body.diagnostics.filter(isDiagnostic) : []

    return new ApiError({ status, code, detail, diagnostics })
  }

  const text = bodyText.trim().slice(0, 300)

  return new ApiError({ status, code: HTTP_ERROR, detail: text || statusText || `HTTP ${status}` })
}

function parseJson(text: string): unknown {
  if (!text) return null

  try {
    const value: unknown = JSON.parse(text)

    return value
  } catch {
    return null
  }
}

/** The `ApiError` (status 0, code `NETWORK`) of a call that got no response. */
export function networkError(cause: unknown): ApiError {
  const message = cause instanceof Error ? cause.message : String(cause)

  return new ApiError({
    status: 0,
    code: NETWORK,
    detail: `the builder API could not be reached (${message})`,
  })
}
