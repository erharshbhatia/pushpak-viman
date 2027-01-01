import { CaretRightIcon, CircleNotchIcon, ClockIcon } from "@phosphor-icons/react"
import { useMemo, useState } from "react"
import { Link } from "react-router-dom"

import { nodeName } from "@/entities/flow"
import type { CheckRun } from "@/shared/api/builder/dto"
import { useNow } from "@/shared/hooks/use-now"
import { cn } from "@/shared/lib/cn"
/**
 * A test run as the author reads it: "2 tests · 1 failed",
 * then for each test whether it passed and, when it did not, a plain sentence per failure, the
 * conversation with the failing entry highlighted (the run's transcript when the report has one,
 * else the test's own script) and "Open this step" on the canvas. The check id, the
 * revision, the ref it ran as, model calls and the engine's own failure texts sit under
 * "Engineering details".
 */
import { lookup } from "@/shared/lib/guards"
import { asObject, type JsonValue } from "@/shared/lib/json"
import { textKeys } from "@/shared/lib/text-keys"
import { Badge } from "@/shared/ui/badge"
import { Button } from "@/shared/ui/button"
import { Toggle } from "@/shared/ui/toggle"

import type { DiagnosisContext } from "../model/diagnosis/derive"
import { blameLabel, categoryLabel, summarizeReport } from "../model/diagnosis/diagnosis"
import {
  failureStep,
  parseFailure,
  plainLine,
  plainSentence,
  scriptTranscript,
  type NameOf,
  type TranscriptLine,
} from "../model/plain-report"
import {
  formatWait,
  isTerminal,
  looksUnpicked,
  readReport,
  waitedSeconds,
  type CheckReportView,
  type ScenarioResult,
} from "../model/report"
import { DiagnosisCard, type DiagnosisHost, type DiagnosisSubject } from "./DiagnosisCard"
import { foldSummary, hint, note } from "./look"

/** Following a check: whether polling is stopped, and how to stop or restart it. */
export interface Following {
  paused: boolean
  onCancel: () => void
  onResume: () => void
}

/** What the report needs from the draft to speak in names and link to steps (optional). */
export interface ReportContext {
  diagnosisContext?: DiagnosisContext
  diagnosisHost?: (subject: DiagnosisSubject) => DiagnosisHost
  /** The draft's tests (each test's own script stands in for a missing transcript). */
  scenarios: readonly JsonValue[]
  nameOf: NameOf
  /** The canvas page of a step (frame path), focused; null when it has none. */
  linkOf: (path: string) => string | null
}

const RESULT_WORDS = {
  PASSED: "Passed",
  FAILED: "Failed",
  ERROR: "Could not run",
  DEFERRED: "Not run yet",
  PENDING: "Waiting to run",
  RUNNING: "Running",
} satisfies Record<string, string>

/** A run's or a test's status in the author's words (an unknown status as it is). */
export function resultWords(status: string): string {
  return lookup(RESULT_WORDS, status) ?? status
}

/** "2 tests · 1 did not pass" / "3 tests · all passed"; "No tests ran" when there are none. */
export function summaryLine(results: readonly ScenarioResult[]): string {
  const n = results.length
  const failed = results.filter((s) => s.status !== "PASSED").length
  const tests = `${n} test${n === 1 ? "" : "s"}`

  if (n === 0) return "No tests ran"

  return failed === 0 ? `${tests} · all passed` : `${tests} · ${failed} did not pass`
}

/** A check run as the author reads it: status, summary, filters, findings and each test. */
export function CheckRunView({
  run,
  stale,
  following,
  context,
}: {
  run: CheckRun
  stale?: boolean
  following?: Following
  context?: ReportContext
}) {
  const [blame, setBlame] = useState<string | undefined>()
  const [category, setCategory] = useState<string | undefined>()

  const diagnosisContext = context?.diagnosisContext
  const nameOf = context?.nameOf
  // Read once per report and context, not on every second the wait timer ticks.
  const report = useMemo(
    () => readReport(run.report, { ...diagnosisContext, nameOf }),
    [run.report, diagnosisContext, nameOf],
  )
  const summary =
    report || run.status === "FAILED" || run.status === "ERROR"
      ? summarizeReport(report, run.status)
      : null
  const matches = (diagnosis: ScenarioResult["diagnosis"]) =>
    (!blame && !category) ||
    (!!diagnosis &&
      (!blame || diagnosis.blame === blame) &&
      (!category || diagnosis.category === category))
  const waiting = !isTerminal(run.status)
  const now = useNow(1000, waiting && !following?.paused)
  const waited = waitedSeconds(run, now)

  return (
    <div
      className="check-run flex flex-col gap-4 font-sans text-sm leading-sm text-text [--wb-font-family:var(--font-sans)]"
      data-testid="check-run"
      data-status={run.status}
    >
      {run.kind === "EXPLORE" && (
        <h3 className="m-0 text-sm leading-[18px] font-semibold text-text">
          Exploration run (doesn&apos;t affect publishing)
        </h3>
      )}
      <div className="flex flex-wrap items-center gap-2.5">
        <StatusBadge status={run.status} />
        <span className="text-sm leading-[18px] font-medium text-text" data-testid="check-summary">
          {headlineOf({ report, waiting, status: run.status })}
        </span>
        {waiting && !following?.paused && (
          <span
            className="text-sm leading-[18px] text-text-tertiary tabular-nums"
            data-testid="check-waiting"
          >
            {run.status === "PENDING" ? "queued" : "running"} · {formatWait(waited)}
          </span>
        )}
        {report?.coverage && (
          <span className="text-sm leading-[18px] text-text-tertiary">
            · {report.coverage.covered_edges} of {report.coverage.total_edges} ways covered
          </span>
        )}
        {waiting && following && !following.paused && (
          <Button variant="outline" size="sm" className="ml-auto" onClick={following.onCancel}>
            Cancel
          </Button>
        )}
      </div>
      {waiting && !following?.paused && looksUnpicked(run, now) && (
        <output className={note.warning} data-testid="no-worker-hint">
          The tests are queued but nothing is running them yet. Ask your administrator to start the
          test runner (the check worker).
        </output>
      )}
      {waiting && following?.paused && (
        <p
          className="m-0 flex flex-wrap items-center gap-2.5 text-sm leading-[18px] text-text-secondary"
          data-testid="check-stopped"
        >
          <span className="flex-1">
            Stopped following this run. It stays queued and runs when the test runner starts.
          </span>{" "}
          <Button variant="outline" size="sm" onClick={following.onResume}>
            Check again
          </Button>
        </p>
      )}
      {stale && (
        <p className="m-0 flex items-center gap-2 text-sm leading-[18px] text-text-secondary">
          <ClockIcon aria-hidden="true" className="size-3.5 shrink-0 text-text-tertiary" />
          These results are for earlier changes: run the tests again to go live.
        </p>
      )}
      {summary && (
        <section
          className="flex flex-col gap-2.5 rounded-lg border border-border bg-gray-25 px-3.5 py-3"
          aria-label="What needs attention"
        >
          <output className="m-0 block text-sm leading-sm font-medium text-text">
            {summary.sentence}
          </output>
          <div
            className="flex flex-wrap items-center gap-1.5"
            aria-label="Filter by responsibility"
          >
            <Toggle
              variant="outline"
              size="sm"
              pressed={!blame && !category}
              onPressedChange={() => {
                setBlame(undefined)
                setCategory(undefined)
              }}
            >
              All results
            </Toggle>
            {Object.entries(summary.by_blame).flatMap(([key, count]) =>
              count > 0
                ? [
                    <Toggle
                      key={key}
                      variant="outline"
                      size="sm"
                      pressed={blame === key}
                      onPressedChange={(on) => setBlame(on ? key : undefined)}
                    >
                      {blameLabel(key)} ({count})
                    </Toggle>,
                  ]
                : [],
            )}
          </div>
          <div
            className="flex flex-wrap items-center gap-1.5 empty:hidden"
            aria-label="Filter by problem"
          >
            {Object.entries(summary.by_category).flatMap(([key, count]) =>
              count > 0
                ? [
                    <Toggle
                      key={key}
                      variant="outline"
                      size="sm"
                      pressed={category === key}
                      onPressedChange={(on) => setCategory(on ? key : undefined)}
                    >
                      {categoryLabel(key)} ({count})
                    </Toggle>,
                  ]
                : [],
            )}
          </div>
          {(blame || category) && (
            <p className={hint}>Showing results matching the selected filters.</p>
          )}
        </section>
      )}
      {report?.findings?.map((group) => (
        <section
          key={group.kind}
          className="settings-panel m-0 flex flex-col gap-2.5 rounded-lg border border-border p-3.5"
        >
          <h3 className="m-0 text-sm leading-[18px] font-semibold text-text">{group.heading}</h3>
          <ul className="m-0 flex list-none flex-col gap-2 p-0">
            {textKeys(group.items, (item) => `${item.node ?? ""}:${item.message}`).flatMap(
              ([key, item]) => {
                if (!matches(item.diagnosis)) return []

                const link = item.node ? context?.linkOf(item.node) : null

                return [
                  <li key={key} className="flex flex-col gap-2 text-sm leading-sm">
                    {!item.diagnosis && item.message}{" "}
                    {item.node &&
                      (link ? (
                        <Link to={link} className={linkClass}>
                          Open {context?.nameOf(item.node) ?? nodeName(item.node)}
                        </Link>
                      ) : (
                        <span>{nodeName(item.node)}</span>
                      ))}
                    {item.diagnosis && (
                      <DiagnosisCard
                        diagnosis={item.diagnosis}
                        host={context?.diagnosisHost?.({ pathId: item.path_id ?? undefined })}
                      />
                    )}
                  </li>,
                ]
              },
            )}
          </ul>
        </section>
      ))}
      {report?.error && !summary?.incomplete && (
        <p className={note.danger} data-testid="check-error">
          The tests could not run: {report.error}
        </p>
      )}
      {report && (
        <ul
          className="m-0 flex list-none flex-col overflow-hidden rounded-lg border border-border p-0 empty:hidden"
          data-testid="check-report"
        >
          {report.scenarios.flatMap((s, i) =>
            matches(s.diagnosis)
              ? [<TestResult key={s.id || i} result={s} context={context} />]
              : [],
          )}
        </ul>
      )}
      <details
        className="group flex flex-col gap-2 text-xs leading-xs text-text-secondary"
        data-testid="check-details"
      >
        <summary className={foldSummary}>
          <CaretRightIcon aria-hidden="true" />
          Engineering details
        </summary>
        <p className="m-0 mt-2">
          check <code className="font-mono">{run.check_id}</code> of{" "}
          {run.graph_version != null
            ? `version ${run.graph_version}`
            : `revision ${run.draft_revision}`}
          {run.attempts > 1 ? ` · attempt ${run.attempts}` : ""}
          {report?.installedAs ? ` · ran as ${report.installedAs}` : ""}
          {report ? ` · ${report.durationS.toFixed(1)} s` : ""}
        </p>
        {report && report.notes.length > 0 && (
          <ul className="m-0 mt-2 pl-4">
            {textKeys(report.notes, (n) => n).map(([key, n]) => (
              <li key={key}>{n}</li>
            ))}
          </ul>
        )}
        {report && (
          <div className="mt-2 overflow-x-auto rounded-md border border-border">
            <table className="w-full border-collapse text-left text-xs leading-xs">
              <thead className="bg-subtle text-text-tertiary">
                <tr>
                  <th className={th}>Scenario</th>
                  <th className={th}>Status</th>
                  <th className={th}>Failures</th>
                  <th className={th}>Model calls</th>
                  <th className={th}>Time</th>
                </tr>
              </thead>
              <tbody>
                {report.scenarios.map((s) => (
                  <tr key={s.id} className="border-t border-border">
                    <td className={td}>
                      <code className="font-mono">{s.id}</code>
                    </td>
                    <td className={td}>{s.status}</td>
                    <td className={td}>
                      {textKeys(s.failures, (f) => f).map(([key, f]) => (
                        <div key={key}>
                          <code className="font-mono">{f}</code>
                        </div>
                      ))}
                    </td>
                    <td className={td}>
                      {s.modelCalls}
                      {s.modelBlocked ? " (no model key)" : ""}
                    </td>
                    <td className={cn(td, "tabular-nums")}>{s.durationS.toFixed(2)} s</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </details>
    </div>
  )
}

interface HeadlineOfInput {
  report: CheckReportView | null
  waiting: boolean
  status: string
}

/** The run's one-line headline: the tests' summary, else that they run, else its status. */
function headlineOf({ report, waiting, status }: HeadlineOfInput): string {
  if (report) return summaryLine(report.scenarios)

  return waiting ? "Running your tests…" : resultWords(status)
}

interface LineTextInput {
  line: TranscriptLine
  fromEngine: boolean
  nameOf: NameOf
}

/** A transcript line as shown: a bot reply, the engine's line in plain words, or the script's. */
function lineText({ line, fromEngine, nameOf }: LineTextInput): string {
  if (line.kind === "reply") return `Bot: ${line.text}`

  return fromEngine ? plainLine(line, nameOf) : line.text
}

/** The engineering table's header and body cells. */
const th = "px-3 py-1.5 font-semibold tracking-[0.04em] uppercase"
const td = "px-3 py-1.5 align-top text-text-secondary"

/** A link to a step on the canvas. */
const linkClass = "w-fit text-sm leading-sm font-medium text-primary hover:underline"

/**
 * One test's row of a run's report on its own: what was expected, the conversation with the
 * failing step highlighted, and the step on the canvas (a published version's Tests page).
 */
export function OneTestResult({
  result,
  context,
}: {
  result: ScenarioResult
  context?: ReportContext
}) {
  return (
    <ul className="builder-legacy m-0 list-none rounded-lg border border-border bg-surface p-0">
      <TestResult result={result} context={context} />
    </ul>
  )
}

function TestResult({
  result,
  context,
}: {
  result: ScenarioResult
  context: ReportContext | undefined
}) {
  const nameOf = context?.nameOf ?? ((path: string) => nodeName(path))
  const own = context?.scenarios.find((s) => asObject(s).id === result.id)
  const ownScript = asObject(own).script
  const script = Array.isArray(ownScript) ? ownScript : []
  const failures = result.failures.map(parseFailure)
  const failing = new Set(failures.flatMap((f) => (f.entryIndex === null ? [] : [f.entryIndex])))

  if (result.failureEntry !== null) failing.add(result.failureEntry)

  const lines: TranscriptLine[] = result.transcript ?? scriptTranscript(script, nameOf)
  // Where it stopped: the engine's `failure_node`, else read from the failed check.
  const step =
    result.failureNode ??
    failures.map((f) => failureStep(f, script)).find((p): p is string => p !== null) ??
    null
  // Our sentence names steps and endings; a failure we cannot read takes the engine's sentence.
  const sentences = failures.map((f, i) =>
    i === 0 && f.check === null && result.failure ? result.failure : plainSentence(f, nameOf),
  )

  if (sentences.length === 0 && result.failure) sentences.push(result.failure)

  const link = step && context ? context.linkOf(step) : null
  const passed = result.status === "PASSED"

  return (
    <li
      className="check-result flex flex-col gap-2.5 border-b border-border px-3.5 py-3 last:border-b-0"
      data-testid="scenario-result"
      data-status={result.status}
    >
      <div className="flex items-center gap-2.5">
        <StatusBadge status={result.status} />
        <strong
          className={cn("text-base leading-5 text-text", passed ? "font-medium" : "font-semibold")}
        >
          {result.title || result.id}
        </strong>
      </div>
      {!passed && (
        <>
          {result.diagnosis && (
            <DiagnosisCard
              diagnosis={result.diagnosis}
              transcript={lines.map((line) =>
                lineText({ line, fromEngine: !!result.transcript, nameOf }),
              )}
              host={context?.diagnosisHost?.({ scenarioId: result.id })}
              rerun
            />
          )}
          {!result.diagnosis && (
            <>
              <ul
                className="m-0 flex list-none flex-col gap-1 p-0 text-sm leading-sm text-text"
                data-testid="plain-failures"
              >
                {textKeys(sentences, (sentence) => sentence).map(([key, sentence]) => (
                  <li key={key}>{sentence}</li>
                ))}
                {result.modelBlocked && (
                  <li>The test needs the AI service, which is not set up on this server.</li>
                )}
              </ul>
              {link && step && (
                <Link to={link} className={linkClass} data-testid="failure-open-step">
                  Open ‘{nameOf(step)}’ on the canvas
                </Link>
              )}
              {lines.length > 0 && (
                <ol
                  className="m-0 flex list-none flex-col border-l-2 border-border p-0"
                  data-testid="test-transcript"
                >
                  {textKeys(lines, (line) => `${line.kind}:${line.text}`).map(([key, line]) => {
                    const isFailing =
                      line.entryIndex !== null &&
                      failing.has(line.entryIndex) &&
                      line.kind !== "reply"

                    return (
                      <li
                        key={key}
                        className={cn(
                          "py-[3px] pl-3 text-sm leading-sm",
                          line.kind === "reply" ? "text-text" : "text-text-secondary",
                          isFailing &&
                            "-ml-0.5 border-l-2 border-danger bg-danger-bg pr-2 font-medium text-danger-text",
                        )}
                        data-failing={
                          line.entryIndex !== null && failing.has(line.entryIndex)
                            ? "true"
                            : undefined
                        }
                      >
                        {lineText({ line, fromEngine: !!result.transcript, nameOf })}
                      </li>
                    )
                  })}
                </ol>
              )}
            </>
          )}
        </>
      )}
    </li>
  )
}

/** A run's or a test's status as a badge; a run still going spins. */
export function StatusBadge({ status }: { status: string }) {
  return (
    <Badge variant={lookup(STATUS_TONE, status) ?? "neutral"} data-code={status}>
      {status === "RUNNING" || status === "PENDING" ? (
        <CircleNotchIcon aria-hidden="true" className="animate-spin" />
      ) : null}
      {resultWords(status)}
    </Badge>
  )
}

const STATUS_TONE = {
  PASSED: "success",
  FAILED: "danger",
  ERROR: "warning",
  RUNNING: "brand",
  PENDING: "brand",
  DEFERRED: "neutral",
} satisfies Record<string, "success" | "danger" | "warning" | "brand" | "neutral">
