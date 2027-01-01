import { CaretRightIcon } from "@phosphor-icons/react"
import { useState } from "react"
import { Link } from "react-router-dom"

import { humanize, nodeName } from "@/entities/flow"
import type { Diagnosis, Fix } from "@/shared/api/builder/diagnosis"
import { cn } from "@/shared/lib/cn"
import { defined } from "@/shared/lib/defined"
import { textKeys } from "@/shared/lib/text-keys"
import { Badge } from "@/shared/ui/badge"
import { Button, buttonVariants } from "@/shared/ui/button"

import "./diagnosis.css"
import {
  blameLabel,
  categoryLabel,
  checkLabel,
  copyDiagnosisDetails,
  entryLabel,
  fixLabel,
  isNoReply,
  routeTimeline,
  type RouteItem,
} from "../model/diagnosis/diagnosis"
import { diagnosisSavedMessage, focusDiagnosisConfirmation } from "../model/diagnosis/feedback"
import { eyebrow, foldSummary, hint } from "./look"

/** What a diagnosis is about: a saved test, a suggested one or an explored path. */
export interface DiagnosisSubject {
  scenarioId?: string
  suggestionId?: string
  pathId?: string
}

/** What the page hosting a diagnosis card offers it: names, canvas links and actions. */
export interface DiagnosisHost {
  nameOf: (node: string) => string
  canvasLink: (diagnosis: Diagnosis, fix?: Fix) => string | null
  editTest?: (fix: Fix) => void
  updateExpectation?: (fix: Fix) => Promise<unknown>
  expectationDisabled?: (fix: Fix) => string | null
  editCustomer?: (fix: Fix) => void
  rerun?: () => Promise<unknown>
  dismiss?: () => Promise<unknown>
  rerunLabel?: string
  disabledReason?: string
}

/** `Entry 2 (expect): …` → `…`: the card says where on its own line. */
const withoutLocation = (value: string) => value.replace(/^Entry \d+ \([^)]*\):\s*/i, "")
/** Whether two sentences say the same, ignoring case, edge spaces and closing punctuation. */
const same = (a: string, b: string) =>
  a
    .trim()
    .toLowerCase()
    .replace(/[.!]+$/, "") ===
  b
    .trim()
    .toLowerCase()
    .replace(/[.!]+$/, "")

/** Why a test or a path did not pass, the route it took, and what the author can do next. */
export function DiagnosisCard({
  diagnosis,
  host,
  rerun = false,
  transcript,
}: {
  diagnosis: Diagnosis
  host?: DiagnosisHost
  rerun?: boolean
  transcript?: readonly string[]
}) {
  const [message, setMessage] = useState<{ text: string; failed: boolean } | null>(null)
  const [busy, setBusy] = useState(false)
  const [expanded, setExpanded] = useState(false)

  const nameOf = host?.nameOf ?? nodeName
  const timeline = routeTimeline({ route: diagnosis.route })
  const link = host?.canvasLink(diagnosis)
  const step = diagnosis.step
  const category = categoryLabel(diagnosis.category)
  const headline = withoutLocation(diagnosis.headline)
  const why = withoutLocation(diagnosis.why)
  const neverRan = !diagnosis.route?.taken.length
  const divergentItem = timeline.items.findIndex(
    (item) => item.state === "diverged" || item.state === "taken-off-plan",
  )
  const point = problemAt({
    neverRan,
    plannedAt: diagnosis.route?.diverged_at ?? null,
    divergentItem,
    divergedAt: timeline.divergedAt,
  })
  const start = Math.min(Math.max(0, (point ?? 0) - 3), Math.max(0, timeline.items.length - 8))
  const route = textKeys(timeline.items, (item) => `${item.edge}:${item.state}`)
  const visible = expanded ? route : route.slice(start, start + 8)
  const tail = transcript ?? diagnosis.evidence.transcript_tail

  const act = async (action: () => unknown, success: string) => {
    setBusy(true)
    setMessage(null)

    try {
      await action()
      setMessage({ text: success, failed: false })
    } catch {
      setMessage({
        text: "This action could not finish. Check the error below or try again.",
        failed: true,
      })
    } finally {
      setBusy(false)
    }
  }

  return (
    <section
      className="diagnosis-card flex flex-col gap-4 rounded-lg border border-border bg-surface px-[18px] py-4 font-sans text-sm leading-sm [overflow-wrap:anywhere] text-text"
      aria-label="Why this did not pass"
      data-category={diagnosis.category}
    >
      <div className="flex flex-col gap-1.5">
        <div className="flex flex-wrap items-center gap-2.5">
          <h4 className="m-0 text-[15px] leading-5 font-semibold text-text">{category}</h4>
          <Badge variant="warning" className="diagnosis-blame" data-code={diagnosis.blame}>
            {blameLabel(diagnosis.blame)}
          </Badge>
        </div>
        {!same(headline, category) && (
          <p className="m-0 text-sm leading-sm">
            <strong className="font-semibold text-text">{headline}</strong>
          </p>
        )}
        {!same(why, headline) && !same(why, category) && (
          <p className="m-0 text-sm leading-sm text-text-secondary">{why}</p>
        )}
        {step && (
          <p className="m-0 text-sm leading-sm text-text-tertiary">
            {whereText(step)}
            {(step.node_label || step.node) &&
              `${step.index !== null || step.entry_kind === "assert" ? " ·" : ""} card ‘${step.node_label || nameOf(defined(step.node, "step.node"))}’`}
          </p>
        )}
      </div>
      {timeline.items.length > 0 && (
        <div className="flex flex-col gap-2" aria-label="Planned and taken route">
          <h5 className={eyebrow}>{neverRan ? "Planned route" : "Planned and taken route"}</h5>
          {!expanded && timeline.items.length > 8 && (
            <p className={hint}>
              Showing {start + 1}–{start + visible.length} of {timeline.items.length} route edges
              {point !== null ? " around the problem" : ""}.
            </p>
          )}
          <ol
            className="m-0 flex list-none flex-col overflow-hidden rounded-md border border-border p-0"
            start={expanded ? 1 : start + 1}
          >
            {visible.map(([key, item], i) => {
              const atProblem = point === i + (expanded ? 0 : start)

              return (
                <li
                  key={key}
                  data-state={item.state}
                  className={cn(
                    "flex items-baseline gap-2.5 border-t border-l-[3px] border-t-border border-l-transparent px-3 py-1.5 text-sm leading-5 first:border-t-0",
                    ROUTE_LOOK[routeLook({ neverRan, atProblem, state: item.state })],
                  )}
                >
                  <span className="w-4 shrink-0 font-semibold" aria-hidden="true">
                    {routeMark({ neverRan, atProblem, state: item.state })}
                  </span>
                  <span className="sr-only">
                    {routeMarkLabel({ neverRan, atProblem, state: item.state })}
                  </span>{" "}
                  {item.from ? nameOf(item.from) : "Unknown card"} →{" "}
                  {item.to ? nameOf(item.to) : "Unknown card"}
                  {item.label && ` · ${item.label}`}
                </li>
              )
            })}
          </ol>
          {timeline.items.length > 8 && (
            <Button
              variant="link"
              size="sm"
              className="w-fit"
              aria-expanded={expanded}
              onClick={() => setExpanded(!expanded)}
            >
              {expanded ? "Show less" : `Show all ${timeline.items.length}`}
            </Button>
          )}
        </div>
      )}
      {diagnosis.evidence.checks.length > 0 && (
        <div className="overflow-x-auto rounded-md border border-border">
          <table className="w-full border-collapse text-left text-sm leading-5">
            <caption className="sr-only">Expected and actual results</caption>
            <thead className="bg-subtle">
              <tr>
                <th scope="col" className={cn(eyebrow, "w-[180px] px-3 py-[7px] text-[11px]")}>
                  Check
                </th>
                <th scope="col" className={cn(eyebrow, "px-3 py-[7px] text-[11px]")}>
                  Expected
                </th>
                <th scope="col" className={cn(eyebrow, "px-3 py-[7px] text-[11px]")}>
                  Actual
                </th>
              </tr>
            </thead>
            <tbody>
              {textKeys(diagnosis.evidence.checks, (check) => check.check).map(([key, check]) => (
                <tr key={key} className="border-t border-border">
                  <th
                    scope="row"
                    className="px-3 py-[7px] align-top font-regular text-text-secondary"
                  >
                    {checkLabel(check.check)}
                  </th>
                  <td className="px-3 py-[7px] align-top text-text">
                    {typeof check.expected === "string"
                      ? humanize(check.expected)
                      : JSON.stringify(check.expected)}
                  </td>
                  <td className="px-3 py-[7px] align-top font-medium text-danger-text">
                    {actualText(check)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="flex flex-col gap-2">
        <h5 className={eyebrow}>What you can do</h5>
        <ol className="m-0 flex list-none flex-col gap-2 p-0 [counter-reset:fix]">
          {textKeys(diagnosis.fixes, (fix) => `${fix.action}:${fix.title}`).map(([key, fix], i) => {
            const canvas = host?.canvasLink(diagnosis, fix)

            if (fix.action === "EDIT_WORKFLOW" && !canvas) return null

            const disabled =
              host?.expectationDisabled?.(fix) ??
              (!host?.updateExpectation ? "Open the saved test to update its expectation." : null)
            let control

            switch (fix.action) {
              case "EDIT_WORKFLOW":
                control = canvas ? (
                  <Link
                    to={canvas}
                    className={cn(buttonVariants({ variant: "outline", size: "sm" }), "w-fit")}
                  >
                    Edit workflow on canvas
                  </Link>
                ) : (
                  <span>Open the workflow editor to review this card.</span>
                )
                break
              case "EDIT_TEST":
                control = host?.editTest ? (
                  <Button
                    variant="outline"
                    size="sm"
                    className="w-fit"
                    onClick={() => defined(host.editTest, "host.editTest")(fix)}
                  >
                    Edit test
                    {fix.target.entry_index != null
                      ? ` at entry ${fix.target.entry_index + 1}`
                      : ""}
                  </Button>
                ) : (
                  <span>Open the test to edit its checks.</span>
                )
                break
              case "UPDATE_EXPECTATION":
                control = (
                  <>
                    <Button
                      variant="outline"
                      size="sm"
                      className="w-fit"
                      disabled={busy || !!disabled || !!host?.disabledReason}
                      title={disabled ?? host?.disabledReason}
                      onClick={() =>
                        void act(
                          () =>
                            defined(
                              defined(host, "host").updateExpectation,
                              "host.updateExpectation",
                            )(fix),
                          diagnosisSavedMessage(fix.target.remove_check === true),
                        )
                      }
                    >
                      {fix.target.remove_check === true
                        ? "Remove this check"
                        : fixLabel(fix.action)}
                    </Button>
                    {(disabled || host?.disabledReason) && (
                      <p className={hint}>{disabled || host?.disabledReason}</p>
                    )}
                  </>
                )
                break
              case "EDIT_TEST_DATA":
              case "CREATE_TEST_DATA":
                control = host?.editCustomer ? (
                  <Button
                    variant="outline"
                    size="sm"
                    className="w-fit"
                    onClick={() => defined(host.editCustomer, "host.editCustomer")(fix)}
                  >
                    {fixLabel(fix.action)}
                  </Button>
                ) : (
                  <span>Open Test customers to prepare the data.</span>
                )
                break
              case "CONFIGURE":
                control = (
                  <p className="m-0 text-sm leading-sm text-text-secondary">
                    Ask your administrator to check{" "}
                    {fix.target.setting ? (
                      <strong>{humanize(fix.target.setting)}</strong>
                    ) : (
                      "the test runner setup"
                    )}
                    . {fix.detail}
                  </p>
                )
                break
              case "REPORT_BUG":
                control = (
                  <Button
                    variant="outline"
                    size="sm"
                    className="w-fit"
                    disabled={busy}
                    onClick={() =>
                      void act(
                        () =>
                          navigator.clipboard.writeText(
                            `Engine problem\n${copyDiagnosisDetails(diagnosis)}`,
                          ),
                        "Bug report copied.",
                      )
                    }
                  >
                    Copy bug report
                  </Button>
                )
                break
              case "RERUN":
                control = host?.rerun ? (
                  <Button
                    variant="outline"
                    size="sm"
                    className="w-fit"
                    disabled={busy || !!host.disabledReason}
                    title={host.disabledReason}
                    onClick={() =>
                      void act(defined(host.rerun, "host.rerun"), "Test run requested.")
                    }
                  >
                    {host.rerunLabel ?? "Run all tests again"}
                  </Button>
                ) : (
                  <span>Open Tests to run the checks again.</span>
                )
                break
            }

            return (
              <li
                key={key}
                className="relative flex flex-col items-start gap-1.5 rounded-md border border-border py-2.5 pr-3 pl-11 text-sm leading-5 text-text-secondary [counter-increment:fix] before:absolute before:top-2.5 before:left-3 before:flex before:size-5 before:items-center before:justify-center before:rounded-full before:bg-subtle before:text-xs before:font-semibold before:text-text-secondary before:content-[counter(fix)]"
              >
                <strong className="font-semibold text-text">
                  {fix.title || fixLabel(fix.action)}
                </strong>
                {fix.action !== "CONFIGURE" && <p className="m-0">{fix.detail}</p>}
                {control}
                {diagnosis.category === "DATA_CHANGES_MID_RUN" &&
                  fix.action === "CREATE_TEST_DATA" &&
                  fix.target.entry_index == null &&
                  !diagnosis.fixes.some((f) => f.action === "EDIT_TEST") &&
                  host?.editTest && (
                    <Button
                      variant="outline"
                      size="sm"
                      className="w-fit"
                      onClick={() => defined(host.editTest, "host.editTest")(fix)}
                    >
                      Edit test
                    </Button>
                  )}
                {fix.action !== "EDIT_TEST" &&
                  !diagnosis.fixes.some((f) => f.action === "EDIT_TEST") &&
                  Object.hasOwn(fix.target, "entry_index") &&
                  !diagnosis.fixes
                    .slice(0, i)
                    .some(
                      (prior) =>
                        Object.hasOwn(prior.target, "entry_index") &&
                        prior.target.entry_index === fix.target.entry_index,
                    ) &&
                  host?.editTest && (
                    <Button
                      variant="outline"
                      size="sm"
                      className="w-fit"
                      onClick={() => defined(host.editTest, "host.editTest")(fix)}
                    >
                      Edit test at{" "}
                      {fix.target.entry_index == null
                        ? "final checks"
                        : `entry ${fix.target.entry_index + 1}`}
                    </Button>
                  )}
              </li>
            )
          })}
        </ol>
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-border pt-3">
        {link && !diagnosis.fixes.some((f) => f.action === "EDIT_WORKFLOW") && (
          <Link to={link} className={cn(buttonVariants({ variant: "outline", size: "sm" }))}>
            Show on canvas
          </Link>
        )}
        {diagnosis.category === "CONTRADICTORY_CONDITIONS" && host?.dismiss && (
          <Button
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() => void act(defined(host.dismiss, "host.dismiss"), "Route ignored.")}
          >
            Ignore this route
          </Button>
        )}
        {rerun && host?.rerun && !diagnosis.fixes.some((fix) => fix.action === "RERUN") && (
          <Button
            variant="outline"
            size="sm"
            disabled={busy || !!host.disabledReason}
            title={host.disabledReason}
            onClick={() => void act(defined(host.rerun, "host.rerun"), "Test run requested.")}
          >
            {host.rerunLabel ?? "Run all tests again"}
          </Button>
        )}
        <Button
          variant="ghost"
          size="sm"
          disabled={busy}
          onClick={() =>
            void act(
              () => navigator.clipboard.writeText(copyDiagnosisDetails(diagnosis)),
              "Details copied.",
            )
          }
        >
          Copy details
        </Button>
      </div>
      {message && (
        <output
          className={cn(
            "m-0 -mt-2 block text-sm leading-[18px]",
            message.failed ? "text-danger-text" : "text-success-text",
          )}
          tabIndex={-1}
          ref={
            message.text === diagnosisSavedMessage(false) ||
            message.text === diagnosisSavedMessage(true)
              ? focusDiagnosisConfirmation
              : undefined
          }
        >
          {message.text}
        </output>
      )}
      <details className="group -mt-2">
        <summary className={foldSummary}>
          <CaretRightIcon aria-hidden="true" />
          What happened
        </summary>
        {tail.length ? (
          <ol className="m-0 mt-2 flex flex-col gap-1 pl-6 text-sm leading-sm text-text-secondary">
            {textKeys(tail, (line) => line).map(([key, line]) => (
              <li key={key}>{line}</li>
            ))}
          </ol>
        ) : (
          <p className={cn(hint, "mt-2")}>No conversation tail was recorded.</p>
        )}
      </details>
      <details className="group -mt-2">
        <summary className={foldSummary}>
          <CaretRightIcon aria-hidden="true" />
          Raw detail
        </summary>
        <pre className="m-0 mt-2 rounded-md bg-subtle p-3 font-mono text-xs leading-xs whitespace-pre-wrap text-text-secondary">
          {diagnosis.evidence.detail ||
            diagnosis.evidence.tool_error ||
            "No additional detail was recorded."}
        </pre>
      </details>
    </section>
  )
}

/** A route edge's rule and tone: as planned, different here, not taken, taken instead, planned. */
const ROUTE_LOOK = {
  ok: "border-l-success text-text [&>span]:text-success-text",
  diverged: "border-l-danger bg-danger-bg font-medium text-danger-text",
  "planned-not-taken": "border-l-gray-400 text-text-tertiary [border-left-style:dashed]",
  "taken-off-plan": "border-l-warning text-text [&>span]:text-warning-text",
  planned: "border-l-gray-300 text-text-secondary",
} satisfies Record<RouteLook, string>

/** How an edge of the route is drawn: its own state, or planned when the run never started. */
type RouteLook = RouteItem["state"] | "planned"

/** What each edge's mark says to a screen reader once the run took the route. */
const ROUTE_MARK_LABELS = {
  ok: "Taken as planned",
  diverged: "Different here",
  "planned-not-taken": "Not taken",
  "taken-off-plan": "Taken instead",
} satisfies Record<RouteItem["state"], string>

interface ProblemAtInput {
  neverRan: boolean
  plannedAt: number | null
  divergentItem: number
  divergedAt: number | null
}

/** Where the route went wrong: the planned stop when it never ran, else the first divergence. */
function problemAt({
  neverRan,
  plannedAt,
  divergentItem,
  divergedAt,
}: ProblemAtInput): number | null {
  if (neverRan) return plannedAt

  return divergentItem >= 0 ? divergentItem : divergedAt
}

interface RouteLookInput {
  neverRan: boolean
  atProblem: boolean
  state: RouteItem["state"]
}

function routeLook({ neverRan, atProblem, state }: RouteLookInput): RouteLook {
  if (!neverRan) return state

  return atProblem ? "diverged" : "planned"
}

interface RouteMarkLabelInput {
  neverRan: boolean
  atProblem: boolean
  state: RouteItem["state"]
}

function routeMarkLabel({ neverRan, atProblem, state }: RouteMarkLabelInput): string {
  if (!neverRan) return ROUTE_MARK_LABELS[state]

  return atProblem ? "Route blocked here" : "Planned edge"
}

interface RouteMarkInput {
  neverRan: boolean
  atProblem: boolean
  state: RouteItem["state"]
}

function routeMark({ neverRan, atProblem, state }: RouteMarkInput): string {
  if (atProblem) return "⚠"

  if (neverRan) return "○"

  return state === "ok" ? "✓" : "↳"
}

/** "Where: …": the script entry and its kind, the final checks, or nothing more. */
function whereText(step: NonNullable<Diagnosis["step"]>): string {
  if (step.index !== null)
    return `Where: entry ${step.index + 1} — ${step.entry_kind === "expect" ? "a check" : entryLabel(step.entry_kind).toLowerCase()}`

  return step.entry_kind === "assert" ? "Where: final checks" : "Where:"
}

/** A check's actual value as the table shows it. */
function actualText(check: Diagnosis["evidence"]["checks"][number]): string {
  if (isNoReply(check.check, check.actual)) return "No reply"

  const ended =
    check.actual === null ||
    (typeof check.actual === "string" && /^(none|null|ended|finished)$/i.test(check.actual))

  if (check.check.toLowerCase() === "cursor" && ended) return "Not at any card"

  return typeof check.actual === "string" ? humanize(check.actual) : JSON.stringify(check.actual)
}
