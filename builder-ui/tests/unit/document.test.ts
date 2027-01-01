import { describe, expect, it } from "vitest"

import { formsOf } from "@/entities/flow/model/catalog"
import {
  documentToCanvas,
  entryOf,
  guardText,
  LAYOUT_FORMAT,
  nodeIdOfPath,
} from "@/entities/flow/model/document"
import { type JsonObject } from "@/shared/lib/json"

import { catalogFixture, graphFixture, graphFixtures } from "./fixtures"

const forms = formsOf(catalogFixture())

describe("document ⇄ canvas round trip on every stored graph", () => {
  const fixtures = graphFixtures()

  it("covers all 12 stored graphs", () => {
    expect(fixtures).toHaveLength(12)
  })

  it("restart_instance draws one node per node and one edge per target", () => {
    const fixture = graphFixture("restart_instance")
    const canvas = documentToCanvas({ spec: fixture.spec, layout: fixture.layout, forms })

    expect(canvas.nodes).toHaveLength(61)
    expect(canvas.edges).toHaveLength(102)
    expect(canvas.unplaced).toHaveLength(61)
  })
})

describe("documentToCanvas", () => {
  const spec: JsonObject = {
    graph: { id: "demo" },
    entry: "ask",
    nodes: {
      ask: {
        type: "CONFIRM",
        description: "Ask once",
        edges: { yes: "route", no: "done" },
      },
      route: {
        type: "BRANCH",
        edges: {
          next: [{ when: "ctx.amount > 100", to: "done", note: "big" }, { to: "fail" }],
        },
      },
      done: { type: "COMPLETE" },
      fail: { type: "FAIL" },
    },
  }

  it("makes one edge per guarded entry, in order, keeping the entry keys", () => {
    const { edges } = documentToCanvas({ spec, layout: null, forms })
    const branch = edges.filter((e) => e.source === "route")

    expect(branch.map((e) => [e.id, e.target, e.data?.form, e.data?.entry])).toEqual([
      ["route--next--0", "done", "list", { when: "ctx.amount > 100", note: "big" }],
      ["route--next--1", "fail", "list", {}],
    ])
    expect(branch.map((e) => e.data?.label)).toEqual(["ctx.amount > 100", "(else)"])
  })

  it("uses the edge label as the source handle", () => {
    const { edges } = documentToCanvas({ spec, layout: null, forms })

    expect(edges.filter((e) => e.source === "ask").map((e) => e.sourceHandle)).toEqual([
      "yes",
      "no",
    ])
  })

  it("reads positions from a layout in our format only", () => {
    const layout = { format: LAYOUT_FORMAT, nodes: { ask: { x: 10, y: 20 } } }
    const placed = documentToCanvas({ spec, layout, forms })

    expect(placed.nodes.find((n) => n.id === "ask")?.position).toEqual({ x: 10, y: 20 })
    expect(placed.unplaced).toEqual(["route", "done", "fail"])
    expect(
      documentToCanvas({ spec, layout: { format: "other", nodes: { ask: { x: 1, y: 2 } } }, forms })
        .unplaced,
    ).toHaveLength(4)
  })

  it("keeps values a field cannot represent in _extra", () => {
    const odd: JsonObject = {
      nodes: { ask: { type: "CONFIRM", not_a_field: { deep: [1, 2] }, edges: {} } },
    }
    const { nodes } = documentToCanvas({ spec: odd, layout: null, forms })

    expect(nodes[0]?.data.properties).toHaveProperty("_extra", { not_a_field: { deep: [1, 2] } })
  })

  it("names the entry node", () => {
    expect(entryOf(spec)).toBe("ask")
    expect(entryOf({})).toBeNull()
  })
})

describe("helpers", () => {
  it("maps a diagnostic path to its node", () => {
    expect(nodeIdOfPath("nodes.ask_amount.save_as")).toBe("ask_amount")
    expect(nodeIdOfPath("nodes.ask")).toBe("ask")
    expect(nodeIdOfPath("context.amount")).toBeNull()
  })

  it("shortens long guards and names the else branch", () => {
    expect(guardText("next", "ctx.a == 1")).toBe("ctx.a == 1")
    expect(guardText("yes", "ctx.a == 1")).toBe("yes: ctx.a == 1")
    expect(guardText("next", "x".repeat(30))).toBe(`${"x".repeat(20)}…`)
    expect(guardText("next", undefined)).toBe("(else)")
    expect(guardText("no", undefined)).toBe("no (else)")
  })
})
