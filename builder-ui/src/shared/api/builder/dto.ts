/**
 * Named shapes of `/v1/builder`, taken from the generated OpenAPI types
 * (`schema.d.ts`, `npm run gen:api`). JSON payload fields (spec, layout, scenarios), which
 * OpenAPI can only type as `unknown`, are narrowed to `JsonValue` here, once, at the edge.
 */
import type { JsonObject, JsonValue } from "@/shared/lib/json"

import type { components, operations } from "./schema"

type Schemas = components["schemas"]
export type EdgeRef = Schemas["EdgeRefOut"]
export type EdgeDriver = Schemas["EdgeDriver"]
export type Constraint = Schemas["ConstraintOut"]
export type PathStep = Schemas["PathStepOut"]
export type CoveragePath = Schemas["PathOut"]
export type PathCriterion = Schemas["CoverageCriterion"]
export type PathsQuery = NonNullable<
  operations["draft_paths_v1_builder_drafts__graph_id__paths_get"]["parameters"]["query"]
>
/** A draft's paths; `truncated` when the server sent only part of them. */
export type PathsOut = { paths: CoveragePath[]; truncated: boolean }
export type Coverage = Schemas["CoverageOut"]
export type SuggestionStatus = Schemas["SuggestionStatus"]
/** `diagnosis` is the engine's wire shape; `deriveDiagnosis` reads it into a `Diagnosis`. */
export type Suggestion = Omit<Schemas["SuggestionOut"], "scenario"> & { scenario: JsonObject }
export type GenerateRequest = Schemas["GenerateRequest"]
export type FixtureOrigin = Schemas["FixtureOrigin"]
export type Fixture = Schemas["engine__entrypoints__api__builder__models__FixtureOut"]
export type FixturePage = Schemas["FixturePage"]
export type FixtureCreate = Schemas["CreateFixtureRequest"]
export type FixtureUpdate = Schemas["SaveFixtureRequest"]
/** A fixture and the revision tag to send back as `If-Match` when saving it. */
export type FixtureWithEtag = { fixture: Fixture; etag: string }
export type FixtureDescribe = Schemas["DescribeFixtureRequest"]
export type CheckRunKind = Schemas["CheckRunKind"]
export type CheckRequest = Schemas["CheckRequest"]
type Documented<T> = Omit<T, "spec" | "layout" | "scenarios"> & {
  spec: JsonObject
  layout: JsonObject | null
  scenarios: JsonValue[]
}

export type GraphKind = Schemas["GraphKindName"]
export type GraphStatus = Schemas["GraphStatus"]
export type TargetEnvironment = Schemas["TargetEnvironment"]

export type GraphOverview = Schemas["GraphOverviewOut"]
export type VersionSummary = Schemas["VersionSummaryOut"]
export type GraphVersion = Documented<Schemas["GraphVersionOut"]>
export type VersionUsage = Schemas["UsageOut"]
/** Who pins a subgraph version: stored versions and drafts, with the nodes. */
export type VersionCallers = Schemas["CallersOut"]
export type VersionCaller = Schemas["CallerOut"]
export type DraftCaller = Schemas["DraftCallerOut"]
export type GraphEvent = Schemas["EventOut"]
export type EventPage = Schemas["EventPage"]
export type Activated = Schemas["ActivatedOut"]
/** Take offline: the active pointer was removed; open traversals finish on `previous`. */
export type Deactivated = Schemas["DeactivatedOut"]
export type Retired = Schemas["RetiredOut"]

export type Draft = Documented<Schemas["DraftOut"]>
export type DraftSummary = Schemas["DraftSummaryOut"]
export type DraftPage = Schemas["DraftPage"]
export type DraftDeleted = Schemas["DraftDeletedOut"]
export interface DraftSave {
  spec: JsonObject
  layout?: JsonObject | null
  scenarios?: JsonValue[]
}

export type Diagnostic = Schemas["DiagnosticOut"]
export type Validation = Schemas["ValidationOut"]
export type FieldCheck = Schemas["FieldCheckOut"]
export type ExpressionCheck = Schemas["ExpressionCheckRequest"]
export type TemplateCheck = Schemas["TemplateCheckRequest"]
export type CheckRun = Schemas["CheckRunOut"]
export type PublishRequest = Schemas["PublishRequest"]
export type Published = Schemas["PublishedOut"]
export type Problem = Schemas["Problem"]

export type NodeTypeOut = Schemas["NodeTypeOut"]
export type SubgraphOut = Schemas["SubgraphOut"]
export type ToolOut = Schemas["ToolOut"]
/** A status update a write starts. */
export type CallbackOut = Schemas["CallbackOut"]
export type NamedTypeOut = Schemas["NamedTypeOut"]
export type FunctionOut = Schemas["FunctionOut"]
export type EventSourceOut = Schemas["EventSourceOut"]
/** A hand-off team from the engine's teams file. */
export type TeamOut = Schemas["TeamOut"]
export type EnumsOut = Schemas["EnumsOut"]

// Preview sessions: chat with a stored version or the draft in an isolated world.
export type TestChatMode = Schemas["TestChatMode"]
export type PreviewOptions = Omit<
  Schemas["PreviewOptionsOut"],
  "connected_configured" | "connected_channels" | "connected_tools"
> & {
  connected_configured?: boolean
  connected_channels?: string[]
  connected_tools?: string[]
}
export type PreviewCreate = Omit<Schemas["PreviewCreateRequest"], "inputs" | "mode"> & {
  mode?: TestChatMode
  inputs?: Record<string, JsonValue>
}
export type PreviewSession = Omit<Schemas["PreviewSessionOut"], "mode"> & { mode?: TestChatMode }
export type PreviewTarget = Schemas["PreviewTargetOut"]
export type PreviewStarted = Omit<Schemas["PreviewStartedOut"], "session"> & {
  session: PreviewSession
}
export type PreviewList = Omit<Schemas["PreviewListOut"], "items"> & { items: PreviewSession[] }
export type PreviewEnded = Schemas["PreviewEndedOut"]
export type PreviewFeed = Schemas["PreviewChatFeed"]
export type PreviewMessage = Schemas["PreviewChatMessage"]
export type PreviewMessageMeta = Schemas["PreviewMessageMeta"]
export type PreviewTurnSend = Schemas["PreviewTurnRequest"]
export type PreviewTurn = Omit<Schemas["PreviewTurnOut"], "session"> & { session: PreviewSession }
export type PreviewEvent = Schemas["PreviewEventRequest"]
export type PreviewClock = Schemas["ClockOut"]
export type PreviewTraversal = Schemas["TraversalReportOut"]
export type PreviewFailure = Schemas["PreviewFailureOut"]
export type PreviewFailureCode = Schemas["FailureCode"]
export type PreviewFixture = PreviewOptions["fixtures"][number]
export type PreviewFixtureCovers = Schemas["FixtureCoversOut"]
export type PreviewCustomer = Schemas["CustomerOut"]
export type PreviewEventSource = Schemas["EventSourceOptionOut"]
// Test chat transcripts: an open chat's whole conversation and the saved history.
export type TestChatSummary = Schemas["TestChatSummaryOut"]
export type TestChatTranscript = Schemas["TestChatTranscriptOut"]
export type TestChatHistory = Schemas["TestChatHistoryOut"]
export type TranscriptMessage = Schemas["TranscriptMessage"]
export type EventStatus = Schemas["EventStatusOut"]
export type CatalogField = Schemas["FieldOut"]

/**
 * One scenario of a check report (`CheckRunOut.report.scenarios[]`, a JSON object in the
 * OpenAPI document): the fields the simulator's checker writes. `transcript` lists what the
 * customer and the world did, what the bot said and which nodes each script entry visited;
 * `failure` is the first failure in one plain sentence, `failure_node_id` the node it stopped at.
 */
export interface CheckScenarioDetail {
  edges_taken?: string[]
  failure: string | null
  failure_entry: number | null
  failure_node: string | null
  failure_node_id: string | null
  transcript: CheckTranscriptLine[]
}

export interface CheckTranscriptLine {
  edges?: string[]
  kind:
    | "user"
    | "reply"
    | "contact"
    | "event"
    | "advance"
    | "fault"
    | "crash"
    | "expect"
    | "assert"
    | "note"
    | "visits"
  text: string
  /** The script entry (0-based) that produced the line; null for the start and `assert`. */
  entry: number | null
  /** `visits` lines: the frame paths visited, in order. */
  nodes: string[]
}

// Connections: what the tools talk to; never a secret (origin only, credentials as a boolean).
export type Connections = Schemas["ConnectionsOut"]
export type Connection = Schemas["ConnectionOut"]
export type ConnectionOperation = Schemas["ConnectionOperationOut"]
export type ConnectionVersionUse = Schemas["ConnectionVersionUseOut"]
export type ConnectionDraftUse = Schemas["ConnectionDraftUseOut"]
export type ConnectionProbe = Schemas["ProbeOut"]

/** A draft and the revision tag to send back as `If-Match` when saving it. */
export interface DraftWithEtag {
  draft: Draft
  etag: string
}

/** Translation drafts: the author reviews them in the language tabs before saving. */
export type TranslateRequest = Schemas["TranslateIn"]
export type Translated = Schemas["TranslateOut"]
