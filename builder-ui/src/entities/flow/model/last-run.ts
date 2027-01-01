/**
 * The last test-chat run of each workflow: the steps it visited, so the canvas can
 * show "The last test chat" as a path, and the report they came from, so it can show what
 * each step received and produced. The test chat records each traversal report it reads
 * (`pages/chat/ui/preview/ChatStatus.tsx`), and so does a canvas opened on a run
 * (`features/flow-canvas/model/use-linked-run.ts`); the draft canvas and the version viewer read
 * it. Kept for the page's life only: a run is not part of the workflow.
 */
import { create } from "zustand"

import type { PreviewTraversal } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"

import type { PathVisit } from "./path"

/** What a test chat targets, as far as naming its runs goes. */
interface RunTarget {
  kind: "draft" | "version"
  graph_id: string
  version?: number | null
}

/** The key a workflow's runs are kept under: its draft, or one version. */
export function runKey(target: RunTarget): string {
  return target.kind === "draft"
    ? `draft:${target.graph_id}`
    : `${target.graph_id}@${target.version ?? 0}`
}

/** The report a run's visits came from, and what the workflow ran as in it. */
interface RunReport {
  report: PreviewTraversal
  installedAs: string
}

interface LastRuns {
  runs: Readonly<Record<string, readonly PathVisit[]>>
  reports: Readonly<Record<string, RunReport>>
}

/** The last run of each workflow this session, kept for the canvas. */
export const useLastRuns = create<LastRuns>(() => ({ runs: {}, reports: {} }))

/** A visit as the traversal report has it, with the graph it ran in. */
interface ReportVisit extends PathVisit {
  graph: string
}

interface RecordReportInput {
  target: RunTarget
  installedAs: string
  report: PreviewTraversal
}

/** Keep a report's run: its visits of the workflow itself, and the report. */
export function recordReport({ target, installedAs, report }: RecordReportInput): void {
  const key = runKey(target)

  if (useLastRuns.getState().reports[key]?.report === report) return

  recordRun({ target, installedAs, visits: report.visits })
  useLastRuns.setState((s) => ({ reports: { ...s.reports, [key]: { report, installedAs } } }))
}

interface RecordRunInput {
  target: RunTarget
  installedAs: string
  visits: readonly ReportVisit[]
}

/** Keep the visits a run made in the workflow itself (`installedAs` is its ref in the run). */
export function recordRun({ target, installedAs, visits }: RecordRunInput): void {
  const own = visits.filter(
    (v) => v.graph === installedAs || flowIdOf(v.graph) === flowIdOf(installedAs),
  )

  if (own.length === 0) return

  const key = runKey(target)
  const before = useLastRuns.getState().runs[key]

  if (
    before &&
    before.length === own.length &&
    before.every((v, i) => sameVisit(v, defined(own[i], "own[i]")))
  )
    return

  useLastRuns.setState((s) => ({
    runs: {
      ...s.runs,
      [key]: own.map(({ seq, node_id, edge_label, to_node_id }) => ({
        seq,
        node_id,
        edge_label,
        to_node_id,
      })),
    },
  }))
}

/** `restart_instance@3` → `restart_instance`. */
function flowIdOf(ref: string): string | undefined {
  return ref.split("@")[0]
}

function sameVisit(a: PathVisit, b: PathVisit): boolean {
  return (
    a.seq === b.seq &&
    a.node_id === b.node_id &&
    a.edge_label === b.edge_label &&
    a.to_node_id === b.to_node_id
  )
}
