/**
 * The node editor panel on the flow canvas as pure document edits. A node's settings read
 * and written back through the panel's properties change nothing on every stored graph; an edit
 * changes only that node's settings (its type and exits kept); a field that does not decode leaves
 * the document as it is and is named; "Add a lookup before it" takes every way in and the start;
 * "+ new step here" adds a node the canvas places; an id rename keeps the step in its saved stage;
 * what the panel shows while typing (`pages/draft/model/held-properties.ts`); one undo step per
 * node typed into (`flow-history.ts stepOfCommit`); a line's way out is found in the panel
 * (`pages/draft/model/focus-field.ts`).
 */
import { describe, expect, it } from "vitest"

import type { NodeProperties } from "@/entities/flow/model/canvas-node"
import { formsOf } from "@/entities/flow/model/catalog"
import {
  addNode,
  incomingOf,
  insertNodeBefore,
  nodePropertiesIn,
  outgoingOf,
  settingsKey,
  withFlowPositions,
  withNodeProperties,
  type FlowCopy,
} from "@/entities/flow/model/flow-edits"
import { stepOfCommit } from "@/pages/draft/model/flow-history"
import { fieldSelectors } from "@/pages/draft/model/focus-field"
import { renameNode } from "@/pages/draft/model/graph/rename"
import {
  heldProblems,
  liveHeld,
  shownProperties,
  type Held,
} from "@/pages/draft/model/held-properties"
import { defined } from "@/shared/lib/defined"
import { asObject, canonical, type JsonObject } from "@/shared/lib/json"

import { catalogFixture, graphFixture, graphFixtures } from "./fixtures"
import { objectsAt } from "./support/json"

const catalog = catalogFixture()
const forms = formsOf(catalog)
const ALL = graphFixtures()
const BIG = graphFixture("restart_instance")

const nodes = (spec: JsonObject) => asObject(spec.nodes)
const node = (spec: JsonObject, id: string) => asObject(nodes(spec)[id])
const typeOf = (spec: JsonObject, id: string) => {
  const type = node(spec, id).type

  return typeof type === "string" ? type : "UNKNOWN"
}
const planOf = (spec: JsonObject, id: string) => forms[typeOf(spec, id)] ?? []

/** The spec without these nodes, for "nothing else changed". */
function rest(spec: JsonObject, ids: readonly string[]): string {
  return canonical({
    ...spec,
    nodes: Object.fromEntries(Object.entries(nodes(spec)).filter(([id]) => !ids.includes(id))),
  })
}

/** A RESPOND of the big graph that says something and goes on, with a way in from another step. */
const RESPOND = defined(
  Object.keys(nodes(BIG.spec)).find(
    (id) =>
      typeOf(BIG.spec, id) === "RESPOND" &&
      typeof node(BIG.spec, id).message === "string" &&
      incomingOf(BIG.spec, id).length > 0,
  ),
  "RESPOND step with a message",
)

describe("the panel reads and writes a node through its properties", () => {
  it("reading every node of every stored graph and writing it back changes nothing", () => {
    for (const g of ALL) {
      const copy: FlowCopy = { spec: g.spec, layout: g.layout }

      for (const id of Object.keys(nodes(g.spec))) {
        const read = defined(nodePropertiesIn({ copy, nodeId: id, forms }), `properties of ${id}`)

        expect(read.type, `${g.graph_id}.${id}`).toBe(typeOf(g.spec, id))
        const written = withNodeProperties({
          spec: g.spec,
          nodeId: id,
          properties: read.properties,
          plan: planOf(g.spec, id),
        })

        expect(written.problems, `${g.graph_id}.${id}`).toEqual([])
        expect(written.spec, `${g.graph_id}.${id}`).toBe(g.spec)
      }
    }
  })

  it("an edit changes only that node’s settings: its type and exits are kept, other nodes untouched", () => {
    const copy: FlowCopy = { spec: BIG.spec, layout: BIG.layout }
    const read = defined(
      nodePropertiesIn({ copy, nodeId: RESPOND, forms }),
      `properties of ${RESPOND}`,
    )
    const properties: NodeProperties = { ...read.properties, description: "A note for the team" }
    const { spec, problems } = withNodeProperties({
      spec: BIG.spec,
      nodeId: RESPOND,
      properties,
      plan: planOf(BIG.spec, RESPOND),
    })

    expect(problems).toEqual([])
    expect(node(spec, RESPOND)).toEqual({
      ...node(BIG.spec, RESPOND),
      description: "A note for the team",
    })
    expect(node(spec, RESPOND).edges).toBe(node(BIG.spec, RESPOND).edges)
    expect(rest(spec, [RESPOND])).toBe(rest(BIG.spec, [RESPOND]))
  })

  it("the name is the node’s title, trimmed as a save trims it; a blank name removes it", () => {
    const read = defined(
      nodePropertiesIn({
        copy: { spec: BIG.spec, layout: null },
        nodeId: RESPOND,
        forms,
      }),
      `properties of ${RESPOND}`,
    )
    const plan = planOf(BIG.spec, RESPOND)
    const named = withNodeProperties({
      spec: BIG.spec,
      nodeId: RESPOND,
      properties: { ...read.properties, title: "  Tell the status " },
      plan,
    })

    expect(node(named.spec, RESPOND).title).toBe("Tell the status")
    const blank = withNodeProperties({
      spec: named.spec,
      nodeId: RESPOND,
      properties: { ...read.properties, title: "" },
      plan,
    })

    expect(node(blank.spec, RESPOND).title ?? null).toBeNull()
  })

  it("a field that does not decode leaves the document as it is and is named", () => {
    const spec: JsonObject = {
      nodes: { a: { type: "FETCH", edges: { next: "b" } }, b: { type: "COMPLETE" } },
    }
    const plan = forms.FETCH ?? []
    const json = defined(
      plan.find((f) => f.kind === "json"),
      "FETCH field edited as JSON",
    )

    const read = defined(
      nodePropertiesIn({ copy: { spec, layout: null }, nodeId: "a", forms }),
      "properties of a",
    )
    const out = withNodeProperties({
      spec,
      nodeId: "a",
      properties: { ...read.properties, [json.name]: "{ not json" },
      plan,
    })

    expect(out.spec).toBe(spec)
    expect(out.problems).toHaveLength(1)
    expect(out.problems[0]).toMatch(new RegExp(`^a\\.${json.name}: `))
  })

  it("settingsKey: the stored settings without the type and exits; empty for a node that is gone", () => {
    expect(
      settingsKey({ nodes: { a: { type: "RESPOND", message: "m", edges: { next: "b" } } } }, "a"),
    ).toBe(canonical({ message: "m" }))
    expect(settingsKey({ nodes: {} }, "a")).toBe("")
  })

  it("a name kept in the layout only (an old draft) is read, and written to the node", () => {
    const spec: JsonObject = { nodes: { a: { type: "RESPOND", message: "m" } } }
    const layout: JsonObject = { nodes: { a: { title: "Say hello" } } }
    const read = defined(
      nodePropertiesIn({ copy: { spec, layout }, nodeId: "a", forms }),
      "properties of a",
    )

    expect(read.properties.title).toBe("Say hello")
    expect(
      node(
        withNodeProperties({
          spec,
          nodeId: "a",
          properties: read.properties,
          plan: forms.RESPOND ?? [],
        }).spec,
        "a",
      ).title,
    ).toBe("Say hello")
  })

  it("nodePropertiesIn: null for a node that is not there", () => {
    expect(
      nodePropertiesIn({ copy: { spec: BIG.spec, layout: null }, nodeId: "no_such_node", forms }),
    ).toBeNull()
  })
})

describe("inline create from the panel", () => {
  it('"+ new step here": a node with its name and settings, placed by the canvas (no stored position)', () => {
    const layout = withFlowPositions(null, new Map([["x", { x: 1, y: 2 }]]))
    const made = addNode(
      { spec: BIG.spec, layout },
      { type: "COMPLETE", id: "all_done", title: "All done", config: { outcome: "DONE" } },
    )

    expect(made.id).toBe("all_done")
    expect(node(made.copy.spec, "all_done")).toEqual({
      type: "COMPLETE",
      outcome: "DONE",
      title: "All done",
    })
    expect(made.copy.layout).toBe(layout)
    expect(rest(made.copy.spec, ["all_done"])).toBe(rest(BIG.spec, []))
  })

  it('"Add a lookup before it": every way in goes to the new node, which leads on to the step', () => {
    const before = incomingOf(BIG.spec, RESPOND)
    const made = defined(
      insertNodeBefore({
        copy: { spec: BIG.spec, layout: BIG.layout },
        target: RESPOND,
        node: {
          type: "FETCH",
          id: "look_up_account",
          title: "Look up the account",
        },
      }),
      `graph with a step inserted before ${RESPOND}`,
    )

    expect(made.id).toBe("look_up_account")
    expect(node(made.copy.spec, "look_up_account")).toEqual({
      type: "FETCH",
      title: "Look up the account",
      edges: { next: RESPOND },
    })
    expect(incomingOf(made.copy.spec, RESPOND)).toEqual([
      { source: "look_up_account", label: "next" },
    ])
    const into = incomingOf(made.copy.spec, "look_up_account")

    expect(into.map((e) => `${e.source}:${e.label}`).toSorted()).toEqual(
      before.map((e) => `${e.source}:${e.label}`).toSorted(),
    )
    // Nothing else changed: the sources' other exits and every other node.
    const sources = [...new Set(before.map((e) => e.source))]

    for (const source of sources)
      expect(outgoingOf(made.copy.spec, source).length).toBe(outgoingOf(BIG.spec, source).length)

    expect(rest(made.copy.spec, [...sources, "look_up_account"])).toBe(rest(BIG.spec, sources))
    expect(made.copy.layout).toBe(BIG.layout)
  })

  it('"Add a lookup before it" on the start moves the start; a loop back to itself stays', () => {
    const spec: JsonObject = {
      entry: "ask",
      nodes: {
        ask: { type: "CONFIRM", edges: { yes: "done", no: "ask" } },
        done: { type: "COMPLETE" },
      },
    }
    const made = defined(
      insertNodeBefore({
        copy: { spec, layout: null },
        target: "ask",
        node: { type: "FETCH", id: "look" },
      }),
      "graph with a step inserted before ask",
    )

    expect(made.copy.spec.entry).toBe("look")
    expect(node(made.copy.spec, "ask").edges).toEqual({ yes: "done", no: "ask" })
    expect(
      insertNodeBefore({
        copy: { spec, layout: null },
        target: "nowhere",
        node: { type: "FETCH" },
      }),
    ).toBeNull()
  })
})

describe('the id rename ("For developers")', () => {
  it("keeps the step in its saved stage and its flow position, and renames every reference", () => {
    const layout: JsonObject = {
      nodes: { [RESPOND]: { flow: { x: 10, y: 20 } } },
      stages: [{ id: "stage_1", title: "Restart", nodes: ["other", RESPOND] }],
    }
    const next = renameNode({
      copy: { spec: BIG.spec, layout, scenarios: [] },
      from: RESPOND,
      to: "tell_it",
    })

    expect(asObject(next.layout?.nodes).tell_it).toEqual({ flow: { x: 10, y: 20 } })
    expect(
      defined(objectsAt(next.layout?.stages, "layout.stages")[0], "first stage").nodes,
    ).toEqual(["other", "tell_it"])
    expect(incomingOf(next.spec, "tell_it").length).toBe(incomingOf(BIG.spec, RESPOND).length)
    expect(RESPOND in nodes(next.spec)).toBe(false)
  })

  it("a layout without the step is returned as it is", () => {
    const layout: JsonObject = { nodes: {}, stages: [{ id: "s", title: "S", nodes: ["x"] }] }

    expect(
      renameNode({ copy: { spec: BIG.spec, layout, scenarios: [] }, from: RESPOND, to: "tell_it" })
        .layout,
    ).toBe(layout)
  })
})

describe("what the panel shows while typing", () => {
  const spec: JsonObject = { nodes: { a: { type: "RESPOND", title: "Explain" } } }
  const typed: NodeProperties = { label: "a", title: "Explain " }
  const fromDocument: NodeProperties = { label: "a", title: "Explain" }
  const held = (entry: Partial<Held> = {}) =>
    new Map([["a", { properties: typed, key: settingsKey(spec, "a"), problems: [], ...entry }]])

  it("the held copy while the document holds what it wrote (a typed space is kept)", () => {
    expect(shownProperties({ held: held(), nodeId: "a", spec, fromDocument })).toBe(typed)
  })

  it("the document once something else changed the node (undo, another tab)", () => {
    const undone: JsonObject = { nodes: { a: { type: "RESPOND", title: "Before" } } }

    expect(shownProperties({ held: held(), nodeId: "a", spec: undone, fromDocument })).toBe(
      fromDocument,
    )
    expect(liveHeld(held(), undone).size).toBe(0)
    expect(shownProperties({ held: new Map(), nodeId: "a", spec, fromDocument })).toBe(fromDocument)
  })

  it("fields that do not decode are problems while their copy is live", () => {
    const map = held({ problems: ["a.input: not JSON"] })

    expect(heldProblems(map, spec)).toEqual(["a.input: not JSON"])
    expect(heldProblems(map, { nodes: {} })).toEqual([])
    expect(liveHeld(map, spec)).toBe(map)
  })
})

describe("one undo step per node typed into", () => {
  const base = { pending: null, lastGroup: null, canUndo: true } as const

  it("the same group again folds into the last step; another group, none or nothing to undo records", () => {
    expect(stepOfCommit({ ...base, lastGroup: "panel:a", group: "panel:a" })).toBe("amend")
    expect(stepOfCommit({ ...base, lastGroup: "panel:a", group: "panel:b" })).toBe("record")
    expect(stepOfCommit({ ...base, lastGroup: "panel:a", group: undefined })).toBe("record")
    expect(stepOfCommit({ ...base, lastGroup: null, group: "panel:a" })).toBe("record")
    expect(stepOfCommit({ ...base, canUndo: false, lastGroup: "panel:a", group: "panel:a" })).toBe(
      "record",
    )
  })
  it("a second commit in the same gesture keeps the first one’s kind", () => {
    expect(
      stepOfCommit({ ...base, pending: "record", lastGroup: "panel:a", group: "panel:a" }),
    ).toBe("record")
    expect(stepOfCommit({ ...base, pending: "amend", group: undefined })).toBe("amend")
  })
})

describe("a line clicked on the canvas opens its way out in the panel", () => {
  it("the exit row and the group of branches are looked for, after anything more specific", () => {
    const selectors = fieldSelectors(["edges", "next"])

    expect(selectors).toContain('[data-testid="exit-row-next"]')
    expect(selectors).toContain('[data-testid="edge-next"]')
    expect(selectors.indexOf('[data-testid="exit-row-next"]')).toBeGreaterThan(
      selectors.indexOf('[data-field="edges.next"]'),
    )
    const deeper = fieldSelectors(["edges", "next", 0, "when"])

    expect(deeper.indexOf('[data-testid="exit-row-next"]')).toBeGreaterThan(0)
    expect(fieldSelectors(["input", "account_id"])).not.toContain(
      '[data-testid="exit-row-account_id"]',
    )
  })
})
