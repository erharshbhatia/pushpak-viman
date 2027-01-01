/**
 * Per-answer exits on CHOOSE and node titles: the document converters
 * round-trip both, handles show one exit per fixed answer, and `next` stops being required once
 * every answer has its own exit.
 */
import { describe, expect, it } from "vitest"

import { formsOf } from "@/entities/flow/model/catalog"
import { configuredExits, exitMeaning } from "@/entities/flow/model/catalog-exits"
import { documentToCanvas, nodeConfigOf, nodePropertiesOf } from "@/entities/flow/model/document"
import { answerExits, handleCatalog, handlesFor } from "@/entities/flow/model/handles"
import { labelOptions } from "@/pages/draft/model/editors/edges/labels"
import { NODE_EDITORS } from "@/pages/draft/ui/editors/registry"
import { defined } from "@/shared/lib/defined"
import { type JsonObject } from "@/shared/lib/json"

import { catalogFixture } from "./fixtures"

const catalog = catalogFixture()
const forms = formsOf(catalog)
const handles = handleCatalog(catalog.nodeTypes, catalog.subgraphs)

const DOCUMENT: JsonObject = {
  graph: { id: "picks", version: 1, kind: "ROOT", title: "Picks" },
  entry: "pick",
  nodes: {
    pick: {
      type: "CHOOSE",
      title: "Retry, change or stop?",
      prompt: "pick",
      choices: ["RETRY", "CHANGE", "STOP"],
      save_as: "ctx.choice",
      edges: { "choice.RETRY": "again", "choice.STOP": "stopped", next: "changed" },
    },
    again: { type: "COMPLETE", title: "Try again", outcome: "RETRIED" },
    changed: { type: "COMPLETE", outcome: "CHANGED" },
    stopped: { type: "COMPLETE", title: "Stop", outcome: "STOPPED" },
  },
}

describe("document ⇄ canvas with titles and per-answer exits", () => {
  it("draws one edge per answer exit, from a handle named by the label", () => {
    const { edges } = documentToCanvas({ spec: DOCUMENT, layout: null, forms })
    const fromPick = edges.filter((e) => e.source === "pick").map((e) => [e.sourceHandle, e.target])

    expect(fromPick).toEqual([
      ["choice.RETRY", "again"],
      ["choice.STOP", "stopped"],
      ["next", "changed"],
    ])
  })

  it("carries the title through the editor round trip (config ⇄ properties)", () => {
    const plan = forms.CHOOSE ?? []
    const { config } = nodeConfigOf(
      nodePropertiesOf({ id: "pick", config: { title: "Ask", choices: ["A"] }, plan }),
      plan,
    )

    expect(config.title).toBe("Ask")
    const renamed = nodePropertiesOf({
      id: "pick",
      config: { ...config, title: "Ask again" },
      plan,
    })

    expect(renamed.title).toBe("Ask again")
    expect(renamed.label).toBe("pick")
  })
})

describe("per-answer exits", () => {
  it("derives one exit per fixed answer, from a list or the list as JSON text", () => {
    expect(answerExits(["A", "B"])).toEqual(["choice.A", "choice.B"])
    expect(answerExits('["A", "B"]')).toEqual(["choice.A", "choice.B"])
    expect(answerExits("ctx.items")).toEqual([])
    expect(answerExits(null)).toEqual([])
  })

  it("are configured exits of a CHOOSE card, explained in plain words", () => {
    const { nodes } = documentToCanvas({ spec: DOCUMENT, layout: null, forms })
    const pick = defined(
      nodes.find((n) => n.id === "pick"),
      "node pick",
    )

    expect(configuredExits(pick.data.properties)).toEqual([
      "choice.RETRY",
      "choice.CHANGE",
      "choice.STOP",
    ])
    expect(exitMeaning({ label: "choice.STOP", type: "CHOOSE" })).toBe(
      'the customer picked the answer "STOP"',
    )
    expect(exitMeaning({ label: "next", type: "CHOOSE" })).toBe(
      "the customer picked an answer that has no exit of its own",
    )
  })

  it("keep `next` required until every answer has its own exit", () => {
    const answers = ["choice.A", "choice.B"]
    const required = (used: string[], compact: boolean) =>
      handlesFor({
        catalog: handles,
        type: "CHOOSE",
        subgraphRef: undefined,
        usedLabels: used,
        compact,
        configured: answers,
      }).find((h) => h.label === "next")?.required

    expect(required([], true)).toBe(true)
    expect(required(["choice.A"], true)).toBe(true)
    expect(required(["choice.A", "choice.B", "next"], true)).toBe(false)
    expect(required(["choice.A", "choice.B"], false)).toBe(false)
    // Compact and unused: the "any other answer" exit is not drawn at all.
    expect(required(["choice.A", "choice.B"], true)).toBeUndefined()
    const compact = handlesFor({
      catalog: handles,
      type: "CHOOSE",
      subgraphRef: undefined,
      usedLabels: [],
      compact: true,
      configured: answers,
    }).map((h) => h.label)

    expect(compact).toEqual(["next", "choice.A", "choice.B"])
  })

  it("are offered by the CHOOSE editor and the edge editor, fixed choices only", () => {
    const choose = NODE_EDITORS.CHOOSE

    expect(
      choose.edgeLabels?.({ choices: ["A", "B"], extra_options: [{ id: "none", label: "x" }] }),
    ).toEqual(["choice.A", "choice.B", "option.none"])
    expect(choose.edgeLabels?.({ options: "ctx.items", choices: null })).toEqual([])
    const options = labelOptions({
      type: "CHOOSE",
      config: { choices: ["A", "B"] },
      usedLabels: ["choice.A", "choice.B"],
      nodeTypes: catalog.nodeTypes,
      subgraphs: [],
      definition: choose,
    })

    expect(options.find((o) => o.label === "next")?.required).toBe(false)
    expect(options.map((o) => o.label)).toEqual(expect.arrayContaining(["choice.A", "choice.B"]))
  })
})
