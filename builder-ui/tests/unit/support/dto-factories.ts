/**
 * Builder API values at their real types for the unit tests: each factory fills the fields a
 * test does not care about, so a test names only what it checks.
 */
import type {
  CheckRun,
  GraphEvent,
  GraphOverview,
  PreviewOptions,
  PreviewSession,
  PreviewTraversal,
  VersionSummary,
} from "@/shared/api/builder/dto"
import type { components } from "@/shared/api/builder/schema"

type Schemas = components["schemas"]

export type CheckReport = Schemas["CheckReportOut"]
export type ScenarioReport = Schemas["ScenarioReportOut"]
/** A diagnosis as the engine sends it inside a check report. */
export type ReportDiagnosis = Schemas["Diagnosis"]
export type Finding = Schemas["FindingOut"]
export type Visit = Schemas["VisitOut"]

/** A finished check run with no report unless one is given. */
export function checkRun(fields: Partial<CheckRun> = {}): CheckRun {
  return {
    check_id: "c",
    graph_id: "g",
    draft_revision: 1,
    candidate_checksum: "checksum",
    status: "PASSED",
    kind: "GATE",
    suggestion_ids: [],
    scenario_ids: [],
    requested_at: "2026-01-01T00:00:00Z",
    requested_by: "local",
    started_at: null,
    finished_at: null,
    attempts: 1,
    report: null,
    ...fields,
  }
}

/** A check report holding only what is given. */
export function checkReport(fields: Partial<CheckReport> = {}): CheckReport {
  return { duration_s: 0, ...fields }
}

/** One test's result in a check report. */
export function scenarioReport(
  fields: Pick<ScenarioReport, "id" | "status"> & Partial<ScenarioReport>,
): ScenarioReport {
  return { model_calls: 0, model_blocked: false, duration_s: 0, ...fields }
}

/** A diagnosis as the engine reports it: an expectation mismatch the test is blamed for. */
export function reportDiagnosis(fields: Partial<ReportDiagnosis> = {}): ReportDiagnosis {
  return {
    outcome: "FAILED",
    category: "EXPECTATION_MISMATCH",
    blame: "TEST",
    headline: "The ending did not match",
    why: "The customer cancelled.",
    step: null,
    route: null,
    evidence: { checks: [], transcript_tail: [], tool: null, tool_error: null, detail: null },
    fixes: [{ action: "EDIT_TEST", title: "A useful fix", detail: "Review the expected ending." }],
    ...fields,
  }
}

/** A traversal report: the traversal as given, no visits unless given. */
export function traversalReport(
  traversal: Partial<PreviewTraversal["traversal"]> = {},
  visits: Visit[] = [],
): PreviewTraversal {
  return {
    traversal: {
      id: "t1",
      graph: "g@1",
      status: "COMPLETED",
      cursor: "done",
      frames: [],
      outcome: null,
      ...traversal,
    },
    visits,
    tool_calls: [],
    decisions: [],
    model_calls: [],
  }
}

/** One card the traversal visited. */
export function visit(fields: Pick<Visit, "node_id"> & Partial<Visit>): Visit {
  return {
    seq: 0,
    depth: 0,
    graph: "g@1",
    node_type: "ASK",
    status: "DONE",
    edge_label: null,
    to_node_id: null,
    started_at: "",
    ended_at: "",
    messages_sent: 0,
    ...fields,
  }
}

/** A stored version's summary line. */
export function versionSummary(
  version: number,
  status: VersionSummary["status"] = "PUBLISHED",
): VersionSummary {
  return { version, status, published_at: "", published_by: "local" }
}

/** A workflow in the library with the given versions, all published. */
export function graphOverview(
  fields: Pick<GraphOverview, "graph_id"> & Partial<GraphOverview>,
): GraphOverview {
  return {
    kind: "ROOT",
    title: fields.graph_id,
    versions: [],
    active: null,
    draft_revision: null,
    ...fields,
  }
}

/** A history event on workflow `g`. */
export function graphEvent(kind: GraphEvent["kind"], fields: Partial<GraphEvent> = {}): GraphEvent {
  return {
    event_id: `${kind}${Math.random()}`,
    graph_id: "g",
    version: null,
    kind,
    actor: "local",
    at: "",
    details: {},
    ...fields,
  }
}

/** Test chat options with nothing to pick unless given. */
export function previewOptions(fields: Partial<PreviewOptions> = {}): PreviewOptions {
  return {
    configured: true,
    model_configured: true,
    channels: ["web"],
    fixtures: [],
    customers: [],
    event_sources: [],
    limits: { ttl_s: 1800, max_sessions: 4, max_turns: 200 },
    ...fields,
  }
}

/** An open test chat on the draft of workflow `g`. */
export function previewSession(fields: Partial<PreviewSession> = {}): PreviewSession {
  return {
    preview_id: "p",
    target: {
      kind: "draft",
      graph_id: "g",
      graph_kind: "ROOT",
      version: null,
      revision: 1,
      checksum: null,
      installed_as: "g@draft",
      target_ref: "g@draft",
      retired: false,
    },
    installed_as: "g@draft",
    world: {
      channel: "web",
      fixture: null,
      user_key: "user-1001",
      clock_at: "",
      graphs: [],
      active: [],
      via: null,
      harness: null,
    },
    notes: [],
    stale: false,
    current_revision: 1,
    created_at: "",
    created_by: "local",
    last_used_at: "",
    expires_at: "",
    turns: 0,
    turns_left: 200,
    model_calls: 0,
    draft_errors: [],
    ...fields,
  }
}
