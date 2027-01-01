import { describe, expect, it } from "vitest"

import {
  nodeFields,
  outEdges,
  parseRef,
  sectionSummaries,
  subgraphUses,
} from "@/entities/flow/model/inspect"
import { filterGraphs, latestVersion, NO_FILTER } from "@/pages/library/model/filter"
import type { GraphOverview } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import { asObject } from "@/shared/lib/json"

import { graphFixture, graphFixtures } from "./fixtures"

describe("parseRef and subgraphUses", () => {
  it("parses id@version and rejects anything else", () => {
    expect(parseRef("open_ticket@1")).toEqual({ graphId: "open_ticket", version: 1 })
    expect(parseRef("open_ticket@12")).toEqual({ graphId: "open_ticket", version: 12 })

    for (const bad of ["open_ticket", "open_ticket@0", "Raise@1", "@1", 1, null])
      expect(parseRef(bad)).toBeNull()
  })

  it("lists the subgraphs diagnose_gpu_issue pins, and none in a leaf subgraph", () => {
    const uses = subgraphUses(graphFixture("diagnose_gpu_issue").spec)

    expect(uses.map((u) => u.ref)).toContain("open_ticket@1")
    expect(uses.every((u) => u.version >= 1)).toBe(true)
    expect(subgraphUses(graphFixture("resolution_check").spec)).toEqual([])
  })

  it("every pinned subgraph of every stored graph is itself a stored graph", () => {
    const stored = new Set(graphFixtures().map((g) => `${g.graph_id}@${g.version}`))

    for (const g of graphFixtures())
      for (const u of subgraphUses(g.spec)) expect(stored).toContain(u.ref)
  })
})

describe("outEdges and nodeFields", () => {
  const spec = graphFixture("resolution_check").spec
  const node = (id: string) => asObject(asObject(spec.nodes)[id])

  it("reads plain and guarded edges in order", () => {
    expect(outEdges(node("ask_solved")).map((e) => [e.label, e.to])).toEqual(
      expect.arrayContaining([
        ["yes", "tell_great"],
        ["no", "list_untried"],
      ]),
    )
    expect(outEdges(node("any_untried"))).toEqual([
      { label: "next", index: 0, to: "take_next", when: "size(ctx.untried) > 0", guarded: true },
      { label: "next", index: 1, to: "out_of_checks", when: null, guarded: true },
    ])
    expect(outEdges(node("solved"))).toEqual([])
  })

  it("drops type, edges and unset fields", () => {
    const fields = nodeFields(node("any_untried"))

    expect(Object.keys(fields)).not.toContain("type")
    expect(Object.keys(fields)).not.toContain("edges")
    expect(Object.values(fields)).not.toContain(null)
  })
})

describe("sectionSummaries", () => {
  it("summarises every non-node section in reading order", () => {
    const spec = graphFixture("resolution_check").spec
    const sections = sectionSummaries(spec)

    expect(sections.map((s) => s.name)).toEqual(
      Object.keys(spec)
        .filter((k) => k !== "nodes")
        .toSorted(order),
    )
    expect(sections[0]?.name).toBe("graph")
    const by = Object.fromEntries(sections.map((s) => [s.name, s]))

    expect(by.entry).toMatchObject({ shape: "value", size: 1, value: "ask_solved" })
    expect(by.responses).toMatchObject({ shape: "object", size: 2, keys: ["ask_solved", "great"] })
    expect(by.intents?.shape).toBe("empty")
    expect(by.types?.shape).toBe("empty")
  })
})

const ORDER = [
  "graph",
  "entry",
  "interface",
  "intents",
  "requires",
  "params",
  "context",
  "types",
  "responses",
  "prompts",
  "policies",
  "defaults",
]

function rank(s: string): number {
  return ORDER.includes(s) ? ORDER.indexOf(s) : ORDER.length
}

function order(x: string, y: string): number {
  return rank(x) - rank(y) || x.localeCompare(y)
}

const graph = (
  graph_id: string,
  kind: "ROOT" | "SUBGRAPH",
  versions: number[],
  draft: number | null,
): GraphOverview => ({
  graph_id,
  kind,
  title: `${graph_id} title`,
  versions: versions.map((version) => ({
    version,
    status: "PUBLISHED",
    published_at: "",
    published_by: "x",
  })),
  active: null,
  draft_revision: draft,
})

describe("library filter", () => {
  const all = [
    graph("restart_instance", "ROOT", [1, 3, 2], null),
    graph("open_ticket", "SUBGRAPH", [1], 2),
    graph("fresh", "ROOT", [], 1),
  ]

  it("filters by text (id or title), kind and draft, sorted by name", () => {
    expect(filterGraphs(all, NO_FILTER)).toHaveLength(3)
    expect(filterGraphs(all, { ...NO_FILTER, text: "TICKET" }).map((g) => g.graph_id)).toEqual([
      "open_ticket",
    ])
    expect(filterGraphs(all, { ...NO_FILTER, text: "fresh title" }).map((g) => g.graph_id)).toEqual(
      ["fresh"],
    )
    expect(filterGraphs(all, { ...NO_FILTER, kind: "SUBGRAPH" }).map((g) => g.graph_id)).toEqual([
      "open_ticket",
    ])
    expect(filterGraphs(all, { ...NO_FILTER, draftOnly: true }).map((g) => g.graph_id)).toEqual([
      "fresh",
      "open_ticket",
    ])
  })

  it("finds the latest version, or none for a draft-only id", () => {
    expect(latestVersion(defined(all[0], "first graph"))).toBe(3)
    expect(latestVersion(defined(all[2], "third graph"))).toBeNull()
  })
})
