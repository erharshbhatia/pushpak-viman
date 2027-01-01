/**
 * Every `/v1/builder` operation → the client function that calls it. The operations are typed
 * against the generated OpenAPI paths, and `ALL_OPERATIONS_COVERED` below fails the typecheck when
 * one has no entry; tests/api-coverage.test.ts checks the same at runtime, and that the UI calls
 * each function.
 */
import type { BuilderApi } from "./client"
import type { paths } from "./schema"

type Method = "get" | "put" | "post" | "delete" | "patch"

/** `"GET /v1/builder/graphs"`, ... : one per operation in the generated types. */
export type BuilderOperation = {
  [P in keyof paths]: {
    [M in Method]: paths[P][M] extends undefined ? never : `${Uppercase<M>} ${P & string}`
  }[Method]
}[keyof paths]

export type ClientFunction = Exclude<keyof BuilderApi, "baseUrl">

export const API_OPERATIONS = {
  getPaths: "GET /v1/builder/drafts/{graph_id}/paths",
  getDraftCoverage: "GET /v1/builder/drafts/{graph_id}/coverage",
  getVersionCoverage: "GET /v1/builder/graphs/{graph_id}/versions/{version}/coverage",
  generateSuggestions: "POST /v1/builder/drafts/{graph_id}/suggestions:generate",
  listSuggestions: "GET /v1/builder/drafts/{graph_id}/suggestions",
  acceptSuggestion: "POST /v1/builder/suggestions/{sid}:accept",
  dismissSuggestion: "POST /v1/builder/suggestions/{sid}:dismiss",
  listFixtures: "GET /v1/builder/fixtures",
  createFixture: "POST /v1/builder/fixtures",
  getFixture: "GET /v1/builder/fixtures/{fixture_id}",
  updateFixture: "PUT /v1/builder/fixtures/{fixture_id}",
  deleteFixture: "DELETE /v1/builder/fixtures/{fixture_id}",
  describeFixture: "POST /v1/builder/fixtures:describe",
  // Catalog (11)
  nodeTypes: "GET /v1/builder/catalog/node-types",
  nodeTypeSchema: "GET /v1/builder/catalog/node-types/{node_type}/schema",
  graphSchema: "GET /v1/builder/catalog/graph-schema",
  tools: "GET /v1/builder/catalog/tools",
  types: "GET /v1/builder/catalog/types",
  functions: "GET /v1/builder/catalog/functions",
  filters: "GET /v1/builder/catalog/filters",
  subgraphs: "GET /v1/builder/catalog/subgraphs",
  eventSources: "GET /v1/builder/catalog/event-sources",
  enums: "GET /v1/builder/catalog/enums",
  teams: "GET /v1/builder/catalog/teams",
  // Graphs (9, with callers and take offline)
  listGraphs: "GET /v1/builder/graphs",
  getVersion: "GET /v1/builder/graphs/{graph_id}/versions/{version}",
  versionUsage: "GET /v1/builder/graphs/{graph_id}/versions/{version}/usage",
  versionCallers: "GET /v1/builder/graphs/{graph_id}/versions/{version}/callers",
  activate: "PUT /v1/builder/graphs/{graph_id}/active",
  deactivate: "DELETE /v1/builder/graphs/{graph_id}/active",
  retire: "POST /v1/builder/graphs/{graph_id}/versions/{version}/retire",
  events: "GET /v1/builder/graphs/{graph_id}/events",
  exportVersion: "GET /v1/builder/graphs/{graph_id}/versions/{version}/export",
  // Drafts (5)
  createDraft: "POST /v1/builder/drafts",
  listDrafts: "GET /v1/builder/drafts",
  getDraft: "GET /v1/builder/drafts/{graph_id}",
  saveDraft: "PUT /v1/builder/drafts/{graph_id}",
  deleteDraft: "DELETE /v1/builder/drafts/{graph_id}",
  // Validation (5)
  validateDraft: "POST /v1/builder/drafts/{graph_id}/validate",
  validateDocument: "POST /v1/builder/validate",
  validateExpression: "POST /v1/builder/validate/expression",
  validateTemplate: "POST /v1/builder/validate/template",
  validateScenarios: "POST /v1/builder/validate/scenarios",
  // Checks (2) and publish (1)
  requestCheck: "POST /v1/builder/drafts/{graph_id}/checks",
  runVersionTests: "POST /v1/builder/graphs/{graph_id}/versions/{version}/checks",
  getCheck: "GET /v1/builder/checks/{check_id}",
  publish: "POST /v1/builder/drafts/{graph_id}/publish",
  // Preview sessions (11)
  previewOptions: "GET /v1/builder/previews/options",
  listPreviews: "GET /v1/builder/previews",
  createPreview: "POST /v1/builder/previews",
  getPreview: "GET /v1/builder/previews/{preview_id}",
  endPreview: "DELETE /v1/builder/previews/{preview_id}",
  openPreviewConversation: "POST /v1/builder/previews/{preview_id}/conversation",
  sendPreviewTurn: "POST /v1/builder/previews/{preview_id}/turns",
  previewMessages: "GET /v1/builder/previews/{preview_id}/messages",
  postPreviewEvent: "POST /v1/builder/previews/{preview_id}/events",
  advancePreviewClock: "POST /v1/builder/previews/{preview_id}/clock",
  previewTraversal: "GET /v1/builder/previews/{preview_id}/traversals/{traversal_id}",
  // Test chat transcripts (3)
  previewTranscript: "GET /v1/builder/previews/{preview_id}/transcript",
  testChatHistory: "GET /v1/builder/previews/history",
  savedTestChat: "GET /v1/builder/previews/history/{preview_id}",
  // Connections (2)
  connections: "GET /v1/builder/connections",
  probeConnection: "POST /v1/builder/connections/{connector_id}/probe",
  // Translation drafts (1; the language tabs call it)
  translate: "POST /v1/builder/translate",
} as const satisfies Record<ClientFunction, BuilderOperation>

type Covered = (typeof API_OPERATIONS)[ClientFunction]
type Missing = Exclude<BuilderOperation, Covered>
/** A typecheck error here names an OpenAPI operation the client has no function for. */
export const ALL_OPERATIONS_COVERED: [Missing] extends [never] ? true : Missing = true
