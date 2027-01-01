/**
 * The Live page's derivation on the committed fixtures: intent → root graph → active
 * version, eligibility by channel, the menu, intent clashes, and which roots reach each subgraph.
 * It mirrors the engine's routing (catalog.py `ActiveCatalog`, router.py `Router.menu`, `is_eligible`).
 */
import { describe, expect, it } from "vitest"

import {
  deriveLive,
  liveChannels,
  isEligible,
  menuOf,
  refOf,
  specsToLoad,
} from "@/pages/live/model/derive"
import type { GraphOverview } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

import { graphFixtures } from "./fixtures"
import { objectAt, textAt } from "./support/json"

const fixtures = graphFixtures()

/** `GET /graphs` as the throwaway backend has it: every graph at v1, root graphs active. */
function overviews(
  active: (graphId: string, kind: string) => number | null = (_, k) => (k === "ROOT" ? 1 : null),
) {
  return fixtures.map((f): GraphOverview => ({
    graph_id: f.graph_id,
    kind: f.kind,
    title: textAt(objectAt(f.spec.graph, "graph").title, "graph.title"),
    versions: [
      {
        version: f.version,
        status: "PUBLISHED",
        published_at: "2026-10-03T00:00:00Z",
        published_by: "t",
      },
    ],
    active: active(f.graph_id, f.kind),
    draft_revision: null,
  }))
}

const allSpecs = new Map(fixtures.map((f) => [refOf(f.graph_id, f.version), f.spec]))

function synthetic(graphId: string, intents: JsonObject[], channels?: string[]) {
  const spec: JsonObject = {
    graph: { id: graphId, kind: "ROOT", title: `Title of ${graphId}` },
    nodes: {},
    intents,
  }

  if (channels) spec.requires = { channels }

  const overview: GraphOverview = {
    graph_id: graphId,
    kind: "ROOT",
    title: graphId,
    versions: [
      { version: 1, status: "PUBLISHED", published_at: "2026-10-03T00:00:00Z", published_by: "t" },
    ],
    active: 1,
    draft_revision: null,
  }

  return { spec, overview }
}

describe("deriveLive on the stored graphs", () => {
  const model = deriveLive({ graphs: overviews(), specs: allSpecs, channel: "WEB" })
  const sub = (id: string) =>
    defined(
      model.subgraphs.find((s) => s.graphId === id),
      `model subgraph ${id}`,
    )

  it("lists every channel the root graphs name, upper-cased and sorted, as liveChannels does", () => {
    expect(model.channels).toEqual(["CLI", "WEB", "WHATSAPP"])
    expect(liveChannels(overviews(), allSpecs)).toEqual(["CLI", "WEB", "WHATSAPP"])
  })

  it("routes each intent to the active version of the root graph declaring it, in graph-id order", () => {
    expect(model.routes.map((r) => [r.intent, refOf(r.graphId, r.version)])).toEqual([
      ["GPU_PROBLEM", "diagnose_gpu_issue@1"],
      ["DATA_HALL_EMERGENCY", "emergency@1"],
      ["QUOTA_INCREASE", "request_quota_increase@1"],
      ["RESTART_INSTANCE", "restart_instance@1"],
      ["USAGE_AND_COST", "usage_and_cost@1"],
    ])
    expect(model.routes.every((r) => r.eligible)).toBe(true)
  })

  it("lists every root graph as offered, with its intents, buttons and channels", () => {
    expect(model.roots.map((r) => [r.graphId, r.status, r.active])).toEqual([
      ["diagnose_gpu_issue", "offered", 1],
      ["emergency", "offered", 1],
      ["request_quota_increase", "offered", 1],
      ["restart_instance", "offered", 1],
      ["usage_and_cost", "offered", 1],
    ])
    const restart = defined(
      model.roots.find((r) => r.graphId === "restart_instance"),
      "model root restart_instance",
    )

    expect(restart.intents.map((i) => [i.id, i.buttons])).toEqual([
      ["RESTART_INSTANCE", ["menu.restart_instance"]],
    ])
    expect(restart.channels).toEqual(["WEB", "WHATSAPP", "CLI"])
    expect(model.channels).toEqual(["CLI", "WEB", "WHATSAPP"])
  })

  it("builds the menu the engine sends: intents with buttons, labelled by graph title", () => {
    expect(model.menu.mode).toBe("buttons")
    expect(model.menu.entries.map((e) => e.title)).toEqual([
      "Diagnose a GPU problem",
      "Data-hall emergency",
      "Request a higher quota",
      "Restart an instance",
      "Usage and cost",
    ])
    expect(model.menu.entries.map((e) => e.label)).toEqual([
      "Diagnose a GPU problem",
      "Data-hall emergency",
      "Request a higher quota",
      "Restart an instance",
      "Usage and cost",
    ])
  })

  it("labels a menu entry with its menu label in en, else the graph title", () => {
    const labelled = synthetic("aaa_slow", [
      {
        id: "SLOW_JOB",
        buttons: ["menu.slow_job"],
        menu_label: { en: "Report slow job", hi: "मशीन बंद" },
      },
    ])
    const plain = synthetic("aab_plain", [{ id: "PLAIN", buttons: ["menu.plain"] }])
    const m = deriveLive({
      graphs: [labelled.overview, plain.overview],
      specs: new Map([
        [refOf("aaa_slow", 1), labelled.spec],
        [refOf("aab_plain", 1), plain.spec],
      ]),
      channel: "WEB",
    })

    expect(m.menu.entries.map((e) => e.label)).toEqual(["Report slow job", "Title of aab_plain"])
  })

  it("is case-insensitive on channels and offers nothing on a channel no graph serves", () => {
    const whatsapp = deriveLive({ graphs: overviews(), specs: allSpecs, channel: "whatsapp" })

    // Every workflow but the one that serves only the website and the command line.
    expect(whatsapp.routes.filter((r) => !r.eligible).map((r) => r.intent)).toEqual([
      "QUOTA_INCREASE",
    ])
    const sms = deriveLive({ graphs: overviews(), specs: allSpecs, channel: "SMS" })

    expect(sms.routes.some((r) => r.eligible)).toBe(false)
    expect(sms.menu).toEqual({ mode: "empty", entries: [] })
  })

  it("a root graph without an active version is listed but not routed", () => {
    const inactive = deriveLive({
      graphs: overviews((id, k) => (k === "ROOT" && id !== "diagnose_gpu_issue" ? 1 : null)),
      specs: allSpecs,
      channel: "WEB",
    })
    const row = defined(
      inactive.roots.find((r) => r.graphId === "diagnose_gpu_issue"),
      "inactive root diagnose_gpu_issue",
    )

    expect(row).toMatchObject({ status: "no-active-version", active: null, shownVersion: 1 })
    expect(row.intents.map((i) => i.id)).toEqual(["GPU_PROBLEM"])
    expect(inactive.routes.map((r) => r.intent)).not.toContain("GPU_PROBLEM")
  })

  it("routes nothing until every active root has loaded (a loading root may keep an intent)", () => {
    const partial = new Map([...allSpecs].filter(([ref]) => ref !== "emergency@1"))
    const m = deriveLive({ graphs: overviews(), specs: partial, channel: "WEB" })

    expect(m.roots.find((r) => r.graphId === "emergency")?.status).toBe("loading")
    expect(m).toMatchObject({ complete: false, routes: [], menu: { mode: "empty", entries: [] } })
    expect(deriveLive({ graphs: overviews(), specs: allSpecs, channel: "WEB" }).complete).toBe(true)
  })

  it("subgraph use counts only offered roots: not a clashing root, not an inactive root", () => {
    const dup = synthetic("aaa_dup", [{ id: "RESTART_INSTANCE" }])
    const graphs = [
      ...overviews((id) => (["emergency", "restart_instance"].includes(id) ? 1 : null)),
      dup.overview,
    ]
    const specs = new Map([...allSpecs, [refOf("aaa_dup", 1), dup.spec]])
    const m = deriveLive({ graphs, specs, channel: "WEB" })

    expect(m.roots.find((r) => r.graphId === "restart_instance")?.status).toBe("intent-clash")
    // find_account is pinned by restart_instance (clashing) and by inactive roots: none is offered.
    expect(m.subgraphs.find((s) => s.graphId === "find_account")?.uses).toEqual([])
  })

  it("lists which offered roots reach each subgraph, directly or through other subgraphs", () => {
    expect(sub("find_account").uses).toEqual([
      {
        ref: "find_account@1",
        version: 1,
        parents: [
          { ref: "diagnose_gpu_issue@1", nodeId: expect.any(String) },
          { ref: "request_quota_increase@1", nodeId: expect.any(String) },
          { ref: "restart_instance@1", nodeId: expect.any(String) },
          { ref: "usage_and_cost@1", nodeId: expect.any(String) },
        ],
        roots: [
          "diagnose_gpu_issue@1",
          "request_quota_increase@1",
          "restart_instance@1",
          "usage_and_cost@1",
        ],
      },
    ])
    // Only through the check_* subgraphs, never pinned by a root directly.
    const solvedCheck = defined(sub("resolution_check").uses[0], "first use of resolution_check")

    expect(solvedCheck.parents.map((p) => p.ref)).toEqual([
      "check_memory_errors@1",
      "check_slowdown@1",
    ])
    expect(solvedCheck.roots).toEqual(["diagnose_gpu_issue@1"])
    expect(sub("handoff").uses).toEqual([])
  })
})

describe("the catalog rules", () => {
  it("leaves a graph declaring a taken intent out whole; the first by graph id keeps it", () => {
    const dup = synthetic("aaa_dup", [
      { id: "RESTART_INSTANCE", buttons: ["x"] },
      { id: "OWN_INTENT" },
    ])
    const graphs = [...overviews(), dup.overview]
    const specs = new Map([...allSpecs, [refOf("aaa_dup", 1), dup.spec]])
    const model = deriveLive({ graphs, specs, channel: "WEB" })

    expect(model.routes.find((r) => r.intent === "RESTART_INSTANCE")?.graphId).toBe("aaa_dup")
    expect(model.routes.map((r) => r.intent)).toContain("OWN_INTENT")
    const loser = defined(
      model.roots.find((r) => r.graphId === "restart_instance"),
      "model root restart_instance",
    )

    expect(loser).toMatchObject({
      status: "intent-clash",
      clash: { intents: ["RESTART_INSTANCE"], keptBy: ["aaa_dup@1"] },
    })
  })

  it("a graph declaring one intent twice is left out", () => {
    const twice = synthetic("twice", [{ id: "SAME" }, { id: "SAME" }])
    const model = deriveLive({
      graphs: [twice.overview],
      specs: new Map([[refOf("twice", 1), twice.spec]]),
      channel: "WEB",
    })

    expect(model.roots[0]?.status).toBe("intent-clash")
    expect(model.routes).toEqual([])
  })

  it("a graph with no channels serves every channel; the menu offers all when none has buttons", () => {
    const open = synthetic("anywhere", [{ id: "A" }, { id: "B" }])
    const model = deriveLive({
      graphs: [open.overview],
      specs: new Map([[refOf("anywhere", 1), open.spec]]),
      channel: "ANY",
    })

    expect(model.routes.map((r) => r.eligible)).toEqual([true, true])
    expect(model.menu.mode).toBe("all")
    expect(model.menu.entries.map((e) => e.title)).toEqual([
      "Title of anywhere",
      "Title of anywhere",
    ])
    expect(isEligible([], "X")).toBe(true)
    expect(isEligible(["web"], "WEB")).toBe(true)
    expect(menuOf([])).toEqual({ mode: "empty", entries: [] })
  })
})

describe("specsToLoad", () => {
  it("starts from the roots and follows pins as specs arrive", () => {
    const graphs = overviews()

    expect(specsToLoad(graphs, new Map())).toEqual([
      "diagnose_gpu_issue@1",
      "emergency@1",
      "request_quota_increase@1",
      "restart_instance@1",
      "usage_and_cost@1",
    ])
    const roots = new Map(
      [...allSpecs].filter(([ref]) => ["restart_instance@1", "diagnose_gpu_issue@1"].includes(ref)),
    )
    const second = specsToLoad(graphs, roots)

    expect(second).toContain("check_slowdown@1")
    expect(second).not.toContain("resolution_check@1")
    expect(specsToLoad(graphs, allSpecs)).toContain("resolution_check@1")
    expect(specsToLoad(graphs, allSpecs)).not.toContain("handoff@1")
  })
})
