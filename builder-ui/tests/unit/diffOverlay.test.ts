import { describe, expect, it } from "vitest"

import { formsOf } from "@/entities/flow/model/catalog"
import { diffOverlay } from "@/entities/flow/model/diff-overlay"
import { documentToCanvas, LAYOUT_FORMAT } from "@/entities/flow/model/document"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject } from "@/shared/lib/json"

import { catalogFixture, graphFixture, graphFixtures } from "./fixtures"
import { cloneJson } from "./support/json"

const clone = cloneJson
const forms = formsOf(catalogFixture())
const nodeOf = (spec: JsonObject, id: string) => asObject(asObject(spec.nodes)[id])

/** Every marked edge id is an edge the canvas draws for the union document. */
function expectMarksDrawn(overlay: ReturnType<typeof diffOverlay>) {
  const canvas = documentToCanvas({ spec: overlay.document, layout: overlay.layout, forms })
  const edgeIds = new Set(canvas.edges.map((e) => e.id))
  const nodeIds = new Set(canvas.nodes.map((n) => n.id))

  for (const id of overlay.highlight.edges?.keys() ?? []) expect(edgeIds, id).toContain(id)

  for (const id of overlay.highlight.nodes.keys()) expect(nodeIds, id).toContain(id)

  return canvas
}

const positions = (list: string[]): JsonObject => ({
  format: LAYOUT_FORMAT,
  direction: "DOWN",
  nodes: Object.fromEntries(list.map((id, i) => [id, { x: i, y: i }])),
})

describe("diffOverlay", () => {
  it("draws nothing marked for identical documents (all 12 graphs)", () => {
    for (const g of graphFixtures()) {
      const overlay = diffOverlay({ a: g.spec, b: clone(g.spec) })

      expect(overlay.highlight.nodes.size, g.graph_id).toBe(0)
      expect(overlay.highlight.edges?.size, g.graph_id).toBe(0)
      expect(overlay.document).toEqual(g.spec)
    }
  })

  it("keeps removed nodes visible and marks them and their edges removed", () => {
    const a = graphFixture("resolution_check").spec
    const b = clone(a)
    const nodes = asObject(b.nodes)

    delete nodes.take_next
    asObject(nodeOf(b, "any_untried").edges).next = [
      { when: "size(ctx.untried) > 0", to: "try_next" },
      { when: null, to: "out_of_checks" },
    ]
    nodes.say_more = { type: "RESPOND", response: "great", edges: { next: "solved" } }
    const overlay = diffOverlay({ a, b })
    const canvas = expectMarksDrawn(overlay)

    expect(canvas.nodes.map((n) => n.id)).toEqual(expect.arrayContaining(["take_next", "say_more"]))
    expect(overlay.highlight.nodes.get("take_next")?.kind).toBe("removed")
    expect(overlay.highlight.nodes.get("say_more")?.kind).toBe("added")
    expect(overlay.highlight.edges?.get("take_next--next--0")).toBe("removed")
    expect(overlay.highlight.edges?.get("say_more--next--0")).toBe("added")
    // any_untried: entry 0 retargeted (added; the old one appended as removed), else unchanged.
    const route = defined(overlay.highlight.edges, "highlighted edges")

    expect(route.get("any_untried--next--0")).toBe("added")
    expect(route.get("any_untried--next--1")).toBeUndefined()
    expect(route.get("any_untried--next--2")).toBe("removed")
    expect(asObject(nodeOf(overlay.document, "any_untried").edges).next).toHaveLength(3)
    expect(overlay.highlight.nodes.get("any_untried")).toEqual({
      kind: "changed",
      messages: ["~ edges.next"],
    })
  })

  it("puts back edge labels only a had, and marks a changed single target", () => {
    const a = graphFixture("resolution_check").spec
    const b = clone(a)
    const edges = asObject(nodeOf(b, "ask_solved").edges)

    delete edges.no
    edges.yes = "solved"
    edges.timeout = "try_next"
    const overlay = diffOverlay({ a, b })

    expectMarksDrawn(overlay)
    expect(asObject(nodeOf(overlay.document, "ask_solved").edges)).toEqual({
      yes: "solved",
      timeout: "try_next",
      no: "list_untried",
    })
    const marks = defined(overlay.highlight.edges, "highlighted edges")

    expect(marks.get("ask_solved--yes--0")).toBe("changed")
    expect(marks.get("ask_solved--timeout--0")).toBe("added")
    expect(marks.get("ask_solved--no--0")).toBe("removed")
    expect(overlay.highlight.nodes.get("ask_solved")?.messages).toEqual([
      "~ edges.yes",
      "+ edges.timeout",
      "− edges.no",
    ])
  })

  it("lists changed fields as the node tooltip", () => {
    const a = graphFixture("diagnose_gpu_issue").spec
    const b = clone(a)

    nodeOf(b, "open_ticket").graph = "open_ticket@2"
    const overlay = diffOverlay({ a, b })

    expect(overlay.highlight.nodes.get("open_ticket")).toEqual({
      kind: "changed",
      messages: ["~ graph"],
    })
    expect(asObject(nodeOf(overlay.document, "open_ticket")).graph).toBe("open_ticket@2")
  })

  it("every graph against every other: marks are always drawable", () => {
    const all = graphFixtures()

    for (const a of all.slice(0, 4)) {
      for (const b of all) {
        const overlay = diffOverlay({ a: a.spec, b: b.spec })

        expectMarksDrawn(overlay)
        const union = Object.keys(asObject(overlay.document.nodes))

        expect(new Set(union)).toEqual(
          new Set([...Object.keys(asObject(a.spec.nodes)), ...Object.keys(asObject(b.spec.nodes))]),
        )
      }
    }
  })

  it("uses stored positions only when they cover the whole union", () => {
    const a = graphFixture("resolution_check").spec
    const b = clone(a)

    delete asObject(b.nodes).try_next
    const ids = Object.keys(asObject(a.nodes))
    const without = ids.filter((id) => id !== "try_next")

    expect(diffOverlay({ a, b, layoutA: null, layoutB: positions(without) }).layout).toBeNull()
    const layout = diffOverlay({
      a,
      b,
      layoutA: positions(ids),
      layoutB: positions(without),
    }).layout

    expect(Object.keys(asObject(layout?.nodes)).toSorted()).toEqual([...ids].toSorted())
  })
})
