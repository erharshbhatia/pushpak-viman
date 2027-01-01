/**
 * A check run's report (`CheckRunOut.report`, stored as JSON by the engine's `CheckReport`):
 * overall status, error, notes, counts, the version the candidate ran as, and per
 * scenario its status, failures and model use. OpenAPI types it as a JSON object; this reads
 * it into a typed view, tolerating missing keys. Pure.
 */

import type { Diagnosis, DiagnosisSummary } from "@/shared/api/builder/diagnosis"
import type { CheckRun, GraphEvent } from "@/shared/api/builder/dto"
import { isOneOf } from "@/shared/lib/guards"
import type { JsonValue } from "@/shared/lib/json"
import { asObject } from "@/shared/lib/json"

import { deriveDiagnosis, type DiagnosisContext } from "./diagnosis/derive"
import { jsonValue, readDiagnosisSummary, record } from "./diagnosis/read"
import { groupFindings, readTranscript, type TranscriptLine } from "./plain-report"

/** The statuses a check run ends in; polling stops at them. */
export const TERMINAL_CHECK_STATUSES = ["PASSED", "FAILED", "ERROR"] as const

export function isTerminal(status: string): boolean {
  return isOneOf(TERMINAL_CHECK_STATUSES, status)
}

/** One test's result as the report shows it. */
export interface ScenarioResult {
  diagnosis: Diagnosis | null
  edgesTaken?: string[]
  id: string
  title: string
  status: string
  failures: string[]
  modelCalls: number
  modelBlocked: boolean
  durationS: number
  /** What happened in the run (`transcript`), or null when the report has none. */
  transcript: TranscriptLine[] | null
  /** The first failure as the simulator words it (`failure`), or null. */
  failure: string | null
  /**
   * The script entry the first failure is at (`failure_entry`), or null for the final
   * check.
   */
  failureEntry: number | null
  /**
   * The frame path the conversation was at (`failure_node`: `sub/node` or a root node
   * id).
   */
  failureNode: string | null
  /** That node's own id (`failure_node_id`). */
  failureNodeId: string | null
}

/** A check run's report read into a typed view. */
export interface CheckReportView {
  diagnosisSummary: DiagnosisSummary | null
  findings?: ReturnType<typeof groupFindings>
  coverage?: { total_edges: number; covered_edges: number; diagnosis: Diagnosis | null }
  status: string
  error: string | null
  installedAs: string | null
  durationS: number
  counts: Record<string, number>
  scenarios: ScenarioResult[]
  notes: string[]
}

const str = (v: JsonValue | undefined, fallback = ""): string =>
  typeof v === "string" ? v : fallback
const num = (v: JsonValue | undefined): number => (typeof v === "number" ? v : 0)
const strings = (v: JsonValue | undefined): string[] =>
  Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []

/** `report` is `CheckRunOut.report` (an untyped JSON object, or null until finished). */
export function readReport(
  report: unknown,
  context: DiagnosisContext = {},
): CheckReportView | null {
  if (
    report === null ||
    report === undefined ||
    typeof report !== "object" ||
    Array.isArray(report)
  )
    return null

  const r = asObject(jsonValue(report))
  const counts = Object.fromEntries(Object.entries(asObject(r.counts)).map(([k, v]) => [k, num(v)]))
  const scenarios = (Array.isArray(r.scenarios) ? r.scenarios : []).map((raw): ScenarioResult => {
    const s = asObject(raw)
    const result: ScenarioResult = {
      diagnosis: deriveDiagnosis(s, { ...context, kind: "scenario", error: r.error }),
      id: str(s.id),
      title: str(s.title),
      status: str(s.status, "UNKNOWN"),
      failures: strings(s.failures),
      modelCalls: num(s.model_calls),
      modelBlocked: s.model_blocked === true,
      durationS: num(s.duration_s),
      transcript: readTranscript(s.transcript),
      failure: typeof s.failure === "string" && s.failure.trim() ? s.failure : null,
      failureEntry: typeof s.failure_entry === "number" ? s.failure_entry : null,
      failureNode: typeof s.failure_node === "string" && s.failure_node ? s.failure_node : null,
      failureNodeId:
        typeof s.failure_node_id === "string" && s.failure_node_id ? s.failure_node_id : null,
    }

    if (Array.isArray(s.edges_taken)) result.edgesTaken = strings(s.edges_taken)

    return result
  })

  const coverage = asObject(r.coverage)
  const view: CheckReportView = {
    diagnosisSummary: readDiagnosisSummary(r.diagnosis_summary),
    status: str(r.status, "UNKNOWN"),
    error: typeof r.error === "string" ? r.error : null,
    installedAs: typeof r.installed_as === "string" ? r.installed_as : null,
    durationS: num(r.duration_s),
    counts,
    scenarios,
    notes: strings(r.notes),
  }

  if (Array.isArray(r.findings)) view.findings = groupFindings(r.findings, context)

  if (typeof coverage.total_edges === "number" && typeof coverage.covered_edges === "number") {
    view.coverage = {
      diagnosis: deriveDiagnosis(r.coverage),
      total_edges: coverage.total_edges,
      covered_edges: coverage.covered_edges,
    }
  }

  return view
}

interface LatestCheckIdInput {
  events: readonly GraphEvent[]
  revision: number
  draftCreatedAt: string
}

/**
 * The newest check requested for the draft as it is now, from the graph's audit trail
 * (`CHECK_REQUESTED` events carry `check_id` and `draft_revision`). The API has no "latest
 * check of a draft" read, so after a reload this is how the UI finds it again. A request
 * older than the draft itself belongs to an earlier draft generation (revisions restart).
 */
export function latestCheckId({
  events,
  revision,
  draftCreatedAt,
}: LatestCheckIdInput): string | null {
  const created = Date.parse(draftCreatedAt)
  let best: { id: string; at: number } | null = null

  for (const event of events) {
    if (event.kind !== "CHECK_REQUESTED") continue

    const details = record(event.details)
    const at = Date.parse(event.at)

    if (details.draft_revision !== revision || typeof details.check_id !== "string" || at < created)
      continue

    if (!best || at > best.at) best = { id: details.check_id, at }
  }

  return best?.id ?? null
}

/** After this long PENDING, a check is probably not being picked up: no worker runs. */
export const NO_WORKER_AFTER_S = 20

/** Seconds since the check was requested (0 for an unreadable time). */
export function waitedSeconds(run: Pick<CheckRun, "requested_at">, nowMs: number): number {
  const requested = Date.parse(run.requested_at)

  return Number.isNaN(requested) ? 0 : Math.max(0, Math.floor((nowMs - requested) / 1000))
}

/**
 * Whether to say that no checker is picking the check up: still PENDING after
 * `NO_WORKER_AFTER_S`.
 */
export function looksUnpicked(
  run: Pick<CheckRun, "status" | "requested_at">,
  nowMs: number,
): boolean {
  return run.status === "PENDING" && waitedSeconds(run, nowMs) >= NO_WORKER_AFTER_S
}

/** `75` → `1 min 15 s`. */
export function formatWait(seconds: number): string {
  if (seconds < 60) return `${seconds} s`

  const minutes = Math.floor(seconds / 60)

  if (minutes < 60) return `${minutes} min ${seconds % 60} s`

  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`
}

/** Whether `run` judged exactly this draft revision (a later save makes it stale). */
export function isCurrent(run: CheckRun | null | undefined, revision: number): run is CheckRun {
  return !!run && run.draft_revision === revision
}

/**
 * The check runs requested for a stored version (`CHECK_REQUESTED` with `graph_version`, kind
 * GATE: not a draft's run, which carries `draft_revision`), newest first. The page reading
 * them still skips runs of a single test, which the trail does not mark.
 */
export function versionCheckIds({
  events,
  version,
}: {
  events: readonly GraphEvent[]
  version: number
}): string[] {
  return events
    .flatMap((event) => {
      const details = record(event.details)

      return event.kind === "CHECK_REQUESTED" &&
        details.graph_version === version &&
        (details.kind ?? "GATE") === "GATE" &&
        typeof details.check_id === "string"
        ? [{ id: details.check_id, at: Date.parse(event.at) }]
        : []
    })
    .toSorted((a, b) => b.at - a.at)
    .map((found) => found.id)
}
