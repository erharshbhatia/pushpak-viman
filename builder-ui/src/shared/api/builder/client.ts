/**
 * The typed builder client: one function per `/v1/builder` operation. Each returns an
 * `ApiResult` (errors are values); wrap a call in `unwrap()` where a thrown `ApiError` is wanted
 * (TanStack Query). Drafts come back with their `ETag`, which `saveDraft`/`deleteDraft` send as
 * `If-Match`.
 */
import type { ResponseCheck } from "@/shared/api/wire-schema"
import type { JsonObject, JsonValue } from "@/shared/lib/json"

import {
  isBuilderList,
  isDraft,
  isGraphVersion,
  isNoContent,
  isPreviewList,
  isPreviewOptions,
  isPreviewSession,
  isPreviewStarted,
  isPreviewTurn,
  isPydanticSchema,
  isStringList,
  isSuggestion,
  isSuggestionList,
} from "./checks"
import type {
  PathsQuery,
  PathsOut,
  GenerateRequest,
  SuggestionStatus,
  Fixture,
  FixtureCreate,
  FixtureUpdate,
  FixtureDescribe,
  CheckRequest,
  Draft,
  DraftSave,
  DraftWithEtag,
  ExpressionCheck,
  GraphKind,
  PreviewCreate,
  PreviewEvent,
  PreviewTurnSend,
  TargetEnvironment,
  TemplateCheck,
  TranslateRequest,
} from "./dto"
import { ApiError, BAD_RESPONSE } from "./errors"
import { createHttp, type ApiResult, type FetchLike, type Http } from "./http"
import { isBuilderSchema } from "./schema-wire"

const seg = encodeURIComponent

type Query = Record<string, string | number | null | undefined>

export interface PageQuery {
  limit?: number
  cursor?: string | null
}

export interface PublishOptions {
  revision: number
  activate: boolean
  env?: TargetEnvironment | null
  /** What changed (1–500 characters), stored with the version and its PUBLISHED event. */
  note?: string | null
}

/** A draft read or write with its etag: the server's header, else the quoted revision. */
async function withEtag(result: Promise<ApiResult<Draft>>): Promise<ApiResult<DraftWithEtag>> {
  const settled = await result

  if (!settled.ok) return settled

  const etag = settled.etag ?? `"${settled.data.revision}"`

  return { ok: true, data: { draft: settled.data, etag }, etag }
}

export type BuilderApi = ReturnType<typeof createBuilderApi>

interface UpdateFixtureInput {
  fixtureId: string
  etag: string
  body: FixtureUpdate
}

interface ExportVersionInput {
  graphId: string
  version: number
  file?: "graph" | "tests"
}

interface CreateDraftInput {
  graphId: string
  kind: GraphKind
  fromVersion: number | null
}

interface SaveDraftInput {
  graphId: string
  etag: string
  body: DraftSave
}

interface RunVersionTestsInput {
  graphId: string
  version: number
  body?: Partial<CheckRequest>
}

interface AdvancePreviewClockInput {
  previewId: string
  advance: string
  after?: string | null
}

interface AcceptSuggestionInput {
  suggestionId: string
  draftEtag: string
}

interface DeleteFixtureInput {
  fixtureId: string
  etag: string
}

interface DeleteDraftInput {
  graphId: string
  etag?: string
}

interface PreviewMessagesInput {
  previewId: string
  after?: string | null
}

interface PreviewTraversalInput {
  previewId: string
  traversalId: string
}

export function createBuilderApi(http: Http = createHttp()) {
  const get = <T>(path: string, options: { check: ResponseCheck<T>; query?: Query }) =>
    http.request({ method: "GET", path, options })

  return {
    baseUrl: http.baseUrl,
    getPaths: async (graphId: string, query: PathsQuery = {}): Promise<ApiResult<PathsOut>> => {
      const { criterion, k, max_paths } = query
      const result = await get(`/drafts/${seg(graphId)}/paths`, {
        check: isBuilderList("PathOut"),
        query: { criterion, k, max_paths },
      })

      return result.ok
        ? { ...result, data: { paths: result.data, truncated: result.pathsTruncated ?? false } }
        : result
    },
    getDraftCoverage: (graphId: string) =>
      get(`/drafts/${seg(graphId)}/coverage`, { check: isBuilderSchema("CoverageOut") }),
    getVersionCoverage: (graphId: string, version: number) =>
      get(`/graphs/${seg(graphId)}/versions/${version}/coverage`, {
        check: isBuilderSchema("CoverageOut"),
      }),
    generateSuggestions: (graphId: string, body: Partial<GenerateRequest> = {}) =>
      http.request({
        method: "POST",
        path: `/drafts/${seg(graphId)}/suggestions:generate`,
        options: {
          check: isSuggestionList,
          body,
        },
      }),
    listSuggestions: async (graphId: string, status?: SuggestionStatus) => {
      const result = await get(`/drafts/${seg(graphId)}/suggestions`, { check: isSuggestionList })

      return result.ok && status
        ? { ...result, data: result.data.filter((s) => s.status === status) }
        : result
    },
    acceptSuggestion: ({ suggestionId, draftEtag }: AcceptSuggestionInput) =>
      withEtag(
        http.request({
          method: "POST",
          path: `/suggestions/${seg(suggestionId)}:accept`,
          options: {
            check: isDraft,
            ifMatch: draftEtag,
          },
        }),
      ),
    dismissSuggestion: (suggestionId: string) =>
      http.request({
        method: "POST",
        path: `/suggestions/${seg(suggestionId)}:dismiss`,
        options: { check: isSuggestion },
      }),
    listFixtures: async (): Promise<ApiResult<Fixture[]>> => {
      const items: Fixture[] = []
      const cursors = new Set<string>()
      let cursor: string | undefined

      for (;;) {
        const page = await get("/fixtures", {
          check: isBuilderSchema("FixturePage"),
          query: { limit: 100, cursor },
        })

        if (!page.ok) return page

        if (!Array.isArray(page.data?.items))
          return {
            ok: false,
            error: new ApiError({
              status: 200,
              code: BAD_RESPONSE,
              detail: "The test customer list is not a page.",
            }),
          }

        items.push(...page.data.items)
        const next = page.data.next_cursor

        if (next == null) return { ...page, data: items }

        if (!next || cursors.has(next))
          return {
            ok: false,
            error: new ApiError({
              status: 200,
              code: BAD_RESPONSE,
              detail: "The test customer list repeated a page cursor.",
            }),
          }

        cursors.add(next)
        cursor = next
      }
    },
    createFixture: (body: FixtureCreate) =>
      http.request({
        method: "POST",
        path: "/fixtures",
        options: {
          check: isBuilderSchema("engine__entrypoints__api__builder__models__FixtureOut"),
          body,
        },
      }),
    getFixture: (fixtureId: string) =>
      get(`/fixtures/${seg(fixtureId)}`, {
        check: isBuilderSchema("engine__entrypoints__api__builder__models__FixtureOut"),
      }),
    updateFixture: ({ fixtureId, etag, body }: UpdateFixtureInput) =>
      http.request({
        method: "PUT",
        path: `/fixtures/${seg(fixtureId)}`,
        options: {
          check: isBuilderSchema("engine__entrypoints__api__builder__models__FixtureOut"),
          body,
          ifMatch: etag,
        },
      }),
    deleteFixture: ({ fixtureId, etag }: DeleteFixtureInput) =>
      http.request({
        method: "DELETE",
        path: `/fixtures/${seg(fixtureId)}`,
        options: { check: isNoContent, ifMatch: etag },
      }),
    describeFixture: (body: FixtureDescribe) =>
      http.request({
        method: "POST",
        path: "/fixtures:describe",
        options: {
          check: isBuilderSchema("engine__entrypoints__api__builder__models__FixtureOut"),
          body,
        },
      }),

    // Catalog: what a graph may use.
    nodeTypes: () => get("/catalog/node-types", { check: isBuilderList("NodeTypeOut") }),
    nodeTypeSchema: (type: string) =>
      get(`/catalog/node-types/${seg(type)}/schema`, { check: isPydanticSchema }),
    graphSchema: () => get("/catalog/graph-schema", { check: isPydanticSchema }),
    tools: () => get("/catalog/tools", { check: isBuilderList("ToolOut") }),
    types: () => get("/catalog/types", { check: isBuilderList("NamedTypeOut") }),
    functions: () => get("/catalog/functions", { check: isBuilderList("FunctionOut") }),
    filters: () => get("/catalog/filters", { check: isStringList }),
    subgraphs: () => get("/catalog/subgraphs", { check: isBuilderList("SubgraphOut") }),
    eventSources: () => get("/catalog/event-sources", { check: isBuilderList("EventSourceOut") }),
    teams: () => get("/catalog/teams", { check: isBuilderList("TeamOut") }),
    enums: () => get("/catalog/enums", { check: isBuilderSchema("EnumsOut") }),

    // Graphs: stored versions, usage, lifecycle, audit, export.
    listGraphs: () => get("/graphs", { check: isBuilderList("GraphOverviewOut") }),
    getVersion: (graphId: string, version: number) =>
      get(`/graphs/${seg(graphId)}/versions/${version}`, { check: isGraphVersion }),
    versionUsage: (graphId: string, version: number) =>
      get(`/graphs/${seg(graphId)}/versions/${version}/usage`, {
        check: isBuilderSchema("UsageOut"),
      }),
    // The stored versions and drafts that pin a subgraph version.
    versionCallers: (graphId: string, version: number) =>
      get(`/graphs/${seg(graphId)}/versions/${version}/callers`, {
        check: isBuilderSchema("CallersOut"),
      }),
    activate: (graphId: string, version: number) =>
      http.request({
        method: "PUT",
        path: `/graphs/${seg(graphId)}/active`,
        options: {
          check: isBuilderSchema("ActivatedOut"),
          body: { version },
        },
      }),
    // Take a root graph offline (no active version; routing stops offering it).
    deactivate: (graphId: string) =>
      http.request({
        method: "DELETE",
        path: `/graphs/${seg(graphId)}/active`,
        options: {
          check: isBuilderSchema("DeactivatedOut"),
        },
      }),
    retire: (graphId: string, version: number) =>
      http.request({
        method: "POST",
        path: `/graphs/${seg(graphId)}/versions/${version}/retire`,
        options: {
          check: isBuilderSchema("RetiredOut"),
          body: { confirm: true },
        },
      }),
    events: (graphId: string, page: PageQuery = {}) =>
      get(`/graphs/${seg(graphId)}/events`, {
        check: isBuilderSchema("EventPage"),
        query: { limit: page.limit, cursor: page.cursor },
      }),
    exportVersion: ({ graphId, version, file = "graph" }: ExportVersionInput) =>
      http.requestText({
        method: "GET",
        path: `/graphs/${seg(graphId)}/versions/${version}/export`,
        options: {
          query: { file },
        },
      }),

    // Drafts: one working copy per graph id, guarded by its revision.
    listDrafts: (page: PageQuery = {}) =>
      get("/drafts", {
        check: isBuilderSchema("DraftPage"),
        query: { limit: page.limit, cursor: page.cursor },
      }),
    getDraft: (graphId: string) => withEtag(get(`/drafts/${seg(graphId)}`, { check: isDraft })),
    createDraft: ({ graphId, kind, fromVersion }: CreateDraftInput) =>
      withEtag(
        http.request({
          method: "POST",
          path: "/drafts",
          options: {
            check: isDraft,
            body: { graph_id: graphId, kind, from_version: fromVersion },
          },
        }),
      ),
    saveDraft: ({ graphId, etag, body }: SaveDraftInput) =>
      withEtag(
        http.request({
          method: "PUT",
          path: `/drafts/${seg(graphId)}`,
          options: { check: isDraft, body, ifMatch: etag },
        }),
      ),
    deleteDraft: ({ graphId, etag }: DeleteDraftInput) =>
      http.request({
        method: "DELETE",
        path: `/drafts/${seg(graphId)}`,
        options: {
          check: isBuilderSchema("DraftDeletedOut"),
          ifMatch: etag,
        },
      }),

    // Validation and as-you-type checks.
    validateDraft: (graphId: string, env?: TargetEnvironment) =>
      http.request({
        method: "POST",
        path: `/drafts/${seg(graphId)}/validate`,
        options: {
          check: isBuilderSchema("ValidationOut"),
          body: {},
          query: { env },
        },
      }),
    validateDocument: (document: JsonObject, env?: TargetEnvironment) =>
      http.request({
        method: "POST",
        path: "/validate",
        options: {
          check: isBuilderSchema("ValidationOut"),
          body: { document },
          query: { env },
        },
      }),
    validateExpression: (check: ExpressionCheck) =>
      http.request({
        method: "POST",
        path: "/validate/expression",
        options: {
          check: isBuilderSchema("FieldCheckOut"),
          body: check,
        },
      }),
    validateTemplate: (check: TemplateCheck) =>
      http.request({
        method: "POST",
        path: "/validate/template",
        options: {
          check: isBuilderSchema("FieldCheckOut"),
          body: check,
        },
      }),
    validateScenarios: (scenarios: JsonValue[]) =>
      http.request({
        method: "POST",
        path: "/validate/scenarios",
        options: {
          check: isBuilderSchema("FieldCheckOut"),
          body: { scenarios },
        },
      }),

    // Scenario checks and publish.
    requestCheck: (graphId: string, body: Partial<CheckRequest> = {}) =>
      http.request({
        method: "POST",
        path: `/drafts/${seg(graphId)}/checks`,
        options: {
          check: isBuilderSchema("CheckRunOut"),
          body,
        },
      }),
    /** Run a stored version's own tests, as it is: never counts for going live. */
    runVersionTests: ({ graphId, version, body = {} }: RunVersionTestsInput) =>
      http.request({
        method: "POST",
        path: `/graphs/${seg(graphId)}/versions/${version}/checks`,
        options: {
          check: isBuilderSchema("CheckRunOut"),
          body,
        },
      }),
    getCheck: (checkId: string) =>
      get(`/checks/${seg(checkId)}`, { check: isBuilderSchema("CheckRunOut") }),
    publish: (graphId: string, options: PublishOptions) =>
      http.request({
        method: "POST",
        path: `/drafts/${seg(graphId)}/publish`,
        options: {
          check: isBuilderSchema("PublishedOut"),
          body: options,
        },
      }),

    // Preview sessions: chat with a stored version or the draft, mock systems only.
    previewOptions: () => get("/previews/options", { check: isPreviewOptions }),
    listPreviews: () => get("/previews", { check: isPreviewList }),
    createPreview: (request: PreviewCreate) =>
      http.request({
        method: "POST",
        path: "/previews",
        options: { check: isPreviewStarted, body: request },
      }),
    getPreview: (previewId: string) =>
      get(`/previews/${seg(previewId)}`, { check: isPreviewSession }),
    endPreview: (previewId: string) =>
      http.request({
        method: "DELETE",
        path: `/previews/${seg(previewId)}`,
        options: {
          check: isBuilderSchema("PreviewEndedOut"),
        },
      }),
    openPreviewConversation: (previewId: string, isNew = false) =>
      http.request({
        method: "POST",
        path: `/previews/${seg(previewId)}/conversation`,
        options: {
          check: isBuilderSchema("PreviewChatFeed"),
          body: { new: isNew },
        },
      }),
    sendPreviewTurn: (previewId: string, turn: PreviewTurnSend) =>
      http.request({
        method: "POST",
        path: `/previews/${seg(previewId)}/turns`,
        options: {
          check: isPreviewTurn,
          body: turn,
        },
      }),
    previewMessages: ({ previewId, after }: PreviewMessagesInput) =>
      get(`/previews/${seg(previewId)}/messages`, {
        check: isBuilderSchema("PreviewChatFeed"),
        query: { after },
      }),
    postPreviewEvent: (previewId: string, event: PreviewEvent) =>
      http.request({
        method: "POST",
        path: `/previews/${seg(previewId)}/events`,
        options: {
          check: isBuilderSchema("PreviewChatFeed"),
          body: event,
        },
      }),
    advancePreviewClock: ({ previewId, advance, after }: AdvancePreviewClockInput) =>
      http.request({
        method: "POST",
        path: `/previews/${seg(previewId)}/clock`,
        options: {
          check: isBuilderSchema("ClockOut"),
          body: { advance, after },
        },
      }),
    previewTraversal: ({ previewId, traversalId }: PreviewTraversalInput) =>
      get(`/previews/${seg(previewId)}/traversals/${seg(traversalId)}`, {
        check: isBuilderSchema("TraversalReportOut"),
      }),
    /** An open test chat's whole conversation so far. */
    previewTranscript: (previewId: string) =>
      get(`/previews/${seg(previewId)}/transcript`, {
        check: isBuilderSchema("TestChatTranscriptOut"),
      }),
    /** Saved test chats, newest first; `cursor` is the last page's `next_cursor`. */
    testChatHistory: (cursor?: string | null, limit?: number) =>
      get("/previews/history", {
        check: isBuilderSchema("TestChatHistoryOut"),
        query: { cursor, limit },
      }),
    savedTestChat: (previewId: string) =>
      get(`/previews/history/${seg(previewId)}`, {
        check: isBuilderSchema("TestChatTranscriptOut"),
      }),

    // Connections: installed connectors, read only, and their reachability probe.
    connections: () => get("/connections", { check: isBuilderSchema("ConnectionsOut") }),
    probeConnection: (connectorId: string) =>
      http.request({
        method: "POST",
        path: `/connections/${seg(connectorId)}/probe`,
        options: {
          check: isBuilderSchema("ProbeOut"),
          body: {},
        },
      }),

    // Translation drafts: Gemini drafts, the author reviews; nothing is stored.
    translate: (request: TranslateRequest) =>
      http.request({
        method: "POST",
        path: "/translate",
        options: { check: isBuilderSchema("TranslateOut"), body: request },
      }),
  }
}

export function createBrowserApi(baseUrl?: string, fetchImpl?: FetchLike): BuilderApi {
  return createBuilderApi(createHttp(baseUrl, fetchImpl))
}
