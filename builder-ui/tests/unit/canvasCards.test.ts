/**
 * Story cards that read right on a big flow: names for untitled steps and
 * no two alike, one wording for a wait, and a status line in steps.
 */
import { fileURLToPath } from "node:url"

import { describe, expect, it } from "vitest"

import { formsOf } from "@/entities/flow/model/catalog"
import { documentToCanvas } from "@/entities/flow/model/document"
import { storyDoc, storyOf } from "@/entities/flow/model/story"
import { vocabularyFrom } from "@/entities/flow/model/vocabulary"
import { canvasStatus } from "@/pages/draft/model/canvas-status"
import { defined } from "@/shared/lib/defined"

import { catalogFixture, graphFixture, parseGraphFixture } from "./fixtures"
import { cardContext, cardNames } from "./support/card-context"
import { liveCatalogAt } from "./support/catalog-readers"
import { readJsonFile } from "./support/json"

const fixtures = fileURLToPath(new URL("../fixtures/", import.meta.url))
const live = liveCatalogAt(readJsonFile(`${fixtures}editor-catalog.json`))
const maintenance = parseGraphFixture(
  readJsonFile(`${fixtures}audit/maintenance_wait.json`),
  "maintenance_wait",
)
const catalog = catalogFixture()
const forms = formsOf(catalog)
const words = vocabularyFrom({ ...live, subgraphs: catalog.subgraphs })

const node = (id: string, type: string, properties: Record<string, unknown> = {}) => ({
  id,
  type,
  position: { x: 0, y: 0 },
  data: { type, properties: { label: id, ...properties } },
})

describe("names of untitled steps", () => {
  // The rules are in `entities/flow/model/node-names.ts`; the canvas uses them for cards and
  // loop tags.
  it("reads an id a person chose when the step only says its kind; never a generated id", () => {
    const names = cardNames(
      [node("check_lock", "BRANCH"), node("branch_1a2b3c4d", "BRANCH")],
      cardContext({}, forms, words),
    )

    expect(names.get("check_lock")).toBe("Check lock")
    expect(names.get("branch_1a2b3c4d")).not.toMatch(/1a2b3c4d|branch/i)
  })

  it("a generated id falls back to what the step does", () => {
    const story = storyOf({
      node: { id: "respond_1a2b3c4d", type: "RESPOND", config: {} },
      doc: storyDoc({}, words),
      vocabulary: words,
    })

    expect(story.title).toBe("Reply to the customer")
  })

  it("restart_instance: no two cards share a name, though it repeats many kinds of step", () => {
    const restart = graphFixture("restart_instance")
    const { nodes } = documentToCanvas({ spec: restart.spec, layout: restart.layout, forms })
    const names = [...cardNames(nodes, cardContext(restart.spec, forms, words)).values()]

    expect(new Set(names).size).toBe(names.length)
    expect(names).not.toContain("Reply to the customer")
  })

  it('untitled steps with the same name are told apart: the second gets "(2)"', () => {
    const names = cardNames(
      [node("respond_1", "RESPOND"), node("respond_2", "RESPOND"), node("respond_3", "RESPOND")],
      cardContext({}, forms, words),
    )
    const shown = [...names.values()]

    expect(new Set(shown).size).toBe(3)
    expect(shown[1]).toBe(`${shown[0]} (2)`)
    expect(shown[2]).toBe(`${shown[0]} (3)`)
  })
})

describe("cards on the maintenance flow", () => {
  it("a wait’s card says what it waits for in the catalog’s words, also when it has no name", () => {
    const doc = storyDoc(maintenance.spec, words)
    const story = storyOf({
      node: { id: "wait_9f8e7d6c", type: "WAIT_EVENT", config: { source: "maintenance" } },
      doc,
      vocabulary: words,
    })
    const title = defined(
      defined(
        live.eventSources.find((s) => s.name === "maintenance"),
        "maintenance event source",
      ).title,
      "title of the maintenance event source",
    )

    expect(defined(story.lines[0], "first story line").text).toBe(`Waits for: ${title}`)
    expect(story.title.toLowerCase()).toBe(`wait for ${title.toLowerCase()}`)
    const timer = storyOf({
      node: { id: "timer_9f8e7d6c", type: "WAIT_TIMER", config: {} },
      doc,
      vocabulary: words,
    })

    expect(timer.title).toBe("Wait for a time")
  })
})

describe("status line", () => {
  it("counts steps only", () => {
    expect(canvasStatus({ nodes: 28, edges: 46, autoPlaced: 28 })).toBe("28 steps")
    expect(canvasStatus({ nodes: 28, edges: 46, autoPlaced: 28 })).not.toMatch(
      /node|edge|laid out|layout/,
    )
  })
})
