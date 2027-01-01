/** A test chat's run on the canvas: marks, reused flows, values, the link and the card's place. */
import { describe, expect, it } from "vitest"

import { NO_HIGHLIGHT, withPath } from "@/entities/flow/model/highlight"
import { recordReport, runKey, useLastRuns } from "@/entities/flow/model/last-run"
import { exitsOf, pathFromVisits, pathMarks } from "@/entities/flow/model/path"
import {
  changesOf,
  cutValue,
  insideMarks,
  insideVisits,
  isRunning,
  keyValue,
  marksOf,
  markWords,
  ownVisits,
  visitDetails,
  type RunVisit,
} from "@/entities/flow/model/run"
import { parseRunParam, runParam } from "@/features/flow-canvas/model/use-linked-run"
import { placeCard } from "@/features/flow-canvas/ui/RunCard"
import type { PreviewTraversal } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"

const visit = (seq: number, node_id: string, over: Partial<RunVisit> = {}): RunVisit => ({
  seq,
  depth: 0,
  graph: "restart@3",
  node_id,
  node_type: "SET",
  status: "COMPLETED",
  edge_label: "next",
  to_node_id: null,
  started_at: "2026-11-22T10:00:00Z",
  ended_at: "2026-11-22T10:00:00.084Z",
  messages_sent: 0,
  ...over,
})
const inner = (seq: number, node_id: string, over: Partial<RunVisit> = {}) =>
  visit(seq, node_id, { depth: 1, graph: "who@1", ...over })
const enter = (seq: number, node_id: string) =>
  visit(seq, node_id, { node_type: "SUBGRAPH", edge_label: null })

const report = (visits: RunVisit[], status = "AWAITING_INPUT", id = "t1"): PreviewTraversal => ({
  traversal: { id, graph: "restart@3", status, cursor: "", frames: [], outcome: null },
  visits,
  tool_calls: [],
  decisions: [],
  model_calls: [],
})
const view = (r: PreviewTraversal, until: number | null = null) => ({
  report: r,
  own: ownVisits(r, "restart@3"),
  until,
})

describe("what each step did", () => {
  it("counts an answer in place once, and each time the run comes back", () => {
    const r = report([
      visit(1, "ask", { status: "YIELDED", edge_label: null }),
      visit(2, "ask", { edge_label: "no" }),
      visit(3, "quote"),
      visit(4, "ask", { status: "YIELDED", edge_label: null }),
    ])
    const marks = marksOf(view(r))

    expect(marks.get("ask")).toEqual({ state: "asked", count: 2, now: true, seqs: [1, 2, 4] })
    expect(marks.get("quote")).toMatchObject({ state: "done", count: 1, now: false })
    expect(markWords(defined(marks.get("ask"), "run mark of ask"))).toBe("asked the customer ×2")
  })

  it("counts a step that leads straight back to itself each time", () => {
    const r = report([visit(1, "retry", { edge_label: "again" }), visit(2, "retry")])

    expect(marksOf(view(r)).get("retry")?.count).toBe(2)
  })

  it('has no "now" once the run ended, except where it failed', () => {
    expect(marksOf(view(report([visit(1, "a")], "COMPLETED"))).get("a")?.now).toBe(false)
    const failed = report([visit(1, "a", { status: "FAILED", edge_label: null })], "FAILED")

    expect(isRunning(failed)).toBe(false)
    expect(marksOf(view(failed)).get("a")).toMatchObject({ state: "failed", now: true })
  })

  it('replays up to a visit, with "now" on it', () => {
    const r = report([visit(1, "a"), visit(2, "b"), visit(3, "c")], "COMPLETED")
    const marks = marksOf(view(r, 2))

    expect([...marks.keys()]).toEqual(["a", "b"])
    expect(marks.get("b")?.now).toBe(true)
  })
})

describe("reused flows", () => {
  const r = report([
    enter(1, "identify"),
    inner(2, "lookup"),
    inner(3, "found"),
    visit(4, "identify", { node_type: "SUBGRAPH", edge_label: "OK" }),
    visit(5, "pay"),
    enter(6, "feedback"),
    inner(7, "ask", { graph: "rate@1", status: "YIELDED", edge_label: null }),
  ])

  it("belong to the step that entered them", () => {
    expect(ownVisits(r, "restart@3").map((v) => v.seq)).toEqual([1, 4, 5, 6])
    expect(insideVisits(r, { nodeId: "identify", depth: 0 }).map((v) => v.seq)).toEqual([2, 3])
    expect(insideVisits(r, { nodeId: "feedback", depth: 0 }).map((v) => v.seq)).toEqual([7])
    expect(insideVisits(r, { nodeId: "pay", depth: 0 })).toEqual([])
  })

  it('are "inside" while running, and only then hold "now"', () => {
    const marks = marksOf(view(r))

    expect(marks.get("identify")).toMatchObject({ state: "done", count: 1 })
    expect(marks.get("feedback")).toMatchObject({ state: "inside", now: true })
    const left = insideMarks(view(r), insideVisits(r, { nodeId: "identify", depth: 0 }))

    expect([...left.values()].some((m) => m.now)).toBe(false)
    const open = insideMarks(view(r), insideVisits(r, { nodeId: "feedback", depth: 0 }))

    expect(open.get("ask")).toMatchObject({ state: "asked", now: true })
  })

  it("entered again count again", () => {
    const twice = report([
      enter(1, "identify"),
      inner(2, "lookup"),
      visit(3, "identify", { node_type: "SUBGRAPH", edge_label: "RETRY" }),
      visit(4, "again"),
      enter(5, "identify"),
      inner(6, "lookup"),
    ])

    expect(marksOf(view(twice)).get("identify")?.count).toBe(2)
    const within = insideVisits(twice, { nodeId: "identify", depth: 0 })

    expect(within.map((v) => v.seq)).toEqual([2, 6])
  })
})

describe("values", () => {
  it("are joined to the visit that made them", () => {
    const r = report([visit(1, "get"), visit(2, "get")])
    const call = {
      tool: "t",
      node_id: "get",
      op_class: "READ",
      status: "CONFIRMED",
      outcome: null,
      at: "",
      latency_ms: 1,
    }

    r.tool_calls = [
      { ...call, visit_seq: 1, mock: true, request: { id: "first" } },
      { ...call, visit_seq: 2, mock: true, request: { id: "second" } },
    ]
    const details = defined(visitDetails(r, 2), "visit details")

    expect(details.tools.map((t) => t.request)).toEqual([{ id: "second" }])
    expect(details.took).toBe(84)
    expect(visitDetails(r, 9)).toBeNull()
  })

  it("show a change with what was there before", () => {
    const v = visit(1, "set", {
      input: { usage: { net: "10" } },
      writes: { "ctx.usage.net": "12", "ctx.new": null },
    })

    expect(changesOf(v)).toEqual([
      { name: "usage.net", before: "10", after: "12" },
      { name: "new", before: undefined, after: null },
    ])
  })

  it("name a step by one plain value", () => {
    expect(keyValue(visit(1, "a", { writes: { "ctx.amount": 7400 } }))).toBe("amount: 7400")
    expect(keyValue(visit(1, "a", { writes: { "ctx.usage": { id: "B1" } } }))).toBe("usage.id: B1")
    expect(keyValue(visit(1, "a", { output: true }))).toBe("true")
    expect(
      keyValue(visit(1, "a", { writes: { "ctx.x": { cut: true, size: 9000, start: "" } } })),
    ).toBeNull()
    expect(keyValue(visit(1, "a", { writes: { "ctx.note": "x".repeat(80) } }))).toHaveLength(34)
    expect(keyValue(visit(1, "a"))).toBeNull()
  })

  it("know a value the engine cut", () => {
    expect(cutValue({ cut: true, size: 9, start: "ab" })).toEqual({ size: 9, start: "ab" })
    expect(cutValue({ cut: true })).toBeNull()
    expect(cutValue("text")).toBeNull()
  })
})

describe("the run kept for the canvas", () => {
  it("follows a new conversation with the same number of visits", () => {
    const target = { kind: "version" as const, graph_id: "pay", version: 3 }

    recordReport({
      target,
      installedAs: "restart@3",
      report: report([visit(1, "a", { to_node_id: "b" }), visit(2, "b")], "RUNNING", "t1"),
    })
    const next = report([visit(1, "a", { to_node_id: "c" }), visit(2, "c")], "RUNNING", "t2")

    recordReport({ target, installedAs: "restart@3", report: next })
    const { runs, reports } = useLastRuns.getState()

    expect(runs[runKey(target)]?.map((v) => v.node_id)).toEqual(["a", "c"])
    expect(reports[runKey(target)]?.report).toBe(next)
  })

  it("is lit with the visits of each step, so it can be replayed", () => {
    const spec = {
      entry: "ask",
      nodes: {
        ask: { type: "CONFIRM", edges: { yes: "pay", no: "ask" } },
        pay: { type: "COMPLETE", outcome: "OK" },
      },
    }
    const visits = [
      visit(1, "ask", { status: "YIELDED", edge_label: null }),
      visit(2, "ask", { edge_label: "yes", to_node_id: "pay" }),
      visit(3, "pay", { edge_label: null }),
    ]
    const steps = pathFromVisits({ spec, visits, exits: exitsOf(spec) })

    expect(steps.map((s) => s.seqs)).toEqual([[1, 2], [3]])
    const r = report(visits, "COMPLETED")
    const marks = pathMarks(steps)

    expect(withPath({ highlight: NO_HIGHLIGHT, path: marks, run: view(r) }).run?.report).toBe(r)
    expect(withPath({ highlight: NO_HIGHLIGHT, path: marks }).run).toBeUndefined()
    expect(withPath({ highlight: NO_HIGHLIGHT, path: null, run: view(r) })).toBe(NO_HIGHLIGHT)
  })
})

const at = (left: number, top: number) => ({ left, top, right: left + 60, bottom: top + 60 })

describe("the link and the card", () => {
  it("names a preview and a traversal", () => {
    expect(parseRunParam(runParam({ previewId: "p-1", traversalId: "t-1" }))).toEqual({
      previewId: "p-1",
      traversalId: "t-1",
    })

    for (const bad of [null, "", "p", "p:", ":t", "a:b:c"]) expect(parseRunParam(bad)).toBeNull()
  })

  it("is beside the step, inside the window", () => {
    const size = { width: 360, height: 300 }
    const window = { width: 1000, height: 700 }

    expect(placeCard({ anchor: at(100, 50), card: size, view: window })).toEqual({
      left: 170,
      top: 50,
    })
    expect(placeCard({ anchor: at(800, 50), card: size, view: window })).toEqual({
      left: 430,
      top: 50,
    })
    expect(placeCard({ anchor: at(100, 650), card: size, view: window }).top).toBe(390)
    const narrow = placeCard({ anchor: at(100, 50), card: size, view: { width: 380, height: 200 } })

    expect(narrow.left).toBeGreaterThanOrEqual(10)
    expect(narrow.top).toBe(10)
  })
})
