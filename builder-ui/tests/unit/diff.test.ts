import { describe, expect, it } from "vitest"

import {
  branchList,
  countEdges,
  countNodes,
  diffBranches,
  diffDocuments,
  diffValues,
  isEmptyDiff,
} from "@/entities/flow/model/diff"
import { defined } from "@/shared/lib/defined"
import { asObject, parseJson, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { graphFixture, graphFixtures } from "./fixtures"
import { cloneJson, listAt, objectAt } from "./support/json"

const clone = cloneJson

/** The same JSON with every object's keys reversed (JSONB keeps no key order). */
function reverseKeys(value: JsonValue): JsonValue {
  if (Array.isArray(value)) return value.map(reverseKeys)

  if (value !== null && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value)
        .toReversed()
        .map(([k, v]) => [k, reverseKeys(v)]),
    )
  }

  return value
}

function nodesOf(spec: JsonObject): JsonObject {
  return asObject(spec.nodes)
}

function nodeOf(spec: JsonObject, id: string): JsonObject {
  return asObject(nodesOf(spec)[id])
}

function edgeLabels(spec: JsonObject): number {
  return Object.values(nodesOf(spec)).reduce<number>(
    (n, node) => n + Object.values(asObject(asObject(node).edges)).filter((v) => v !== null).length,
    0,
  )
}

describe("diffDocuments on the 12 stored graphs", () => {
  const fixtures = graphFixtures()

  it("has all 12 fixtures", () => expect(fixtures).toHaveLength(12))

  for (const g of fixtures) {
    it(`${g.graph_id}@${g.version}: equal to itself, to a key-reordered copy, and with nulls dropped`, () => {
      expect(isEmptyDiff(diffDocuments({ a: g.spec, b: clone(g.spec) }))).toBe(true)
      expect(isEmptyDiff(diffDocuments({ a: g.spec, b: objectAt(reverseKeys(g.spec)) }))).toBe(true)
      const dropped = objectAt(
        parseJson(JSON.stringify(g.spec, (_k, v: unknown) => (v === null ? undefined : v))),
      )

      expect(isEmptyDiff(diffDocuments({ a: g.spec, b: dropped }))).toBe(true)
    })

    it(`${g.graph_id}@${g.version}: from nothing, everything is added; to nothing, removed`, () => {
      const nodes = Object.keys(nodesOf(g.spec)).length
      const labels = edgeLabels(g.spec)
      const sections = Object.entries(g.spec).filter(([k, v]) => k !== "nodes" && v !== null).length

      const added = diffDocuments({ a: {}, b: g.spec })

      expect(countNodes(added)).toEqual({ added: nodes, removed: 0, changed: 0 })
      expect(countEdges(added)).toEqual({ added: labels, removed: 0, changed: 0 })
      expect(added.sections).toHaveLength(sections)
      expect(added.sections.every((s) => s.kind === "added")).toBe(true)

      const removed = diffDocuments({ a: g.spec, b: {} })

      expect(countNodes(removed)).toEqual({ added: 0, removed: nodes, changed: 0 })
      expect(countEdges(removed)).toEqual({ added: 0, removed: labels, changed: 0 })
    })
  }

  it("one graph against another differs in every section that is not identical", () => {
    const a = graphFixture("check_memory_errors").spec
    const b = graphFixture("check_slowdown").spec
    const diff = diffDocuments({ a, b })

    expect(diff.sections.map((s) => s.section)).toContain("graph")
    const graph = defined(
      diff.sections.find((s) => s.section === "graph"),
      "diff section graph",
    )

    expect(graph.fields.map((f) => f.path)).toEqual(expect.arrayContaining(["id", "title"]))
  })
})

describe("diffDocuments: nodes", () => {
  const base = graphFixture("resolution_check").spec

  it("reports a changed field by path, with before and after", () => {
    const b = clone(base)

    nodeOf(b, "ask_solved").description = "Asked once"
    const diff = diffDocuments({ a: base, b })

    expect(diff.nodes).toEqual([
      {
        id: "ask_solved",
        kind: "changed",
        type: "CONFIRM",
        fields: [
          {
            path: "description",
            kind: "changed",
            before: "The same question after every piece of advice",
            after: "Asked once",
          },
        ],
        edgesOnly: false,
      },
    ])
    expect(diff.edges).toEqual([])
    expect(diff.sections).toEqual([])
  })

  it("reports nested fields, a field set from null, and a type change", () => {
    const b = clone(base)

    nodeOf(b, "tell_great").guard = "ctx.untried != null"
    nodeOf(b, "try_next").type = "HANDOFF"
    const diff = diffDocuments({ a: base, b })
    const great = defined(
      diff.nodes.find((n) => n.id === "tell_great"),
      "diff node tell_great",
    )

    expect(great.fields).toEqual([{ path: "guard", kind: "added", after: "ctx.untried != null" }])
    const tryNext = defined(
      diff.nodes.find((n) => n.id === "try_next"),
      "diff node try_next",
    )

    expect(tryNext).toMatchObject({
      kind: "changed",
      type: "HANDOFF",
      typeBefore: "COMPLETE",
      edgesOnly: false,
    })
  })

  it("reports added and removed nodes with their edges", () => {
    const b = clone(base)
    const nodes = nodesOf(b)

    nodes.say_more = { type: "RESPOND", response: "great", edges: { next: "solved" } }
    delete nodes.out_of_checks
    const diff = diffDocuments({ a: base, b })

    expect(diff.nodes.map((n) => [n.id, n.kind])).toEqual(
      expect.arrayContaining([
        ["say_more", "added"],
        ["out_of_checks", "removed"],
      ]),
    )
    expect(diff.edges).toContainEqual(
      expect.objectContaining({
        source: "say_more",
        label: "next",
        kind: "added",
        after: "solved",
      }),
    )
  })

  it("marks a node whose only change is its edges as edgesOnly", () => {
    const b = clone(base)

    asObject(nodeOf(b, "take_next").edges).next = "solved"
    const diff = diffDocuments({ a: base, b })

    expect(diff.nodes).toEqual([
      { id: "take_next", kind: "changed", type: "SET", fields: [], edgesOnly: true },
    ])
    expect(diff.edges).toEqual([
      {
        source: "take_next",
        label: "next",
        kind: "changed",
        before: "try_next",
        after: "solved",
        branches: [],
        reordered: false,
      },
    ])
  })
})

const route = (spec: JsonObject) => asObject(nodeOf(spec, "any_untried").edges)

describe("diffDocuments: edges and guarded branches", () => {
  const base = graphFixture("resolution_check").spec

  it("adds and removes edge labels", () => {
    const b = clone(base)
    const edges = asObject(nodeOf(b, "ask_solved").edges)

    delete edges.no
    edges.timeout = "try_next"
    const diff = diffDocuments({ a: base, b })

    expect(diff.edges.map((e) => [e.label, e.kind])).toEqual([
      ["timeout", "added"],
      ["no", "removed"],
    ])
  })

  it("a changed guard pairs by target and reports the field", () => {
    const b = clone(base)

    asObject(listAt(route(b).next)[0]).when = "size(ctx.untried) > 1"
    const [edge] = diffDocuments({ a: base, b }).edges

    expect(edge?.kind).toBe("changed")
    expect(edge?.branches).toEqual([
      {
        kind: "changed",
        indexA: 0,
        indexB: 0,
        to: "take_next",
        fields: [
          {
            path: "when",
            kind: "changed",
            before: "size(ctx.untried) > 0",
            after: "size(ctx.untried) > 1",
          },
        ],
      },
    ])
    expect(edge?.reordered).toBe(false)
  })

  it("a new branch is added, a dropped one removed, a reorder flagged", () => {
    const b = clone(base)
    const list = listAt(route(b).next)

    list.splice(1, 0, { when: 'ctx.next_check == ""', to: "solved" })
    let [edge] = diffDocuments({ a: base, b }).edges

    expect(edge?.branches).toEqual([{ kind: "added", indexB: 1, to: "solved", fields: [] }])

    const c = clone(base)

    listAt(route(c).next).splice(0, 1)
    ;[edge] = diffDocuments({ a: base, b: c }).edges
    expect(edge?.branches).toEqual([{ kind: "removed", indexA: 0, to: "take_next", fields: [] }])

    const d = clone(base)

    listAt(route(d).next).reverse()
    ;[edge] = diffDocuments({ a: base, b: d }).edges
    expect(edge).toMatchObject({ kind: "changed", branches: [], reordered: true })
  })

  it("a single target turned into a guarded list is entry by entry", () => {
    const b = clone(base)

    asObject(nodeOf(b, "take_next").edges).next = [
      { when: "ctx.x", to: "out_of_checks" },
      { when: null, to: "try_next" },
    ]
    const [edge] = diffDocuments({ a: base, b }).edges

    expect(edge?.branches).toEqual([{ kind: "added", indexB: 0, to: "out_of_checks", fields: [] }])
  })
})

describe("diffDocuments: sections", () => {
  const base = graphFixture("diagnose_gpu_issue").spec

  it("reports every non-node section field by field", () => {
    const b = clone(base)

    asObject(b.graph).title = "Diagnose a GPU problem (v2)"
    const responses = asObject(b.responses)
    const first = defined(Object.keys(responses)[0], "first response id")

    asObject(asObject(asObject(responses[first]).text).en).default = "Changed text"
    b.entry = "somewhere_else"
    b.extra_section = { a: 1 }
    const diff = diffDocuments({ a: base, b })
    const by = Object.fromEntries(diff.sections.map((s) => [s.section, s]))

    expect(by.graph?.fields).toEqual([
      {
        path: "title",
        kind: "changed",
        before: "Diagnose a GPU problem",
        after: "Diagnose a GPU problem (v2)",
      },
    ])
    expect(by.responses?.fields.map((f) => f.path)).toEqual([`${first}.text.en.default`])
    expect(by.entry).toEqual({
      section: "entry",
      kind: "changed",
      fields: [
        { path: "", kind: "changed", before: asObject(base).entry, after: "somewhere_else" },
      ],
    })
    expect(by.extra_section?.kind).toBe("added")
    expect(diff.nodes).toEqual([])
  })

  it("a section set to null is removed", () => {
    const b = clone(base)

    b.policies = null
    const diff = diffDocuments({ a: base, b })

    expect(diff.sections.map((s) => [s.section, s.kind])).toEqual([["policies", "removed"]])
  })
})

describe("diffValues", () => {
  it("recurses into objects and same-length arrays, else replaces whole", () => {
    expect(
      diffValues({ before: { a: [1, 2], b: { c: 1 } }, after: { a: [1, 3], b: { c: 1, d: 2 } } }),
    ).toEqual([
      { path: "a[1]", kind: "changed", before: 2, after: 3 },
      { path: "b.d", kind: "added", after: 2 },
    ])
    expect(diffValues({ before: { a: [1] }, after: { a: [1, 2] } })).toEqual([
      { path: "a", kind: "changed", before: [1], after: [1, 2] },
    ])
    expect(diffValues({ before: { "odd key": 1 }, after: {} })).toEqual([
      { path: '"odd key"', kind: "removed", before: 1 },
    ])
    expect(diffValues({ before: 1, after: 1 })).toEqual([])
  })
})

describe("branchList and diffBranches", () => {
  it("reads plain targets as one entry and ignores non-targets", () => {
    expect(branchList("x")).toEqual([{ to: "x" }])
    expect(branchList(null)).toEqual([])
    expect(branchList([{ to: "a", when: "w" }])).toEqual([{ to: "a", when: "w" }])
  })

  it("matches identical entries before pairing by target", () => {
    const a = [
      { when: "p", to: "x" },
      { when: "q", to: "x" },
    ]
    const b = [
      { when: "q", to: "x" },
      { when: "r", to: "x" },
    ]

    expect(diffBranches({ entriesA: a, entriesB: b })).toEqual({
      branches: [
        {
          kind: "changed",
          indexA: 0,
          indexB: 1,
          to: "x",
          fields: [{ path: "when", kind: "changed", before: "p", after: "r" }],
        },
      ],
      reordered: false,
    })
  })
})
