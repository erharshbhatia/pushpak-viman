import { describe, expect, it } from "vitest"

import { handleCatalog, handlesFor, noteFor } from "@/entities/flow/model/handles"
import { NO_PATH } from "@/entities/flow/model/spine"
import { defined } from "@/shared/lib/defined"

import { catalogFixture } from "./fixtures"

const catalog = catalogFixture()
const handles = handleCatalog(catalog.nodeTypes, catalog.subgraphs)
const info = (type: string) =>
  defined(
    catalog.nodeTypes.find((t) => t.type === type),
    `catalog node type ${type}`,
  )

describe("handlesFor", () => {
  it("draws no outputs on a sink", () => {
    expect(
      handlesFor({
        catalog: handles,
        type: "COMPLETE",
        subgraphRef: undefined,
        usedLabels: ["next"],
      }),
    ).toEqual([])
    expect(
      handlesFor({ catalog: handles, type: "FAIL", subgraphRef: undefined, usedLabels: [] }),
    ).toEqual([])
  })

  it("shows required plus used labels when compact", () => {
    const act = info("ACT")
    const compact = handlesFor({
      catalog: handles,
      type: "ACT",
      subgraphRef: undefined,
      usedLabels: ["error"],
      compact: true,
    }).map((h) => h.label)

    expect(compact).toEqual([
      ...act.required_edges,
      ...(act.required_edges.includes("error") ? [] : ["error"]),
    ])
  })

  it("shows every label a node may take when expanded", () => {
    const act = info("ACT")
    const all = handlesFor({
      catalog: handles,
      type: "ACT",
      subgraphRef: undefined,
      usedLabels: [],
      compact: false,
    }).map((h) => h.label)

    for (const label of [...act.required_edges, ...act.optional_edges, ...act.common_edges])
      expect(all).toContain(label)
  })

  it("adds a SUBGRAPH node’s outcomes from the pinned subgraph", () => {
    const sub = defined(catalog.subgraphs[0], "first catalog subgraph")
    const labels = handlesFor({
      catalog: handles,
      type: "SUBGRAPH",
      subgraphRef: sub.ref,
      usedLabels: [],
      compact: true,
    }).map((h) => h.label)

    for (const outcome of sub.outcomes) expect(labels).toContain(outcome)
  })

  it("marks common labels", () => {
    const common = defined(info("ACT").common_edges[0], "first ACT common edge")

    expect(
      handlesFor({
        catalog: handles,
        type: "ACT",
        subgraphRef: undefined,
        usedLabels: [common],
        compact: true,
      }).find((h) => h.label === common)?.common,
    ).toBe(true)
  })
})

describe("chips and stub notes", () => {
  const edges = [
    { id: "a--yes--0", source: "a", target: "b", sourceHandle: "yes" },
    { id: "a--no--0", source: "a", target: "handoff", sourceHandle: "no" },
    { id: "a--error--0", source: "a", target: "a", sourceHandle: "error" },
  ]
  const stubs = {
    hubs: new Set(["handoff"]),
    edges: new Map([
      ["a--no--0", "hub" as const],
      ["a--error--0", "loop" as const],
    ]),
    spine: NO_PATH,
  }

  it("notes where a stubbed edge goes", () => {
    expect(noteFor({ edges, stubs, nodeId: "a", label: "yes" })).toBeUndefined()
    expect(noteFor({ edges, stubs, nodeId: "a", label: "no" })).toBe("→ handoff")
    expect(noteFor({ edges, stubs, nodeId: "a", label: "error" })).toBe("↺ a")
  })
})
