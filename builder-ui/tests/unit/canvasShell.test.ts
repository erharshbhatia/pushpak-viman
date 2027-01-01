/**
 * The canvas shell and story cards: the pure rules behind undo/redo, plain exits in
 * business order, card content and geometry, safe connections (never `next: [{to}, {to}]`),
 * copy/paste, and review aids in the layout.
 */
import { describe, expect, it } from "vitest"

import type { CanvasNode } from "@/entities/flow/model/canvas-node"
import {
  cardGeometry,
  CARD_HEADER,
  CARD_MIN_WIDTH,
  type ExitInput,
} from "@/entities/flow/model/card"
import { copyName, nameOfCopied, copyNode, pasteNode } from "@/entities/flow/model/clipboard"
import { canFire, exitText, orderExits } from "@/entities/flow/model/exit-plan"
import { storyDoc, storyOf, type StoryVocabulary } from "@/entities/flow/model/story"
import { toolWords, vocabularyFrom } from "@/entities/flow/model/vocabulary"
import { durationText, firstChars, humanise, humaniseTool, wrap } from "@/entities/flow/model/words"
import { canRedo, canUndo, record, redo, startHistory, undo } from "@/pages/draft/model/history"
import { defined } from "@/shared/lib/defined"

import { editorCatalogFixture } from "./editorFixtures"
import { catalogFixture } from "./fixtures"

const catalog = catalogFixture()
const editor = editorCatalogFixture()
const vocabulary: StoryVocabulary = vocabularyFrom({
  tools: editor.tools,
  types: editor.types,
  subgraphs: catalog.subgraphs,
  eventSources: editor.eventSources,
})

describe("undo and redo history", () => {
  it("records only real changes, undoes and redoes them, and drops the redo branch on a new edit", () => {
    let h = startHistory({ key: "a", state: "A" })

    expect(canUndo(h)).toBe(false)
    h = record({ history: h, key: "a", state: "A again" })
    expect(h.past).toHaveLength(1)
    h = record({ history: h, key: "b", state: "B" })
    h = record({ history: h, key: "c", state: "C" })
    const back = defined(undo(h), "undo result")

    expect(back.state).toBe("B")
    expect(canRedo(back.history)).toBe(true)
    const twice = defined(undo(back.history), "undo result")

    expect(twice.state).toBe("A")
    expect(undo(twice.history)).toBeNull()
    const forward = defined(redo(twice.history), "redo result")

    expect(forward.state).toBe("B")
    const branched = record({ history: forward.history, key: "d", state: "D" })

    expect(canRedo(branched)).toBe(false)
    expect(branched.past.map((p) => p.key)).toEqual(["a", "b", "d"])
  })

  it("keeps at most `limit` states", () => {
    let h = startHistory({ key: "0", state: 0, limit: 3 })

    for (let i = 1; i < 10; i++) h = record({ history: h, key: String(i), state: i })

    expect(h.past.map((p) => p.state)).toEqual([7, 8, 9])
  })
})

const labelRows = (xs: string[]) => xs.map((label) => ({ label }))

const facts = (type: string, guarded = false, switched = false) => ({ type, guarded, switched })

describe("exits in plain words and business order", () => {
  it("words exits as a person would say them", () => {
    // The panel's words for a wait.
    expect(exitText("timeout", { type: "WAIT_EVENT" })).toBe("If no update arrives in time")
    expect(exitText("turn", { type: "WAIT_EVENT" })).toBe("If the customer writes meanwhile")
    expect(exitText("next", { type: "WAIT_EVENT" })).toBe("When the update arrives")
    expect(exitText("unknown", { type: "ACT" })).toBe("Not sure it worked")
    expect(exitText("exhausted", { type: "COLLECT", maxAttempts: 3 })).toBe("After 3 tries")
    expect(exitText("business_error.NOT_FOUND", { type: "FETCH" })).toBe("Not found")
    expect(
      exitText("business_error.KNOWN_RACK_FAULT", {
        type: "FETCH",
        businessErrors: [{ code: "KNOWN_RACK_FAULT", label: "Known fault in the rack" }],
      }),
    ).toBe("Known fault in the rack")
    expect(exitText("ENGINEER_ASSIGNED", { type: "BRANCH" })).toBe("Engineer assigned")
    expect(exitText("default", { type: "BRANCH" })).toBe("Anything else")
  })

  it("orders by business order, declared error order and enum order, never by label length", () => {
    expect(
      orderExits(labelRows(["unknown", "failed", "confirmed"]), { type: "ACT" }).map(
        (x) => x.label,
      ),
    ).toEqual(["confirmed", "failed", "unknown"])
    expect(orderExits(labelRows(["no", "yes"]), { type: "CONFIRM" }).map((x) => x.label)).toEqual([
      "yes",
      "no",
    ])
    const errors = [{ code: "DUPLICATE_TICKET" }, { code: "NOT_FOUND" }, { code: "ECC_PENDING" }]

    expect(
      orderExits(
        labelRows([
          "error",
          "business_error.NOT_FOUND",
          "business_error.ECC_PENDING",
          "next",
          "business_error.DUPLICATE_TICKET",
        ]),
        { type: "FETCH", businessErrors: errors },
      ).map((x) => x.label),
    ).toEqual([
      "next",
      "business_error.DUPLICATE_TICKET",
      "business_error.NOT_FOUND",
      "business_error.ECC_PENDING",
      "error",
    ])
    expect(
      orderExits(labelRows(["default", "ISSUE_RESOLVED", "REGISTERED", "error"]), {
        type: "BRANCH",
        caseOrder: ["REGISTERED", "ENGINEER_ASSIGNED", "ISSUE_RESOLVED"],
      }).map((x) => x.label),
    ).toEqual(["REGISTERED", "ISSUE_RESOLVED", "default", "error"])
  })

  it("offers only exits that can happen", () => {
    expect(canFire("skip", facts("INFORM"))).toBe(false)
    expect(canFire("skip", facts("INFORM", true))).toBe(true)
    expect(canFire("timeout", facts("BRANCH"))).toBe(false)
    expect(canFire("timeout", facts("FETCH"))).toBe(true)
    expect(canFire("unknown", facts("INFORM"))).toBe(false)
    expect(canFire("next", facts("BRANCH", false, true))).toBe(false)
    expect(canFire("default", facts("BRANCH"))).toBe(false)
  })
})

describe("story cards say what happens", () => {
  it("the catalog title and error labels win when the catalog has them", () => {
    const words = toolWords({
      name: "crm.check_repair_ticket",
      title: "Check if a ticket can be raised",
      business_errors: ["NOT_FOUND", "DUPLICATE_TICKET"],
      business_error_labels: {
        NOT_FOUND: "Customer not found",
        DUPLICATE_TICKET: "Already raised",
      },
    })

    expect(words).toEqual({
      title: "Check if a ticket can be raised",
      businessErrors: [
        { code: "NOT_FOUND", label: "Customer not found" },
        { code: "DUPLICATE_TICKET", label: "Already raised" },
      ],
    })
    const doc = storyDoc({}, vocabulary)
    const custom: StoryVocabulary = {
      ...vocabulary,
      tools: new Map([["crm.check_repair_ticket", words]]),
    }
    const story = storyOf({
      node: {
        id: "x",
        type: "FETCH",
        config: { calls: { c: { tool: "crm.check_repair_ticket", save_as: "ctx.check" } } },
      },
      doc,
      vocabulary: custom,
    })

    expect(story.title).toBe("Check if a ticket can be raised")
    expect(exitText("business_error.DUPLICATE_TICKET", story.exits)).toBe("Already raised")
  })

  it("enum labels come from type fields, tool inputs and event-source statuses", () => {
    const words = vocabularyFrom({
      types: [
        {
          name: "acme.OrderUpdate",
          fields: [
            { name: "status", type: "enum[OPEN, SHIPPED]" },
            { name: "channel", type: "enum[WEB, SHOP]", enum_labels: { WEB: "Online" } },
          ],
        },
      ],
      tools: [
        {
          name: "crm.find",
          inputs: [{ name: "size", type: "enum[S, L]", enum_labels: { S: "Small", L: "Large" } }],
        },
      ],
      eventSources: [
        {
          name: "order",
          title: "Order updates",
          payload_type: "acme.OrderUpdate",
          status_field: "status",
          statuses: [
            { value: "OPEN", label: "Being packed" },
            { value: "SHIPPED", label: null },
          ],
        },
      ],
    })

    expect(words.valueLabels?.get("enum[OPEN, SHIPPED]")).toEqual({ OPEN: "Being packed" })
    expect(words.valueLabels?.get("enum[WEB, SHOP]")).toEqual({ WEB: "Online" })
    expect(words.valueLabels?.get("enum[S, L]")).toEqual({ S: "Small", L: "Large" })
    const story = storyOf({
      node: { id: "w", type: "WAIT_EVENT", config: { source: "order" } },
      doc: storyDoc({}, words),
      vocabulary: words,
    })

    expect(story.lines.map((l) => l.text)).toContain("Waits for: Order updates")
  })
})

const exit = (label: string, text: string): ExitInput => ({
  label,
  text,
  required: true,
  common: false,
  open: false,
})

describe("card geometry", () => {
  it("draws a few exits as chips along the bottom, ports at their bottom centres", () => {
    const g = cardGeometry({
      story: { message: "Hello there", buttons: ["Yes", "No"], lines: [], cases: null },
      exits: [exit("yes", "Yes"), exit("no", "No")],
    })

    expect(g.mode).toBe("chips")
    expect(g.width).toBe(CARD_MIN_WIDTH)

    for (const e of g.exits) expect(e.port).toEqual({ x: e.x + e.width / 2, y: g.height })

    expect(defined(g.lines[0], "first drawn line").y).toBeGreaterThanOrEqual(CARD_HEADER)
    expect(g.buttons.map((b) => b.text)).toEqual(["Yes", "No"])
  })

  it("draws many exits as rows with ports on the right; a long message wraps to at most 3 lines", () => {
    const many = ["a", "b", "c", "d", "e"].map((l) => exit(l, `Reason ${l}`))
    const g = cardGeometry({
      story: { message: "word ".repeat(60), buttons: [], lines: [], cases: null },
      exits: many,
    })

    expect(g.mode).toBe("rows")
    expect(g.lines.filter((l) => l.kind === "message").length).toBeLessThanOrEqual(3)
    const ys = g.exits.map((e) => e.port.y)

    expect([...ys].toSorted((a, b) => a - b)).toEqual(ys)
  })
})

describe("copy, paste and duplicate", () => {
  it('names the copy "<name> (copy)" through its title, with an id from that name, and no edges', () => {
    const node: CanvasNode = {
      id: "tell_fault",
      type: "INFORM",
      position: { x: 10, y: 20 },
      data: {
        type: "INFORM",
        properties: { label: "tell_fault", message: "fault", _extra: { x: [1] } },
      },
    }
    const copy = copyNode(node)
    const pasted = pasteNode({ copy, taken: new Set(["tell_fault"]), position: { x: 50, y: 60 } })

    expect(pasted.data.properties.title).toBe("Tell fault (copy)")
    expect(pasted.id).toBe("tell_fault_copy")
    expect(pasted.data.properties.label).toBe("tell_fault_copy")
    expect(pasted.data.properties.message).toBe("fault")
    const { _extra: pastedExtra } = pasted.data.properties
    const { _extra: nodeExtra } = node.data.properties

    expect(pastedExtra).toEqual(nodeExtra)
    expect(pastedExtra).not.toBe(nodeExtra)
    expect(pasted.position).toEqual({ x: 50, y: 60 })
    const again = pasteNode({
      copy,
      taken: new Set(["tell_fault", "tell_fault_copy"]),
      position: { x: 90, y: 100 },
      takenNames: new Set(["Tell fault (copy)"]),
    })

    expect(again.data.properties.title).toBe("Tell fault (copy 2)")
    expect(again.id).toBe("tell_fault_copy_2")
  })

  it('copies a named node by its title, never stacking "(copy)"', () => {
    const named = copyNode({
      type: "INFORM",
      position: { x: 0, y: 0 },
      data: { type: "INFORM", properties: { label: "n1", title: "Say sorry" } },
    })

    expect(nameOfCopied(named)).toBe("Say sorry")
    expect(copyName("Say sorry (copy)", new Set(["Say sorry (copy)"]))).toBe("Say sorry (copy 2)")
    expect(
      nameOfCopied(
        copyNode({
          type: "WAIT_TIMER",
          position: { x: 0, y: 0 },
          data: { type: "WAIT_TIMER", properties: { label: "" } },
        }),
      ),
    ).toBe("Wait for a time") // an unnamed node is called by its kind, never by a made-up id
  })
})

describe("words", () => {
  it("humanises codes, tool names and durations", () => {
    expect(humanise("FAULT_DETECTED_WORK_IN_PROGRESS")).toBe("Fault detected work in progress")
    expect(humaniseTool("crm.get_repair_ticket_status")).toBe("Get repair ticket status")
    expect(humaniseTool("engine.counter.reset")).toBe("Reset counter")
    expect(durationText("72h")).toBe("3 days")
    expect(durationText("1h30m")).toBe("1 hour 30 minutes")
    expect(durationText("ctx.x")).toBeNull()
  })

  it("cuts and wraps text to a card", () => {
    expect(firstChars("one two three four", 9)).toBe("one two…")
    const lines = wrap({
      text: "alpha beta gamma delta epsilon zeta eta theta",
      perLine: 12,
      maxLines: 2,
    })

    expect(lines).toHaveLength(2)
    expect(defined(lines[1], "second line").endsWith("…")).toBe(true)

    for (const l of lines) expect(l.length).toBeLessThanOrEqual(12)
  })
})
