/**
 * The "Go live" tab: one plain checklist — works in tests,
 * no problems, what changes — a short "what changed" note, and one action with a confirmation:
 * - a root workflow goes live (publish and activate, never by default: the confirmation is the
 *   explicit choice), or is saved as a ready version that is not live;
 * - a subgraph is made available to other workflows (publish; a subgraph has no active version).
 * There is no environment target here: the engine's own environment applies (promotion between
 * environments is an operator's task). The server is the authority on the gate: refusals are
 * explained (`RefusalView`) and the checklist only says what this page saw.
 *
 * After it, the workflow's page opens on its versions (Live / Previous / Draft) with "Undo
 * go-live" one click away, so the editor never shows a draft bar for a draft that is gone.
 */
import { CaretRightIcon } from "@phosphor-icons/react"
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useMemo, useState } from "react"
import { Link, useNavigate } from "react-router-dom"

import {
  countNodes,
  diffDocuments,
  anchorFindings,
  rootCanvasNode,
  graphTitleFor as graphTitle,
  nodeNameIn,
  plainDiagnostic,
  useSpecNodeNames,
} from "@/entities/flow"
import { usePublish } from "@/entities/release"
import {
  card,
  foldSummary,
  hint,
  note as noteLook,
  readReport,
  summarizeReport,
  useFollowedCheck,
  useRequestCheck,
} from "@/features/check-run"
import { CheckRunView } from "@/features/check-run"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import { useDraftSaveSeam } from "@/pages/draft/model/draft-session"
import { useFindingWords } from "@/pages/draft/model/editors/use-finding-words"
import { editorFieldsOf } from "@/pages/draft/ui/editors/registry"
import { useApi } from "@/shared/api/builder/api-context"
import type { Coverage, Diagnostic, DraftWithEtag } from "@/shared/api/builder/dto"
import { queryKeys, useCoverage, useGraphs, versionQuery } from "@/shared/api/builder/queries"
import { routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import type { JsonObject } from "@/shared/lib/json"
import { textKeys } from "@/shared/lib/text-keys"
import { Button } from "@/shared/ui/button"

import "@/pages/draft/ui/words/plain.css"

import { validationQuery } from "../../api/draft-queries"
import {
  changesText,
  namedChanges,
  problemsItem,
  testsItem,
  type ChecklistItem,
  type ItemState,
} from "../../model/go-live"
import { useDiagnosisHost } from "../../model/tests/use-diagnosis-host"
import { DiagnosisFeedback } from "../tests/DiagnosisFeedback"
import { GoLiveForm } from "./GoLiveForm"
import { RefusalView } from "./RefusalView"

/** What the graph page shows after a go-live (router state). */
export interface JustPublished {
  version: number
  live: boolean
}

/**
 * The "Go live" checklist, a note on what changed, and the go-live buttons with their
 * confirmation.
 */
export function PublishPanel({ graphId, draft }: { graphId: string; draft: DraftWithEtag }) {
  const api = useApi()
  const client = useQueryClient()
  const navigate = useNavigate()
  const { revision, kind, spec } = draft.draft
  const names = useSpecNodeNames(spec)
  const validation = useQuery(validationQuery({ api, graphId, revision }))
  const check = useFollowedCheck({ graphId, draft }).run.data
  const diagnosis = useDiagnosisHost({ graphId, draft })
  const exploration = useFollowedCheck({ graphId, draft, paused: false, kind: "EXPLORE" }).run.data
  const coverage = useCoverage(graphId, draft.draft.revision)
  const requestCheck = useRequestCheck(graphId, draft)
  const publish = usePublish(graphId)
  const graphs = useGraphs()
  const seam = useDraftSaveSeam(graphId)
  const [saving, setSaving] = useState(false)
  const graph = graphs.data?.find((g) => g.graph_id === graphId)

  // "What changes": against the live version (a root), else the newest version.
  const compareTo = graph ? (graph.active ?? graph.versions.at(-1)?.version ?? null) : null
  const before = useQuery({
    ...versionQuery({ api, graphId, version: compareTo ?? 0 }),
    enabled: compareTo !== null,
    staleTime: Infinity,
  })
  const beforeSpec = before.data?.spec
  const changes = useMemo(() => {
    if (compareTo === null) return null

    return beforeSpec ? diffOf({ before: beforeSpec, after: spec }) : undefined
  }, [compareTo, beforeSpec, spec])

  const gateReport = readReport(check?.report)
  const gateSummary =
    check && (gateReport || check.status === "FAILED" || check.status === "ERROR")
      ? summarizeReport(gateReport, check.status)
      : null
  const findings =
    readReport(exploration?.report)?.findings?.reduce(
      (sum, group) => sum + group.items.length,
      0,
    ) ?? 0
  const isRoot = kind === "ROOT"
  const title = graphTitle(graphs.data ?? [], graphId)
  const unsaved = seam?.dirty ?? false
  const errors = validation.data?.diagnostics.filter((d) => d.severity === "error") ?? []
  const tests = testsItem({ saved: draft.draft.scenarios, run: check, revision })
  const problems = problemsItem(validation.isPending || validation.isError ? null : errors.length)

  const goLive = (live: boolean, note: string) =>
    publish.mutate(
      { revision, activate: isRoot && live, env: null, note },
      {
        onSuccess: (published) => {
          const state: JustPublished = { version: published.version, live: published.activated }

          void navigate(routes.graph(graphId), { state: { justPublished: state } })
          // The draft is gone on the server: forget it once the editor has been left.
          window.setTimeout(() => {
            client.setQueryData(queryKeys.draft(graphId), null)
            void client.invalidateQueries({ queryKey: queryKeys.drafts })
          }, 0)
        },
      },
    )

  return (
    <div className="publish-page font-sans text-sm leading-sm text-text [--wb-font-family:var(--font-sans)]">
      <div className="flex max-w-[1120px] flex-col gap-4 px-7 pt-5 pb-10">
        <div className={cn(card, "px-5 py-5")}>
          <h1 className="m-0 flex items-center gap-2 text-lg leading-lg font-semibold tracking-snug text-text">
            {isRoot ? "Go live" : "Make available to other workflows"}{" "}
            <HelpLink
              to={helpRef.topic({ topic: TOPICS.tasks, anchor: "golive" })}
              label="going live"
              testId="help-publish"
            />
          </h1>
        </div>
        <section className={cn(card, "flex flex-col gap-4 px-5 py-4")} aria-label="Gate">
          <DiagnosisFeedback feedback={diagnosis.feedback} />
          {gateSummary && (
            <p className="m-0 flex flex-wrap items-center gap-x-2 text-sm leading-sm font-medium text-text">
              {gateSummary.sentence}{" "}
              <Link className={linkClass} to={`${routes.draft(graphId, "scenarios")}?report=gate`}>
                Open the test report
              </Link>
            </p>
          )}
          {check && check.status !== "PASSED" && (
            <details className="group flex flex-col">
              <summary className={foldSummary}>
                <CaretRightIcon aria-hidden="true" />
                Why the gate tests did not pass
              </summary>
              <div className="mt-3">
                <CheckRunView
                  run={check}
                  context={{
                    diagnosisContext: { spec },
                    scenarios: draft.draft.scenarios,
                    nameOf: (node) => names.get(node) ?? nodeNameIn(spec, node),
                    linkOf: (node) =>
                      `${routes.draft(graphId)}?focus=${encodeURIComponent(rootCanvasNode(node, spec))}`,
                    diagnosisHost: diagnosis.host,
                  }}
                />
              </div>
            </details>
          )}
          <p className={hint}>
            For information only: {coverageLine(coverage.data)} · {findings} open findings in the
            latest exploration run. This does not block publishing.
          </p>
          {!isRoot && (
            <p className={noteLook.brand} data-testid="publish-subgraph-note">
              A subgraph is never live by itself: other workflows use it. Making a version available
              lets them choose it; each keeps the version it uses until it is changed.
            </p>
          )}
          <ul
            className="m-0 flex list-none flex-col overflow-hidden rounded-lg border border-border p-0"
            data-testid="publish-gate"
          >
            <Item item={tests} testId="gate-tests">
              {tests.action === "run-tests" && (
                <Button
                  variant="outline"
                  size="sm"
                  disabled={requestCheck.isPending || unsaved}
                  title={unsaved ? "Save your changes first" : undefined}
                  onClick={() => requestCheck.mutate()}
                >
                  Run the tests now
                </Button>
              )}
              {tests.action === "see-results" && (
                <Link className={linkClass} to={routes.draft(graphId, "scenarios")}>
                  See the results
                </Link>
              )}
              {tests.action === "save-a-test" && (
                <Link className={linkClass} to={routes.chat({ kind: "draft", graphId })}>
                  Try it in a test chat
                </Link>
              )}
            </Item>
            <Item item={problems} testId="gate-problems">
              {errors.length > 0 && (
                <Link className={linkClass} to={routes.draft(graphId)}>
                  Open the canvas
                </Link>
              )}
            </Item>
            <li className={checkRow} data-ok="true" data-testid="gate-changes">
              <span className={cn(mark, "bg-subtle text-text-tertiary")}>•</span>
              <span className="flex-1">
                What changes:{" "}
                {changes === undefined
                  ? "comparing…"
                  : changesText({
                      counts: changes?.counts ?? null,
                      otherChanges: changes?.other ?? false,
                      named: changes?.named ?? [],
                    })}
                {compareTo !== null && (
                  <>
                    {" "}
                    <Link
                      className={linkClass}
                      to={routes.diff({ graphId, a: compareTo, b: "draft" })}
                    >
                      See the changes
                    </Link>
                  </>
                )}
              </span>
            </li>
          </ul>
          {requestCheck.isError && (
            <RefusalView error={requestCheck.error} title="The tests did not start" />
          )}
          {validation.isError && (
            <RefusalView error={validation.error} title="Could not look for problems" />
          )}
          <GateProblems graphId={graphId} spec={spec} errors={errors} names={names} />
          {unsaved && seam && (
            <p className={noteLook.warning} role="alert" data-testid="publish-unsaved">
              <span className="flex-1">
                You have unsaved changes; they are not part of what goes live.
              </span>{" "}
              <Button
                variant="outline"
                size="sm"
                disabled={saving}
                onClick={() => {
                  setSaving(true)
                  void seam.savePatch({}, draft).finally(() => setSaving(false))
                }}
              >
                {saving ? "Saving…" : "Save them"}
              </Button>
            </p>
          )}
          <GoLiveForm
            isRoot={isRoot}
            title={title}
            spec={spec}
            pending={publish.isPending}
            onGoLive={goLive}
          />
          {publish.isError && (
            <RefusalView error={publish.error} title={isRoot ? "Not live" : "Not made available"} />
          )}
          <details
            className="group text-xs leading-xs text-text-secondary"
            data-testid="publish-details"
          >
            <summary className={foldSummary}>
              <CaretRightIcon aria-hidden="true" />
              Engineering details
            </summary>
            <p className="m-0 mt-2">
              Publishes draft revision {revision}
              {validation.data?.candidate ? ` as ${validation.data.candidate}` : ""}, checked for
              the engine&apos;s own environment ({validation.data?.target ?? "…"}).
              {check && check.draft_revision === revision
                ? ` Check ${check.check_id}: ${check.status}.`
                : ""}
            </p>
          </details>
        </section>
      </div>
    </div>
  )
}

/** The gate's coverage words: how much of the graph the latest check run covered. */
function coverageLine(coverage: Coverage | undefined): string {
  if (!coverage) return "coverage not available"

  const percent = coverage.total_edges
    ? Math.round((100 * coverage.covered_edges) / coverage.total_edges)
    : 0

  return `${percent}% of ways covered from the latest check run`
}

/** A checklist row: its mark, what it says, then its action. */
const checkRow =
  "flex items-center gap-3 border-b border-border px-3.5 py-2.5 text-sm leading-sm last:border-b-0"

/** A row's round mark (✓ ✗ … •). */
const mark =
  "flex size-[18px] shrink-0 items-center justify-center rounded-full text-[11px] leading-none font-semibold"

/** A link to another page (results, the canvas, the changes). */
const linkClass = "shrink-0 text-sm leading-sm font-medium text-primary hover:underline"

/** How an item's mark looks: its tone and its glyph. */
interface MarkLook {
  className: string
  glyph: string
}

/** Each item's mark by its state. */
const MARK_LOOK = {
  ok: { className: "bg-success text-white", glyph: "✓" },
  checking: { className: "bg-subtle text-text-tertiary", glyph: "…" },
  todo: { className: "bg-danger text-white", glyph: "✗" },
} satisfies Record<ItemState, MarkLook>

function Item({
  item,
  testId,
  children,
}: {
  item: ChecklistItem
  testId: string
  children?: React.ReactNode
}) {
  return (
    <li
      className={checkRow}
      data-ok={item.state === "ok"}
      data-state={item.state}
      data-testid={testId}
    >
      <span className={cn(mark, MARK_LOOK[item.state].className)}>
        {MARK_LOOK[item.state].glyph}
      </span>
      <span className="flex-1">{item.text}</span>
      {children}
    </li>
  )
}

interface DiffOfInput {
  before: JsonObject
  after: JsonObject
}

function diffOf({ before, after }: DiffOfInput) {
  const diff = diffDocuments({ a: before, b: after })
  const other = diff.sections.some(
    (s) => !(s.section === "graph" && s.fields.every((f) => f.path === "version")),
  )

  return { counts: countNodes(diff), other, named: namedChanges({ diff, after }) }
}

/**
 * The problems that stop going live, in plain words, each with "Open this card". Codes and the raw
 * message sit under "Details for developers".
 */
function GateProblems({
  graphId,
  spec,
  errors,
  names,
}: {
  graphId: string
  spec: JsonObject
  errors: readonly Diagnostic[]
  names: ReadonlyMap<string, string>
}) {
  const words = useFindingWords(spec, editorFieldsOf)

  if (errors.length === 0) return null

  const findings = textKeys(
    anchorFindings(errors, spec),
    (d) => `${d.yaml_path}:${d.code}:${d.message}`,
  )

  return (
    <ul
      className="m-0 flex list-none flex-col gap-2 rounded-lg border border-danger-border bg-danger-bg p-3.5 text-sm leading-sm text-danger-text"
      data-testid="gate-problem-list"
    >
      {findings.map(([key, d]) => {
        const plain = plainDiagnostic({ d, source: null, names, words })

        return (
          <li key={key} className="flex flex-col gap-1" data-code={d.code}>
            {plain.node && (
              <strong>{names.get(plain.node) ?? nodeNameIn(spec, plain.node)}: </strong>
            )}
            {plain.sentence}{" "}
            {plain.node && (
              <Link
                className={linkClass}
                to={`${routes.draft(graphId)}?focus=${encodeURIComponent(plain.node)}`}
                data-testid="gate-problem-open"
              >
                Open this card
              </Link>
            )}
            <details className="group text-xs leading-xs text-text-secondary">
              <summary className={foldSummary}>
                <CaretRightIcon aria-hidden="true" />
                Details for developers
              </summary>
              <code className="font-mono">{d.code}</code> {plain.detail}{" "}
              <code className="font-mono">{d.yaml_path}</code>
            </details>
          </li>
        )
      })}
    </ul>
  )
}
