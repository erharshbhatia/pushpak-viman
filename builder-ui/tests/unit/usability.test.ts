/** Small rules of the builder: captions, status lines, parameter kinds, rule tables, new graphs. */
import { describe, expect, it } from "vitest"

import type { BuilderCatalog, NodeTypeInfo } from "@/entities/flow/model/catalog"
import { paletteCaption } from "@/entities/flow/model/palette"
import { numberFromText, paramFromText, paramKind } from "@/entities/flow/model/sections"
import { typeGroups } from "@/features/flow-canvas/model/exit-choices"
import { isNodeId, startFromNode } from "@/features/start-workflow/model/new-graph"
import { canvasStatus } from "@/pages/draft/model/canvas-status"
import {
  policyTable,
  withOutput,
  withoutColumn,
  withTable,
} from "@/pages/draft/model/settings/policy-table"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

import { catalogFixture } from "./fixtures"

const catalog: { nodeTypes: NodeTypeInfo[] } = { nodeTypes: catalogFixture().nodeTypes }
const info = (type: string) =>
  defined(
    catalog.nodeTypes.find((t) => t.type === type),
    `catalog node type ${type}`,
  )

describe("palette captions are tooltips, never node data", () => {
  it("describes edges; SUBGRAPH is not called a sink", () => {
    expect(paletteCaption(info("SET"))).toBe("edges: next")
    expect(paletteCaption(info("COMPLETE"))).toBe("ends the graph (no edges)")
    expect(paletteCaption(info("SUBGRAPH"))).toBe("edges: one per outcome of the graph it calls")
    expect(paletteCaption(info("SUBGRAPH"))).not.toContain("sink")
    expect(paletteCaption(info("AGENT"))).toBe("edges: error, next")
    expect(paletteCaption({ ...info("AGENT"), runnable: false })).toBe(
      "No executor in this engine release; edges: error, next",
    )
  })

  it("the palette shows the caption as a tooltip after the type and purpose (the flow palette)", () => {
    const forms: BuilderCatalog["forms"] = Object.fromEntries(
      catalog.nodeTypes.map((t) => [t.type, { schema: {}, uischema: {}, fields: [] }]),
    )
    const builder: BuilderCatalog = { ...catalog, forms, subgraphs: [] }
    const items = typeGroups(builder, true).flatMap(([, list]) => list)

    expect(items).toHaveLength(catalog.nodeTypes.length)

    for (const item of items) {
      expect(item.tip.startsWith(item.type)).toBe(true)
      expect(item.tip).toContain(`\n${paletteCaption(info(item.type))}`)
      expect(item.title).not.toContain("edges:")
    }
  })
})

describe("canvas status line recounts", () => {
  it("says how many steps, never nodes, edges or layout", () => {
    expect(canvasStatus({ nodes: 68, edges: 123, autoPlaced: 68 })).toBe("68 steps")
    expect(canvasStatus({ nodes: 1, edges: 0, autoPlaced: null })).toBe("1 step")
    expect(canvasStatus({ nodes: 0, edges: 0, autoPlaced: 0 })).toBe("No steps yet")
  })
})

describe("params keep their kind", () => {
  it("a number param is a number even before a value is typed", () => {
    // Choosing "number" on a new (empty) param used to store '' and fall back to string.
    expect(paramFromText("", "number")).toBe(0)
    expect(paramKind(paramFromText("", "number"))).toBe("number")
    expect(paramFromText("3", "number")).toBe(3)
    expect(paramFromText("x", "number")).toBe(0)
    expect(paramFromText("-", "number")).toBe(0)
    expect(numberFromText("-")).toBeNull()
    expect(numberFromText("2.5")).toBe(2.5)
  })

  it("booleans and strings keep theirs; changing kind converts the value", () => {
    expect(paramFromText("", "boolean")).toBe(false)
    expect(paramFromText("true", "boolean")).toBe(true)
    expect(paramKind(paramFromText("", "boolean"))).toBe("boolean")
    expect(paramFromText("3", "string")).toBe("3")
    expect(paramFromText(String(true), "number")).toBe(0)
  })
})

describe("policy outputs and their rules stay in step", () => {
  const seeded: JsonObject = {
    output: { result: { type: "bool", required: true } },
    rules: [{ id: "R1", when: "true", then: { result: true } }],
    on_unknown: { result: false },
  }

  it("renaming an output renames it in every rule and in on_unknown", () => {
    const next = withOutput({
      policy: seeded,
      output: { locked: { type: "bool", required: true } },
      change: {
        kind: "rename",
        from: "result",
        to: "locked",
      },
    })

    expect(next.rules).toEqual([{ id: "R1", when: "true", then: { locked: true } }])
    expect(next.on_unknown).toEqual({ locked: false })
    expect(policyTable(next).undeclared).toEqual([])
  })

  it("removing an output removes its key everywhere", () => {
    const next = withOutput({
      policy: seeded,
      output: {},
      change: { kind: "remove", name: "result" },
    })

    expect(next.rules).toEqual([{ id: "R1", when: "true", then: {} }])
    expect(next.on_unknown).toEqual({})
    expect(policyTable(next).columns).toEqual([])
  })

  it("a type change leaves the rules alone", () => {
    const output = { result: { type: "string", required: true } }

    expect(withOutput({ policy: seeded, output })).toEqual({ ...seeded, output })
  })

  it("an undeclared then key is listed, and can be removed from every rule", () => {
    const stray: JsonObject = { ...seeded, output: {} }
    const table = policyTable(stray)

    expect(table.undeclared).toEqual(["result"])
    const cleaned = withTable(stray, withoutColumn(table, "result"))

    expect(cleaned.rules).toEqual([{ id: "R1", when: "true", then: {} }])
    expect(cleaned.on_unknown).toEqual({})
  })
})

describe("a new graph can start from one named node", () => {
  const rootSkeleton: JsonObject = {
    graph: { id: "g", version: 1, kind: "ROOT", title: "G" },
    intents: [{ id: "G_REQUEST", description: "G", examples: { en: ["g"] } }],
    entry: "reply",
    defaults: { prompt_ttl: "24h", on_prompt_expired: "done" },
    nodes: {
      reply: { type: "RESPOND", message: "reply", edges: { next: "done" } },
      done: { type: "COMPLETE", outcome: "DONE" },
    },
    responses: { reply: { mode: "TEMPLATE", text: { en: { default: "G" } } } },
  }

  it("replaces the placeholder nodes and response, keeps the rest", () => {
    const doc = startFromNode({ skeleton: rootSkeleton, nodeId: "ask_instance", type: "COLLECT" })

    expect(doc.entry).toBe("ask_instance")
    expect(doc.nodes).toEqual({ ask_instance: { type: "COLLECT" } })
    expect(doc).not.toHaveProperty("responses")
    expect(doc.defaults).toEqual({ prompt_ttl: "24h" })
    expect(doc.intents).toEqual(rootSkeleton.intents)
    expect(doc.graph).toEqual(rootSkeleton.graph)
  })

  it("works for a subgraph skeleton", () => {
    const sub: JsonObject = {
      graph: { id: "s", version: 1, kind: "SUBGRAPH", title: "S" },
      interface: { inputs: {}, outputs: {}, outcomes: ["DONE"] },
      entry: "done",
      nodes: { done: { type: "COMPLETE", outcome: "DONE" } },
    }
    const doc = startFromNode({ skeleton: sub, nodeId: "start", type: "RESPOND" })

    expect(doc).toEqual({ ...sub, entry: "start", nodes: { start: { type: "RESPOND" } } })
  })

  it("checks the node id like the node editor does", () => {
    expect(isNodeId("start")).toBe(true)
    expect(isNodeId("Start")).toBe(false)
    expect(isNodeId("1st")).toBe(false)
    expect(isNodeId("")).toBe(false)
  })
})
