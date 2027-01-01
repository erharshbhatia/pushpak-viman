/**
 * A test chat's run as the canvas shows it: what each step of one workflow did, how often
 * the run came to it, where the run is now, and the values of every visit. Read from the
 * traversal report; the same marks feed the quick view beside the chat and the full canvas.
 *
 * - A workflow's own visits are those made in its graph; the visits inside a reused flow belong
 *   to the SUBGRAPH step that entered it (`insideVisits`).
 * - `until` replays the run: only the visits up to it are counted, and the last one is "now".
 *
 * Pure; engine-generic.
 */
import type { PreviewTraversal } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import { childAt, isObject } from "@/shared/lib/guards"

/** One visit of a test chat's run. */
export type RunVisit = PreviewTraversal["visits"][number]
/** One tool call of a run. */
type RunTool = PreviewTraversal["tool_calls"][number]
/** One decision of a run. */
type RunDecision = PreviewTraversal["decisions"][number]
/** One model call of a run. */
type RunModelCall = PreviewTraversal["model_calls"][number]

/** `inside`: a SUBGRAPH step whose reused flow is still running. */
type RunState = "done" | "asked" | "waiting" | "inside" | "failed"

/** What one step did in a run. */
export interface RunMark {
  state: RunState
  /** How many times the run came to the step (a question answered in place counts once). */
  count: number
  /** Where the run is now (paused, stopped, or the replayed step). */
  now: boolean
  /** Its visits, in order. */
  seqs: readonly number[]
}

/** A run as the canvas shows it. */
export interface RunView {
  report: PreviewTraversal
  /** The visits of the workflow on the canvas. */
  own: readonly RunVisit[]
  /** Replay up to this visit; null shows the whole run. */
  until: number | null
}

const ENDED = new Set(["COMPLETED", "FAILED", "CANCELLED"])

export function isRunning(report: PreviewTraversal): boolean {
  return !ENDED.has(report.traversal.status)
}

const graphId = (ref: string) => ref.split("@")[0]

/** The report's visits of one workflow (`restart_instance@3`), in order. */
export function ownVisits(report: PreviewTraversal, graphRef: string): RunVisit[] {
  const own = report.visits
    .filter((v) => graphId(v.graph) === graphId(graphRef))
    .toSorted((a, b) => a.seq - b.seq)
  // A flow that reuses itself deeper down shows its outermost run.
  const depth = Math.min(...own.map((v) => v.depth))

  return own.filter((v) => v.depth === depth)
}

/** The visits made directly inside the reused flow a step entered (every time it entered it). */
export function insideVisits(
  report: PreviewTraversal,
  host: { nodeId: string; depth: number },
): RunVisit[] {
  const out: RunVisit[] = []
  // The step each frame was entered from, by depth.
  const at = new Map<number, string>()

  for (const visit of report.visits.toSorted((a, b) => a.seq - b.seq)) {
    if (visit.depth === host.depth + 1 && at.get(host.depth) === host.nodeId) out.push(visit)

    at.set(visit.depth, visit.node_id)
  }

  return out
}

function stateOf(visit: RunVisit): RunState {
  if (visit.status === "FAILED") return "failed"

  if (visit.status === "YIELDED") return "asked"

  if (visit.status === "WAITING") return "waiting"

  if (visit.node_type === "SUBGRAPH" && !visit.edge_label) return "inside"

  return "done"
}

/** The visits up to `until` (every visit when null). */
export function upTo(visits: readonly RunVisit[], until: number | null): RunVisit[] {
  return until === null ? [...visits] : visits.filter((v) => v.seq <= until)
}

/** What each step did. `running`: the last visit is where the run is now. */
function runMarks(visits: readonly RunVisit[], running: boolean): Map<string, RunMark> {
  const marks = new Map<string, RunMark>()
  let before: RunVisit | null = null

  for (const visit of visits) {
    const known = marks.get(visit.node_id)
    // Visited again without leaving (an answer, a wake, a reused flow that came back): one arrival.
    const stayed = before !== null && before.node_id === visit.node_id && !before.edge_label

    marks.set(visit.node_id, {
      state: stateOf(visit),
      count: (known?.count ?? 0) + (known && stayed ? 0 : 1),
      now: false,
      seqs: [...(known?.seqs ?? []), visit.seq],
    })
    before = visit
  }

  if (before !== null && running) {
    const mark = defined(marks.get(before.node_id), "marks.get(before.node_id)")

    marks.set(before.node_id, { ...mark, now: true })
  }

  return marks
}

/** The marks of a shown run; a step the run failed at is "now" as well. */
export function marksOf(run: RunView): Map<string, RunMark> {
  const visits = upTo(run.own, run.until)
  const stopped = visits.at(-1)?.status === "FAILED"

  return runMarks(visits, run.until !== null || stopped || isRunning(run.report))
}

/** The marks inside a reused flow: it holds "now" only while the run is in it. */
export function insideMarks(run: RunView, inside: readonly RunVisit[]): Map<string, RunMark> {
  const visits = upTo(inside, run.until)
  const all = upTo(run.report.visits, run.until).toSorted((a, b) => a.seq - b.seq)
  const last = all.at(-1)
  const here = visits.at(-1)
  // Still in it: nothing since its last visit was outside (a shallower frame).
  const open = here !== undefined && !all.some((v) => v.seq > here.seq && v.depth < here.depth)

  return runMarks(
    visits,
    open && (run.until !== null || isRunning(run.report) || last?.status === "FAILED"),
  )
}

export const RUN_WORDS = {
  done: "done",
  asked: "asked the customer",
  waiting: "waiting",
  inside: "running its steps",
  failed: "failed",
} satisfies Record<RunState, string>

/** A mark in words, for its badge and the strip ("done", "waiting ×2"). */
export function markWords(mark: RunMark): string {
  return `${RUN_WORDS[mark.state]}${mark.count > 1 ? ` ×${mark.count}` : ""}`
}

/** Everything one visit did: its tool calls, decisions, model calls and time. */
interface VisitDetails {
  visit: RunVisit
  tools: RunTool[]
  decisions: RunDecision[]
  models: RunModelCall[]
  /** Milliseconds the visit took. */
  took: number
}

/** The details of visit `seq`, or null when the run has no such visit. */
export function visitDetails(report: PreviewTraversal, seq: number): VisitDetails | null {
  const visit = report.visits.find((v) => v.seq === seq)

  if (!visit) return null

  return {
    visit,
    tools: report.tool_calls.filter((c) => c.visit_seq === seq),
    decisions: report.decisions.filter((d) => d.visit_seq === seq),
    models: report.model_calls.filter((m) => m.visit_seq === seq),
    took: Math.max(0, new Date(visit.ended_at).getTime() - new Date(visit.started_at).getTime()),
  }
}

/** One value a visit wrote, with its value before. */
interface Change {
  name: string
  before: unknown
  after: unknown
}

/** `ctx.usage.amount` → `usage.amount`. */
const slotName = (path: string) => path.replace(/^ctx\./, "")

function valueAt(values: unknown, path: string): unknown {
  let at = values

  for (const key of path.split(".")) at = childAt(at, key)

  return at
}

/** What the visit changed, each with its value before. */
export function changesOf(visit: RunVisit): Change[] {
  return Object.entries(visit.writes ?? {}).map(([path, after]) => {
    const name = slotName(path)

    return { name, before: valueAt(visit.input, name), after }
  })
}

/** A value the engine cut for size (`application/visit_values.py`). */
export function cutValue(value: unknown): { size: number; start: string } | null {
  if (!isObject(value)) return null

  const { cut, size, start } = value

  return cut === true && typeof size === "number" && typeof start === "string"
    ? { size, start }
    : null
}

const HINT = 34

function hintText(name: string | null, value: unknown): string | null {
  if (value === null || typeof value === "object" || value === undefined || value === "")
    return null

  const own = typeof value === "string" ? value : JSON.stringify(value)
  const text = name ? `${name}: ${own}` : own

  return text.length > HINT ? `${text.slice(0, HINT - 1)}…` : text
}

/** One value that says what a step came to: the first plain one it wrote, else its plain result. */
export function keyValue(visit: RunVisit): string | null {
  for (const { name, after } of changesOf(visit)) {
    const own = hintText(name, after)

    if (own) return own

    if (after !== null && typeof after === "object" && !Array.isArray(after) && !cutValue(after))
      for (const [key, value] of Object.entries(after)) {
        const inner = hintText(`${name}.${key}`, value)

        if (inner) return inner
      }
  }

  return hintText(null, visit.output)
}
