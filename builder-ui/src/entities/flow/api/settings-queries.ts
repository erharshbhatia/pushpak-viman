/**
 * Server state the settings panels read: the graph document schema (help and enum options),
 * the template filters, and as-you-type checks of one template or expression
 * (`/validate/template`, `/validate/expression`), judged in the scope of the unsaved document.
 */
import { queryOptions, useQuery } from "@tanstack/react-query"
import { useEffect, useState } from "react"

import { useApi } from "@/shared/api/builder/api-context"
import type { BuilderApi } from "@/shared/api/builder/client"
import type { FieldCheck } from "@/shared/api/builder/dto"
import { unwrap } from "@/shared/api/builder/http"
import { previewOptionsQuery } from "@/shared/api/builder/preview-queries"
import { queryKeys, typesQuery } from "@/shared/api/builder/queries"
import type { JsonObject } from "@/shared/lib/json"

import { tenantChannels } from "../model/channels"

/** The graph document schema, static per engine process. */
function graphSchemaQuery(api: BuilderApi) {
  return queryOptions({
    queryKey: queryKeys.graphSchema,
    queryFn: () => unwrap(api.graphSchema()),
    staleTime: Infinity, // static per engine process
  })
}

/** The template filters the engine offers, static per engine process. */
function filtersQuery(api: BuilderApi) {
  return queryOptions({
    queryKey: queryKeys.filters,
    queryFn: () => unwrap(api.filters()),
    staleTime: Infinity,
  })
}

/** The graph document schema as a query (help text and enum options for the settings panels). */
export function useGraphSchema() {
  const api = useApi()

  return useQuery(graphSchemaQuery(api))
}

/** The template filters the engine offers, as a query. */
export function useFilters() {
  const api = useApi()

  return useQuery(filtersQuery(api))
}

const CHECK_DELAY_MS = 400

/** `value` once it has stopped changing for `delay` ms. */
function useDebounced<T>(value: T, delay = CHECK_DELAY_MS): T {
  const [settled, setSettled] = useState(value)

  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), delay)

    return () => clearTimeout(timer)
  }, [value, delay])

  return settled
}

/** Named types of the connectors and the engine (`GET /catalog/types`), for type suggestions. */
export function useNamedTypes() {
  const api = useApi()

  return useQuery(typesQuery(api))
}

/**
 * The tenant's channels: what `/previews/options` says the engine has, upper case and
 * without the internal `CLI`; Website chat and WhatsApp while it loads or is not configured.
 */
export function useTenantChannels(): string[] {
  const api = useApi()
  const options = useQuery({ ...previewOptionsQuery(api), staleTime: 5 * 60_000, retry: false })

  return tenantChannels(options.data?.configured ? options.data.channels : undefined)
}

/** What a live field check judges: a message template or a CEL expression. */
type FieldCheckKind = "template" | "expression"

interface FieldCheckQueryInput {
  api: BuilderApi
  kind: FieldCheckKind
  text: string
  document: JsonObject
  yamlPath: string
}

/** One check of a template or expression `text` in the scope of `document`, kept for 30 s. */
function fieldCheckQuery({ api, kind, text, document, yamlPath }: FieldCheckQueryInput) {
  return queryOptions({
    queryKey: ["field-check", kind, yamlPath, text],
    queryFn: (): Promise<FieldCheck> =>
      unwrap(
        kind === "template"
          ? api.validateTemplate({ text, document, yaml_path: yamlPath })
          : api.validateExpression({ source: text, document, yaml_path: yamlPath }),
      ),
    staleTime: 30_000,
  })
}

interface UseFieldCheckInput {
  kind: FieldCheckKind
  source: string
  document: JsonObject
  yamlPath: string
}

/**
 * A live check of `source` (debounced). The document is sent as the scope so names declared
 * but not yet saved count. Keyed by the text only: re-checking on every unrelated document
 * edit would flood the API; the scope is read when the text changes.
 */
export function useFieldCheck({ kind, source, document, yamlPath }: UseFieldCheckInput) {
  const api = useApi()
  const text = useDebounced(source)

  return useQuery({
    ...fieldCheckQuery({ api, kind, text, document, yamlPath }),
    enabled: text.trim() !== "",
  })
}
