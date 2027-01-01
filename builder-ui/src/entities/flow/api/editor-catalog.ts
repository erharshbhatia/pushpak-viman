/**
 * The catalog the editors pick from: node types and their raw schemas (field
 * metadata), tools, named types, published subgraphs, event sources, enums, and CEL functions.
 * One query per part, cached for the session (the engine release fixes them; subgraphs change
 * on publish, which invalidates `queryKeys.catalog` and so every part).
 */
import { queryOptions, useQueries } from "@tanstack/react-query"
import { useMemo } from "react"

import { useApi } from "@/shared/api/builder/api-context"
import type { BuilderApi } from "@/shared/api/builder/client"
import type {
  EnumsOut,
  EventSourceOut,
  FunctionOut,
  NamedTypeOut,
  NodeTypeOut,
  SubgraphOut,
  TeamOut,
  ToolOut,
} from "@/shared/api/builder/dto"
import { unwrap } from "@/shared/api/builder/http"
import type { PydanticSchema } from "@/shared/api/builder/json-schema"
import {
  enumsQuery,
  eventSourcesQuery,
  queryKeys,
  subgraphsQuery,
  toolsQuery,
  typesQuery,
} from "@/shared/api/builder/queries"

/** What the editors know about the engine and the graph (the catalog part of `EditorEnv`). */
export interface EditorCatalog {
  nodeTypes: readonly NodeTypeOut[]
  /** Raw JSON Schema per node type (field metadata, defaults, enums). */
  schemas: Readonly<Record<string, PydanticSchema>>
  tools: readonly ToolOut[]
  types: readonly NamedTypeOut[]
  subgraphs: readonly SubgraphOut[]
  eventSources: readonly EventSourceOut[]
  /** Hand-off teams the engine lists (empty: authors name a team by hand). */
  teams: readonly TeamOut[]
  enums: EnumsOut
  functions: readonly FunctionOut[]
}

export type EditorCatalogState =
  | { status: "pending" }
  | { status: "error"; error: unknown }
  | { status: "ready"; catalog: EditorCatalog }

/** The node types with the raw JSON Schema of each, fixed per engine release. */
function schemasQuery(api: BuilderApi) {
  return queryOptions({
    queryKey: queryKeys.catalogPart("schemas"),
    queryFn: async () => {
      const nodeTypes = await unwrap(api.nodeTypes())
      const schemas: Record<string, PydanticSchema> = {}

      await Promise.all(
        nodeTypes.map(async (info) => {
          schemas[info.type] = await unwrap(api.nodeTypeSchema(info.type))
        }),
      )

      return { nodeTypes, schemas }
    },
    staleTime: Infinity,
  })
}

/** The hand-off teams the engine lists, fixed per engine release. */
function teamsQuery(api: BuilderApi) {
  return queryOptions({
    queryKey: queryKeys.catalogPart("teams"),
    queryFn: () => unwrap(api.teams()),
    staleTime: Infinity,
  })
}

/** The CEL functions the engine offers, fixed per engine release. */
function functionsQuery(api: BuilderApi) {
  return queryOptions({
    queryKey: queryKeys.catalogPart("functions"),
    queryFn: () => unwrap(api.functions()),
    staleTime: Infinity,
  })
}

/** Loads every catalog part once per session and joins them into one stable object. */
export function useEditorCatalog(): EditorCatalogState {
  const api = useApi()
  const results = useQueries({
    queries: [
      schemasQuery(api),
      { ...toolsQuery(api), staleTime: Infinity },
      typesQuery(api),
      subgraphsQuery(api),
      eventSourcesQuery(api),
      teamsQuery(api),
      enumsQuery(api),
      functionsQuery(api),
    ],
  })
  // `results` is a tuple typed per query, so each part keeps its own data type.
  const [
    schemasResult,
    toolsResult,
    typesResult,
    subgraphsResult,
    sourcesResult,
    teamsResult,
    enumsResult,
    functionsResult,
  ] = results
  const schemas = schemasResult.data
  const tools = toolsResult.data
  const types = typesResult.data
  const subgraphs = subgraphsResult.data
  const eventSources = sourcesResult.data
  const teams = teamsResult.data
  const enums = enumsResult.data
  const functions = functionsResult.data
  // One catalog object while its parts are unchanged: the canvas's card words are memoised on
  // it, and a new object on every render re-ran their effects in a loop.
  const catalog = useMemo<EditorCatalog | null>(
    () =>
      schemas && tools && types && subgraphs && eventSources && teams && enums && functions
        ? {
            nodeTypes: schemas.nodeTypes,
            schemas: schemas.schemas,
            tools,
            types,
            subgraphs,
            eventSources,
            teams,
            enums,
            functions,
          }
        : null,
    [schemas, tools, types, subgraphs, eventSources, teams, enums, functions],
  )
  const failed = results.find((r) => r.isError)

  if (failed) return { status: "error", error: failed.error }

  return catalog ? { status: "ready", catalog } : { status: "pending" }
}
