/**
 * Server state through TanStack Query: one key factory, and the shared queries. Later tasks
 * add their own hooks here (versions, usage, checks) using the same keys; the audit trail's
 * hook is `useAuditTrail` in `entities/release/api/publish-queries.ts`.
 */
import { queryOptions, useQueries, useQuery } from "@tanstack/react-query"

import type { BuilderApi } from "@/shared/api/builder/client"
import type {
  DraftPage,
  DraftSummary,
  DraftWithEtag,
  PathsQuery,
  SuggestionStatus,
} from "@/shared/api/builder/dto"
import { unwrap } from "@/shared/api/builder/http"

import { useApi } from "./api-context"

interface ExportedInput {
  graphId: string
  version: number
  file: ExportFile
}

export const queryKeys = {
  coverage: (graphId: string, revision?: number) =>
    revision === undefined
      ? (["coverage", graphId, "draft"] as const)
      : (["coverage", graphId, "draft", revision] as const),
  versionCoverage: (graphId: string, version: number) => ["coverage", graphId, version] as const,
  /** Every paths query of a graph (any settings, any revision). */
  pathsOf: (graphId: string) => ["paths", graphId] as const,
  paths: (graphId: string, settings: PathsQuery) => ["paths", graphId, settings] as const,
  suggestions: (graphId: string) => ["suggestions", graphId] as const,
  fixtures: ["fixtures"] as const,
  fixture: (id: string) => ["fixtures", id] as const,
  latestExplore: (graphId: string) => ["checks", "explore", graphId] as const,
  graphs: ["graphs"] as const,
  /** Every per-version query of a graph (documents, usage, callers, exports). */
  versions: (graphId: string) => ["graphs", graphId, "versions"] as const,
  version: (graphId: string, version: number) => ["graphs", graphId, "versions", version] as const,
  events: (graphId: string) => ["graphs", graphId, "events"] as const,
  /** The audit trail's pages (an infinite query under `events`). */
  eventPages: (graphId: string) => ["graphs", graphId, "events", "pages"] as const,
  usage: (graphId: string, version: number) =>
    ["graphs", graphId, "versions", version, "usage"] as const,
  callers: (graphId: string, version: number) =>
    ["graphs", graphId, "versions", version, "callers"] as const,
  exported: ({ graphId, version, file }: ExportedInput) =>
    ["graphs", graphId, "versions", version, "export", file] as const,
  draft: (graphId: string) => ["drafts", graphId] as const,
  /** The server's validation of a draft at one revision. */
  validation: (graphId: string, revision: number) =>
    ["drafts", graphId, "validation", revision] as const,
  drafts: ["drafts"] as const,
  catalog: ["catalog"] as const,
  /** Installed connectors: deployment config, so it changes only on a restart. */
  connections: ["connections"] as const,
  graphSchema: ["catalog", "graph-schema"] as const,
  filters: ["catalog", "filters"] as const,
  check: (checkId: string) => ["checks", checkId] as const,
  /** The check run the UI last requested or found for a graph's draft. */
  latestCheck: (graphId: string) => ["checks", "latest", graphId] as const,
  /** Catalog parts the node and edge editors read. */
  catalogPart: (
    part:
      | "tools"
      | "types"
      | "eventSources"
      | "teams"
      | "enums"
      | "functions"
      | "subgraphs"
      | "schemas",
  ) => ["catalog", part] as const,
  /** What `/previews/options` says the engine offers (channels, fixtures). */
  previewOptions: ["previews", "options"] as const,
}

interface VersionQueryInput {
  api: BuilderApi
  graphId: string
  version: number
}

/** A published version's document; callers add `staleTime: Infinity` (versions are immutable). */
export function versionQuery({ api, graphId, version }: VersionQueryInput) {
  return queryOptions({
    queryKey: queryKeys.version(graphId, version),
    queryFn: () => unwrap(api.getVersion(graphId, version)),
  })
}

/** A graph's open draft with its etag, or null when the graph has none. */
export function draftQuery(api: BuilderApi, graphId: string) {
  return queryOptions({
    queryKey: queryKeys.draft(graphId),
    queryFn: async (): Promise<DraftWithEtag | null> => {
      const result = await api.getDraft(graphId)

      if (!result.ok && result.error.isNotFound) return null

      return unwrap(Promise.resolve(result))
    },
  })
}

/** The connector tool catalog (`/catalog/tools`), shared by the editors, previews and checks. */
export function toolsQuery(api: BuilderApi) {
  return queryOptions({
    queryKey: queryKeys.catalogPart("tools"),
    queryFn: () => unwrap(api.tools()),
  })
}

/** Named types of the connectors and the engine (`/catalog/types`), fixed per engine release. */
export function typesQuery(api: BuilderApi) {
  return queryOptions({
    queryKey: queryKeys.catalogPart("types"),
    queryFn: () => unwrap(api.types()),
    staleTime: Infinity,
  })
}

/** The published subgraphs (`/catalog/subgraphs`); a publish invalidates `queryKeys.catalog`. */
export function subgraphsQuery(api: BuilderApi) {
  return queryOptions({
    queryKey: queryKeys.catalogPart("subgraphs"),
    queryFn: () => unwrap(api.subgraphs()),
    staleTime: Infinity,
  })
}

/** The systems a graph can hear from (`/catalog/event-sources`), fixed per engine release. */
export function eventSourcesQuery(api: BuilderApi) {
  return queryOptions({
    queryKey: queryKeys.catalogPart("eventSources"),
    queryFn: () => unwrap(api.eventSources()),
    staleTime: Infinity,
  })
}

/** The engine's enums (`/catalog/enums`, graph kinds among them), fixed per engine release. */
export function enumsQuery(api: BuilderApi) {
  return queryOptions({
    queryKey: queryKeys.catalogPart("enums"),
    queryFn: () => unwrap(api.enums()),
    staleTime: Infinity,
  })
}

interface CoverageQueryInput {
  api: BuilderApi
  graphId: string
  revision?: number
}

/** A draft's coverage; `revision` keys it to one saved revision (the server reads the latest). */
export function coverageQuery({ api, graphId, revision }: CoverageQueryInput) {
  return queryOptions({
    queryKey: queryKeys.coverage(graphId, revision),
    queryFn: () => unwrap(api.getDraftCoverage(graphId)),
  })
}

interface VersionCoverageQueryInput {
  api: BuilderApi
  graphId: string
  version: number
}

export function versionCoverageQuery({ api, graphId, version }: VersionCoverageQueryInput) {
  return queryOptions({
    queryKey: queryKeys.versionCoverage(graphId, version),
    queryFn: () => unwrap(api.getVersionCoverage(graphId, version)),
  })
}

interface PathsQueryInput {
  api: BuilderApi
  graphId: string
  settings?: PathsQuery
  revision?: number
}

/** A draft's paths with these settings; `revision` keys them to one saved revision. */
export function pathsQuery({ api, graphId, settings = {}, revision }: PathsQueryInput) {
  return queryOptions({
    queryKey: [...queryKeys.paths(graphId, settings), revision ?? null],
    queryFn: () => unwrap(api.getPaths(graphId, settings)),
  })
}

interface SuggestionsQueryInput {
  api: BuilderApi
  graphId: string
  status?: SuggestionStatus
  revision?: number
}

/** A draft's suggestions, all or of one status; `revision` keys them to one saved revision. */
export function suggestionsQuery({ api, graphId, status, revision }: SuggestionsQueryInput) {
  return queryOptions({
    queryKey: [...queryKeys.suggestions(graphId), status ?? "all", revision ?? null],
    queryFn: () => unwrap(api.listSuggestions(graphId, status)),
  })
}

/** Every stored fixture (test data). */
export function fixturesQuery(api: BuilderApi) {
  return queryOptions({ queryKey: queryKeys.fixtures, queryFn: () => unwrap(api.listFixtures()) })
}

/** One stored fixture with the etag a save sends back. */
export function fixtureQuery(api: BuilderApi, id: string) {
  return queryOptions({
    queryKey: queryKeys.fixture(id),
    queryFn: async () => {
      const result = await api.getFixture(id)

      if (!result.ok) throw result.error

      return { fixture: result.data, etag: result.etag ?? `"${result.data.revision}"` }
    },
  })
}

/** Every graph with its versions and active pointer. */
export function graphsQuery(api: BuilderApi) {
  return queryOptions({ queryKey: queryKeys.graphs, queryFn: () => unwrap(api.listGraphs()) })
}

interface VersionUsageQueryInput {
  api: BuilderApi
  graphId: string
  version: number
}

/** Whether a version is active and how many open traversals pin it; always read again. */
export function versionUsageQuery({ api, graphId, version }: VersionUsageQueryInput) {
  return queryOptions({
    queryKey: queryKeys.usage(graphId, version),
    queryFn: () => unwrap(api.versionUsage(graphId, version)),
    staleTime: 0,
  })
}

interface VersionCallersQueryInput {
  api: BuilderApi
  graphId: string
  version: number
}

/** The stored versions and drafts that pin a subgraph version. */
export function versionCallersQuery({ api, graphId, version }: VersionCallersQueryInput) {
  return queryOptions({
    queryKey: queryKeys.callers(graphId, version),
    queryFn: () => unwrap(api.versionCallers(graphId, version)),
  })
}

/** Every draft, read page by page into one list. */
export function draftListQuery(api: BuilderApi) {
  return queryOptions({
    queryKey: queryKeys.drafts,
    queryFn: async (): Promise<DraftSummary[]> => {
      const all: DraftSummary[] = []
      let cursor: string | null = null

      do {
        const page: DraftPage = await unwrap(api.listDrafts({ limit: 100, cursor }))

        all.push(...page.items)
        cursor = page.next_cursor
      } while (cursor)

      return all
    },
  })
}

/** A draft's coverage as a query. */
export function useCoverage(graphId: string, revision?: number) {
  const api = useApi()

  return useQuery(coverageQuery({ api, graphId, revision }))
}

export function useVersionCoverage(graphId: string, version: number) {
  const api = useApi()

  return useQuery(versionCoverageQuery({ api, graphId, version }))
}

interface UsePathsInput {
  graphId: string
  settings?: PathsQuery
  revision?: number
}

export function usePaths({ graphId, settings = {}, revision }: UsePathsInput) {
  const api = useApi()

  return useQuery(pathsQuery({ api, graphId, settings, revision }))
}

interface UseSuggestionsInput {
  graphId: string
  status?: SuggestionStatus
  revision?: number
}

export function useSuggestions({ graphId, status, revision }: UseSuggestionsInput) {
  const api = useApi()

  return useQuery(suggestionsQuery({ api, graphId, status, revision }))
}

export function useFixtures() {
  const api = useApi()

  return useQuery(fixturesQuery(api))
}

/** One stored fixture as a query; idle while `id` is empty. */
export function useFixture(id: string) {
  const api = useApi()

  return useQuery({ ...fixtureQuery(api, id), enabled: !!id })
}

export function useGraphs() {
  const api = useApi()

  return useQuery(graphsQuery(api))
}

export function useVersion(graphId: string, version: number) {
  const api = useApi()

  return useQuery({
    ...versionQuery({ api, graphId, version }),
    staleTime: Infinity, // published versions are immutable
  })
}

/** Several versions of one graph at once (the detail page's checksums). */
export function useVersions(graphId: string, versions: readonly number[]) {
  const api = useApi()

  return useQueries({
    queries: versions.map((version) => {
      const { queryKey, queryFn } = versionQuery({ api, graphId, version })

      return { queryKey, queryFn, staleTime: Infinity }
    }),
  })
}

/**
 * Whether a version is active and how many open traversals pin it (changes as traversals run);
 * idle while `version` is null.
 */
export function useVersionUsage(graphId: string, version: number | null) {
  const api = useApi()

  return useQuery({
    ...versionUsageQuery({ api, graphId, version: version ?? 0 }),
    enabled: version !== null,
  })
}

interface UseVersionCallersInput {
  graphId: string
  version: number
  enabled?: boolean
}

/** The stored versions and drafts that pin a subgraph version, with the nodes that do. */
export function useVersionCallers({ graphId, version, enabled = true }: UseVersionCallersInput) {
  const api = useApi()

  return useQuery({ ...versionCallersQuery({ api, graphId, version }), enabled })
}

/** Every draft (all pages; there is at most one per graph id). */
export function useDraftList() {
  const api = useApi()

  return useQuery(draftListQuery(api))
}

export type ExportFile = "graph" | "tests"

interface ExportQueryInput {
  api: BuilderApi
  graphId: string
  version: number
  file: ExportFile
}

/** The query for a version's `graph.yaml` or `tests.yaml` text (also for `fetchQuery`). */
export function exportQuery({ api, graphId, version, file }: ExportQueryInput) {
  return queryOptions({
    queryKey: queryKeys.exported({ graphId, version, file }),
    queryFn: () => unwrap(api.exportVersion({ graphId, version, file })),
    staleTime: Infinity, // the export of an immutable version never changes
  })
}

interface UseExportInput {
  graphId: string
  version: number
  file: ExportFile
  enabled: boolean
}

/** A version's export text, fetched when `enabled`. */
export function useExport({ graphId, version, file, enabled }: UseExportInput) {
  const api = useApi()

  return useQuery({ ...exportQuery({ api, graphId, version, file }), enabled })
}
