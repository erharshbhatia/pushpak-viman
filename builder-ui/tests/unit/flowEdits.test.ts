/**
 * The flow canvas's edits as pure document edits (`entities/flow/model/flow-edits.ts`), the placed
 * positions over the computed layout (`features/flow-canvas/model/positions.ts`) and the ways out a step offers
 * (`features/flow-canvas/model/exit-choices.ts`). The round trip on every stored graph: each edit changes only what
 * it is for, a move or a tidy up never changes the spec (so never the checksum), and reading
 * and writing a node's exits changes nothing.
 */
import { describe, expect, it } from "vitest"

import { formsOf } from "@/entities/flow/model/catalog"
import {
  addNextNode,
  addNode,
  clearFlowPositions,
  connectExit,
  copyOf,
  deleteNodes,
  edgesJson,
  exitOfEdgeId,
  exitTarget,
  flowPositions,
  incomingOf,
  moveNodes,
  newNodeId,
  outgoingOf,
  pasteCopied,
  removeExits,
  retargetExits,
  setNodeTitle,
  withFlowPositions,
  withOutgoing,
  type FlowCopy,
} from "@/entities/flow/model/flow-edits"
import { vocabularyFrom } from "@/entities/flow/model/vocabulary"
import { arrange } from "@/features/flow-canvas/model/arrange"
import { exitChoices, hasExits, typeGroups } from "@/features/flow-canvas/model/exit-choices"
import { drawnPositions, ownerOf, pinLaid } from "@/features/flow-canvas/model/positions"
import { defined } from "@/shared/lib/defined"
import { asObject, canonical, type JsonObject } from "@/shared/lib/json"

import { editorCatalogFixture } from "./editorFixtures"
import { catalogFixture, graphFixture, graphFixtures } from "./fixtures"

const catalog = catalogFixture()
const forms = formsOf(catalog)
const ALL = graphFixtures()
const BIG = graphFixture("restart_instance")
const editor = editorCatalogFixture()
const vocabulary = vocabularyFrom({
  tools: editor.tools,
  types: editor.types,
  subgraphs: catalog.subgraphs,
  eventSources: editor.eventSources,
})

const nodes = (spec: JsonObject) => asObject(spec.nodes)
const node = (spec: JsonObject, id: string) => asObject(nodes(spec)[id])

/** The spec with these nodes (and `entry`, when asked) left out: "nothing else changed". */
function rest(spec: JsonObject, ids: readonly string[], withoutEntry = false): string {
  const kept = Object.fromEntries(Object.entries(nodes(spec)).filter(([id]) => !ids.includes(id)))
  const { entry: _e, ...others } = spec

  return canonical({ ...(withoutEntry ? others : spec), nodes: kept })
}

function small(): FlowCopy {
  return {
    spec: {
      graph: { id: "g", version: 1, kind: "ROOT" },
      entry: "ask",
      defaults: { on_prompt_expired: "done" },
      nodes: {
        ask: {
          type: "CONFIRM",
          prompt: "q",
          edges: { yes: "tell", no: "done", exhausted: "done" },
        },
        tell: { type: "RESPOND", title: "Tell the plan", message: "m", edges: { next: "done" } },
        pick: {
          type: "BRANCH",
          edges: {
            next: [
              { to: "tell", when: "ctx.a", note: "kept" },
              { to: "done", when: null },
            ],
          },
        },
        done: { type: "COMPLETE", outcome: "DONE" },
      },
      responses: {},
    },
    layout: {
      format: "workflowbuilder-sdk/1",
      direction: "DOWN",
      nodes: { ask: { x: 10, y: 20 } },
    },
  }
}

describe("flow positions live in the layout only", () => {
  it("moves keep the spec, and the old canvas’s x/y next to them", () => {
    const copy = small()
    const moved = moveNodes(copy, new Map([["ask", { x: 100.4, y: 50.6 }]]))

    expect(moved.spec).toBe(copy.spec)
    expect(asObject(moved.layout?.nodes).ask).toEqual({ x: 10, y: 20, flow: { x: 100, y: 51 } })
    expect(flowPositions(moved.layout)).toEqual(new Map([["ask", { x: 100, y: 51 }]]))
  })

  it("a first position makes a layout when there is none", () => {
    const layout = withFlowPositions(null, new Map([["a", { x: 1, y: 2 }]]))

    expect(layout).toEqual({
      format: "workflowbuilder-sdk/1",
      direction: "DOWN",
      nodes: { a: { flow: { x: 1, y: 2 } } },
    })
  })

  it("tidy up forgets every flow position and keeps the rest", () => {
    const copy = moveNodes(
      small(),
      new Map([
        ["ask", { x: 1, y: 1 }],
        ["tell", { x: 2, y: 2 }],
      ]),
    )
    const cleared = clearFlowPositions(copy.layout)

    expect(flowPositions(cleared).size).toBe(0)
    expect(asObject(cleared?.nodes)).toEqual({ ask: { x: 10, y: 20 } })
    expect(clearFlowPositions(null)).toBeNull()
    const untouched = small().layout

    expect(clearFlowPositions(untouched)).toBe(untouched)
  })
})

describe("exits: read and written through the outgoing model", () => {
  it.each(ALL.map((g) => [g.graph_id, g] as const))(
    "%s: reading and writing every node’s exits changes nothing",
    (_, g) => {
      let spec = g.spec

      for (const id of Object.keys(nodes(g.spec))) {
        if (!("edges" in node(g.spec, id))) continue

        spec = withOutgoing({ spec, nodeId: id, labels: outgoingOf(spec, id) })
      }

      expect(canonical(spec)).toBe(canonical(g.spec))
    },
  )

  it("edge ids name exits, dotted labels and list entries included", () => {
    expect(exitOfEdgeId({ source: "ask", edgeId: "ask--yes--0" })).toEqual({
      label: "yes",
      index: 0,
    })
    expect(exitOfEdgeId({ source: "act", edgeId: "act--business_error.NOT_FOUND--2" })).toEqual({
      label: "business_error.NOT_FOUND",
      index: 2,
    })
    expect(exitOfEdgeId({ source: "ask", edgeId: "tell--next--0" })).toBeNull()
    expect(exitOfEdgeId({ source: "ask", edgeId: "ask--next" })).toBeNull()
  })

  it("a free exit connects; a used one replaces or adds a condition, never two plain targets", () => {
    const { spec } = small()

    expect(
      node(connectExit({ spec, source: "ask", label: "error", target: "tell" }), "ask").edges,
    ).toEqual({
      yes: "tell",
      no: "done",
      exhausted: "done",
      error: "tell",
    })
    expect(
      node(connectExit({ spec, source: "tell", label: "next", target: "ask" }), "tell").edges,
    ).toEqual({ next: "ask" })
    expect(
      node(
        connectExit({ spec, source: "tell", label: "next", target: "ask", choice: "condition" }),
        "tell",
      ).edges,
    ).toEqual({
      next: [{ to: "ask", when: "" }, { to: "done" }],
    })
    expect(connectExit({ spec, source: "tell", label: "next", target: "nowhere" })).toBe(spec)
    expect(exitTarget({ spec, source: "ask", label: "no" })).toBe("done")
    expect(exitTarget({ spec, source: "ask", label: "error" })).toBeNull()
  })

  it("moving a line sends every exit it carries; a list keeps its conditions and other keys", () => {
    const { spec } = small()
    const moved = retargetExits({
      spec,
      source: "ask",
      edgeIds: ["ask--no--0", "ask--exhausted--0"],
      to: "tell",
    })

    expect(node(moved, "ask").edges).toEqual({ yes: "tell", no: "tell", exhausted: "tell" })
    const list = retargetExits({ spec, source: "pick", edgeIds: ["pick--next--0"], to: "ask" })

    expect(node(list, "pick").edges).toEqual({
      next: [
        { to: "ask", when: "ctx.a", note: "kept" },
        { to: "done", when: null },
      ],
    })
    expect(rest(moved, ["ask"])).toBe(rest(spec, ["ask"]))
  })

  it("removing exits: a label goes, a list keeps its other branches, the edges key stays", () => {
    const { spec } = small()

    expect(
      node(removeExits({ spec, source: "ask", edgeIds: ["ask--yes--0"] }), "ask").edges,
    ).toEqual({
      no: "done",
      exhausted: "done",
    })
    expect(
      node(removeExits({ spec, source: "pick", edgeIds: ["pick--next--0"] }), "pick").edges,
    ).toEqual({
      next: [{ to: "done", when: null }],
    })
    expect(
      node(removeExits({ spec, source: "tell", edgeIds: ["tell--next--0"] }), "tell").edges,
    ).toEqual({})
    expect(edgesJson([])).toEqual({})
  })
})

describe("nodes: add, delete, copy, name", () => {
  it("a new node gets an id as a save would: its name, else <type>_<n>; a fixed id when free", () => {
    const { spec } = small()

    expect(newNodeId(spec, { type: "CHOOSE" })).toBe("choose_1")
    expect(newNodeId(spec, { type: "RESPOND", title: "Tell the plan" })).toBe("tell_the_plan")
    expect(newNodeId(spec, { type: "COMPLETE", id: "done" })).toBe("complete_1")
    expect(newNodeId(spec, { type: "COMPLETE", id: "conversation_ended" })).toBe(
      "conversation_ended",
    )
  })

  it("adding a node touches nothing else; the first node of an empty graph is the start", () => {
    const copy = small()
    const added = addNode(copy, { type: "CHOOSE", at: { x: 5, y: 6 } })

    expect(added.id).toBe("choose_1")
    expect(node(added.copy.spec, "choose_1")).toEqual({ type: "CHOOSE" })
    expect(rest(added.copy.spec, ["choose_1"])).toBe(canonical(copy.spec))
    expect(flowPositions(added.copy.layout).get("choose_1")).toEqual({ x: 5, y: 6 })

    const empty = { spec: { graph: { id: "e" }, nodes: {} }, layout: null }
    const first = addNode(empty, { type: "COLLECT", at: { x: 0, y: 0 } })

    expect(first.copy.spec.entry).toBe("collect_1")
  })

  it('"What happens next?" adds the step and connects the way out to it', () => {
    const made = addNextNode({
      copy: small(),
      node: { type: "INFORM", at: { x: 0, y: 0 } },
      from: { source: "tell", label: "next" },
    })

    expect(node(made.copy.spec, "tell").edges).toEqual({ next: "inform_1" })
    const branch = addNextNode({
      copy: small(),
      node: { type: "INFORM", at: { x: 0, y: 0 } },
      from: { source: "tell", label: "next", choice: "condition" },
    })

    expect(node(branch.copy.spec, "tell").edges).toEqual({
      next: [{ to: "inform_1", when: "" }, { to: "done" }],
    })
  })

  it('"+ new step here" from a panel: the step added, then the way out it was chosen from joined to it, from the latest copy', () => {
    const copy = small()
    const added = addNode(copy, { type: "INFORM", title: "Tell more" })
    const joined = withOutgoing({
      spec: added.copy.spec,
      nodeId: "tell",
      labels: outgoingOf(added.copy.spec, "tell").map((g) =>
        g.label === "next" ? Object.assign(g, { targets: [{ to: added.id }] }) : g,
      ),
    })

    expect(node(joined, "tell").edges).toEqual({ next: added.id })
    expect(node(joined, added.id)).toMatchObject({ type: "INFORM" })
    // nothing else changed
    expect(rest(joined, ["tell", added.id])).toBe(rest(copy.spec, ["tell"]))
  })

  it("deleting drops the edges into the node and reports them; with reconnect they move", () => {
    const copy = moveNodes(small(), new Map([["tell", { x: 1, y: 1 }]]))

    expect(incomingOf(copy.spec, "tell")).toEqual([
      { source: "ask", label: "yes" },
      { source: "pick", label: "next" },
    ])
    const left = deleteNodes({ copy, ids: ["tell"] })

    expect(nodes(left.copy.spec).tell).toBeUndefined()
    expect(node(left.copy.spec, "ask").edges).toEqual({ no: "done", exhausted: "done" })
    expect(node(left.copy.spec, "pick").edges).toEqual({ next: [{ to: "done", when: null }] })
    expect(left.broken).toEqual(
      new Map([
        ["ask", ["yes"]],
        ["pick", ["next"]],
      ]),
    )
    expect(asObject(left.copy.layout?.nodes).tell).toBeUndefined()
    expect(rest(left.copy.spec, ["tell", "ask", "pick"])).toBe(
      rest(copy.spec, ["tell", "ask", "pick"]),
    )

    const moved = deleteNodes({ copy, ids: ["tell"], reconnectTo: "done" })

    expect(node(moved.copy.spec, "ask").edges).toEqual({
      yes: "done",
      no: "done",
      exhausted: "done",
    })
    expect(moved.broken.size).toBe(0)
  })

  it("deleting the start moves it to the first node left", () => {
    const gone = deleteNodes({ copy: small(), ids: ["ask"] })

    expect(gone.copy.spec.entry).toBe("tell")
    const same = small()

    expect(deleteNodes({ copy: same, ids: ["nowhere"] }).copy).toBe(same)
  })

  it('copy and paste: "<name> (copy)", an id from it, the settings, no exits', () => {
    const copy = small()
    const clip = defined(
      copyOf({ copy, nodeId: "tell", forms, at: { x: 0, y: 0 }, name: "Tell the plan" }),
      "copy of tell",
    )
    const once = pasteCopied({
      copy,
      clip,
      at: { x: 40, y: 40 },
      forms,
      takenNames: new Set(["Tell the plan"]),
    })

    expect(once.id).toBe("tell_the_plan_copy")
    expect(node(once.copy.spec, once.id)).toEqual({
      type: "RESPOND",
      title: "Tell the plan (copy)",
      message: "m",
    })
    const twice = pasteCopied({
      copy: once.copy,
      clip,
      at: { x: 80, y: 80 },
      forms,
      takenNames: new Set(["Tell the plan", "Tell the plan (copy)"]),
    })

    expect(node(twice.copy.spec, twice.id).title).toBe("Tell the plan (copy 2)")
    expect(rest(twice.copy.spec, [once.id, twice.id])).toBe(canonical(copy.spec))
  })

  it("the name is the node’s title; a blank one removes it", () => {
    const { spec } = small()

    expect(node(setNodeTitle({ spec, nodeId: "ask", title: "  Ask to go on " }), "ask").title).toBe(
      "Ask to go on",
    )
    expect("title" in node(setNodeTitle({ spec, nodeId: "tell", title: " " }), "tell")).toBe(false)
    expect(setNodeTitle({ spec, nodeId: "nowhere", title: "x" })).toBe(spec)
  })
})

describe("round trip on every stored graph: each edit changes only what it is for", () => {
  it.each(ALL.map((g) => [g.graph_id, g] as const))("%s", (_, g) => {
    const copy: FlowCopy = { spec: g.spec, layout: g.layout }
    const ids = Object.keys(nodes(g.spec))
    const first = defined(ids[0], "first id")
    const withExit = defined(
      ids.find((id) => outgoingOf(g.spec, id).length > 0),
      "step with an exit",
    )

    // Moves and tidy up: the spec is the same object, so the same checksum.
    const moved = moveNodes(copy, new Map(ids.map((id, i) => [id, { x: i * 10, y: i }])))

    expect(moved.spec).toBe(g.spec)
    expect(moveNodes(copy, new Map())).toBe(copy)
    expect(canonical(asObject(clearFlowPositions(moved.layout)?.nodes))).toBe(
      canonical(asObject(g.layout?.nodes)),
    )

    // Connect, remove, retarget: only the source node changes.
    const label = defined(outgoingOf(g.spec, withExit)[0], "first exit").label
    const connected = connectExit({ spec: g.spec, source: withExit, label, target: first })

    expect(rest(connected, [withExit])).toBe(rest(g.spec, [withExit]))
    const removed = removeExits({
      spec: g.spec,
      source: withExit,
      edgeIds: [`${withExit}--${label}--0`],
    })

    expect(rest(removed, [withExit])).toBe(rest(g.spec, [withExit]))

    // Add and name: only the new or named node changes.
    const added = addNode(copy, { type: "INFORM", at: { x: 0, y: 0 } })

    expect(rest(added.copy.spec, [added.id])).toBe(canonical(g.spec))
    expect(rest(setNodeTitle({ spec: g.spec, nodeId: first, title: "A name" }), [first])).toBe(
      rest(g.spec, [first]),
    )

    // Delete: the node, and the exits into it; the start moves only when it was the start.
    const victim = defined(ids[ids.length - 1], "last step")
    const sources = new Set(incomingOf(g.spec, victim).map((e) => e.source))
    const deleted = deleteNodes({ copy, ids: [victim] })

    expect(rest(deleted.copy.spec, [victim, ...sources], g.spec.entry === victim)).toBe(
      rest(g.spec, [victim, ...sources], g.spec.entry === victim),
    )
  })
})

describe("placed steps over the computed layout", () => {
  it("stored positions win, markers follow their step, nothing lands on another step", async () => {
    const arranged = await arrange({
      spec: BIG.spec,
      vocabulary,
      options: { showAll: false, rows: 1 },
    })
    const laid = arranged.laid
    const drawn = drawnPositions(laid)
    const [firstStep, secondStep] = [...drawn.keys()]
    const a = defined(firstStep, "first drawn step")
    const b = defined(secondStep, "second drawn step")
    const stored = new Map([
      [a, { x: 5000, y: 3000 }],
      [b, { x: -400, y: -200 }],
    ])
    const pinned = pinLaid({ laid, model: arranged.model, stored })

    expect(pinned.nodes.get(a)).toMatchObject({ x: 5000, y: 3000 })
    expect(pinned.nodes.get(b)).toMatchObject({ x: -400, y: -200 })
    expect(pinned.x0).toBeLessThanOrEqual(-400)
    expect(pinned.rows).toEqual([])

    // Every line still has both ends drawn.
    for (const r of pinned.edges) {
      expect(pinned.nodes.has(r.edge.source)).toBe(true)
      expect(pinned.nodes.has(r.edge.target)).toBe(true)
    }

    // A marker next to `a` moved with it.
    for (const [id, p] of laid.nodes) {
      if (ownerOf(id) !== a) continue

      const q = defined(pinned.nodes.get(id), `pinned position of ${id}`)

      expect(q.x - p.x).toBeCloseTo(
        5000 - defined(laid.nodes.get(a), `laid-out position of ${a}`).x,
        5,
      )
    }

    expect(pinLaid({ laid, model: arranged.model, stored: new Map() })).toBe(laid)
  })

  it("a step without a position lands next to the step that leads to it, on nothing", async () => {
    const arranged = await arrange({
      spec: BIG.spec,
      vocabulary,
      options: { showAll: false, rows: 1 },
    })
    const drawn = drawnPositions(arranged.laid)
    const missing = defined([...drawn.keys()][5], "sixth drawn step")

    drawn.delete(missing)
    const pinned = pinLaid({ laid: arranged.laid, model: arranged.model, stored: drawn })
    const p = defined(pinned.nodes.get(missing), `pinned position of ${missing}`)

    for (const [id, q] of pinned.nodes) {
      if (id === missing || (q.node.kind !== "step" && q.node.kind !== "end")) continue

      const apart = p.x + p.w <= q.x || q.x + q.w <= p.x || p.y + p.h <= q.y || q.y + q.h <= p.y

      expect(apart, `${missing} on ${id}`).toBe(true)
    }
  })
})

describe("the ways out a step offers", () => {
  it("a question’s answers, then every other way out; an ending has none", () => {
    const { spec } = small()
    const usual = exitChoices({ spec, stepId: "ask", catalog }).map((c) => c.label)

    expect(usual).toEqual(expect.arrayContaining(["yes", "no", "exhausted"]))
    const all = exitChoices({ spec, stepId: "ask", catalog, all: true }).map((c) => c.label)

    expect(all.length).toBeGreaterThan(usual.length)
    expect(all).toContain("error")
    expect(
      exitChoices({ spec, stepId: "ask", catalog }).find((c) => c.label === "no")?.target,
    ).toBe("done")
    expect(hasExits({ spec, stepId: "done", catalog })).toBe(false)
    expect(hasExits({ spec, stepId: "tell", catalog })).toBe(true)
  })

  it("the kinds of step to add, runnable ones only unless asked", () => {
    const groups = typeGroups(catalog)
    const types = groups.flatMap(([, items]) => items.map((i) => i.type))

    expect(types).toContain("COLLECT")

    for (const t of catalog.nodeTypes.filter((n) => !n.runnable))
      expect(types).not.toContain(t.type)
  })
})
