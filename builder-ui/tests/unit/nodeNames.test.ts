/**
 * One name per node, never its id, and plain validation sentences.
 */
import { describe, expect, it } from "vitest"

import {
  isGeneratedId,
  isOwnSlot,
  isPlaceholderName,
  talkName,
} from "@/entities/flow/model/name-words"
import { nodeNameIn, specNodeNames, withNodeTitles } from "@/entities/flow/model/node-names"
import { plainDiagnostic } from "@/entities/flow/model/plain-errors"
import { storyDoc, storyOf } from "@/entities/flow/model/story"
import { canvasStatus } from "@/pages/draft/model/canvas-status"
import { describeConflict } from "@/pages/draft/model/merge"
import { validationVerdict } from "@/pages/draft/model/verdict"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

import { graphFixture } from "./fixtures"
import { objectAt, objectMapAt } from "./support/json"

/** A graph with every node title removed, as a copy or an old import arrives. */
function untitled(graphId: string): JsonObject {
  const spec = structuredClone(graphFixture(graphId).spec)

  for (const node of Object.values(objectMapAt(spec.nodes, "nodes"))) delete node.title

  return spec
}

const say = (text: string) => ({ text: { en: { default: text } } })

describe("names made from what a node does", () => {
  it("names a talk node from its message, a question by the sentence that asks", () => {
    expect(
      talkName({
        type: "CONFIRM",
        message: "We found account ‹id› from your last chat. Is this the right one?",
      }),
    ).toBe("Ask: Is this the right one?")
    expect(talkName({ type: "INFORM", message: "Your ticket is open. We will update you." })).toBe(
      "Tell: Your ticket is open.",
    )
    expect(
      talkName({
        type: "RESPOND",
        message: "For a memory problem please keep your training jobs stopped for now",
      }),
    ).toBe("Reply: For a memory problem please keep…")
    expect(talkName({ type: "ACT", message: "anything" })).toBeNull()
    expect(talkName({ type: "INFORM", message: "(written by AI) explain the readings" })).toBeNull()
  })

  it("tells builder-made ids and placeholders from names an author gave", () => {
    for (const id of [
      "collect_1",
      "respond_9f3a2b1c",
      "offer_a_list_to_choose_from",
      "offer_a_list_to_choose_from_2",
      "step_3",
    ])
      expect(isGeneratedId(id), id).toBe(true)

    for (const id of ["check_limit", "ask_id", "open_the_ticket"])
      expect(isGeneratedId(id), id).toBe(false)

    expect(isPlaceholderName("Offer a list to choose from")).toBe(true)
    expect(isPlaceholderName("Ask for the ID")).toBe(false)
    expect(isOwnSlot({ slot: "collect_1", nodeId: "collect_1" })).toBe(true)
    expect(isOwnSlot({ slot: "check_if_open", nodeId: "check_if_open" })).toBe(true)
    expect(isOwnSlot({ slot: "account", nodeId: "identify" })).toBe(false)
  })

  it('never titles a card "Ask for collect 1" or says "saves: collect 1"', () => {
    const spec: JsonObject = { responses: {}, nodes: {} }
    const story = storyOf({
      node: {
        id: "collect_1",
        type: "COLLECT",
        config: { type: "COLLECT", save_as: "ctx.collect_1" },
      },
      doc: storyDoc(spec, { tools: new Map(), namedTypes: [], subgraphs: new Map() }),
      vocabulary: { tools: new Map(), namedTypes: [], subgraphs: new Map() },
    })

    expect(story.title).toBe("Ask for a detail")
    expect(story.lines.map((l) => l.text)).toContain("saves: the answer")
    expect(JSON.stringify(story)).not.toContain("collect 1")
  })

  it("says what an AI investigation may look up and what it saves", () => {
    const { spec } = graphFixture("diagnose_gpu_issue")
    const vocabulary = { tools: new Map(), namedTypes: [], subgraphs: new Map() }
    const config = defined(objectMapAt(spec.nodes, "nodes").investigate, "node investigate")
    const story = storyOf({
      node: { id: "investigate", type: "AGENT", config },
      doc: storyDoc(spec, vocabulary),
      vocabulary,
    })
    const text = story.lines.map((l) => l.text).join("\n")

    expect(story.title).toBe("Investigate with AI")
    expect(text).toContain("May look up: ")
    expect(text).toContain("saves: ")
    expect(JSON.stringify(story)).not.toMatch(/preview|not available/i)
  })

  it("ignores a placeholder title an earlier build saved as the name", () => {
    const spec: JsonObject = {
      responses: { q: say("Slow or a memory problem?") },
      nodes: {
        offer_a_list_to_choose_from: {
          type: "CHOOSE",
          title: "Offer a list to choose from",
          prompt: "q",
        },
      },
    }

    expect(specNodeNames(spec).get("offer_a_list_to_choose_from")).toBe(
      "Ask: Slow or a memory problem?",
    )
  })
})

describe("one unique name per node", () => {
  it("gives the large copy of Restart an instance no repeated names and never an id", () => {
    const spec = untitled("restart_instance")
    const names = [...specNodeNames(spec).values()]

    expect(names).toHaveLength(Object.keys(objectAt(spec.nodes, "nodes")).length)
    expect(new Set(names.map((n) => n.toLowerCase())).size).toBe(names.length)

    for (const id of Object.keys(objectAt(spec.nodes, "nodes"))) expect(names).not.toContain(id)

    // Each derived name says something: a message, an action, or the meaningful id in words.
    expect(specNodeNames(spec).get("confirm_restart")).toBe("Ask: Restart it now?")
    expect(specNodeNames(spec).get("tell_changed")).toBe(
      "Reply: The instance changed while we talked.",
    )
  })

  it("keeps an author's names as typed, and numbers only derived names that still collide", () => {
    const spec: JsonObject = {
      responses: { m: say("Thanks") },
      nodes: {
        respond_1: { type: "RESPOND", message: "m" },
        respond_2: { type: "RESPOND", message: "m" },
        mine: { type: "RESPOND", message: "m", title: "Reply: Thanks" },
      },
    }
    const names = specNodeNames(spec)

    expect(names.get("mine")).toBe("Reply: Thanks")
    expect(names.get("respond_1")).toBe("Reply: Thanks (2)")
    expect(names.get("respond_2")).toBe("Reply: Thanks (3)")
    expect(nodeNameIn({ spec, id: "missing_node" })).toBe("Missing node")
  })

  it("writes the names into a copy as titles, keeping titles already there", () => {
    const spec = untitled("find_account")

    defined(objectMapAt(spec.nodes, "nodes").ask_id, "node ask_id").title =
      "Ask for the account number"
    const titled = withNodeTitles(spec)
    const nodes = objectMapAt(titled.nodes, "nodes")

    expect(defined(nodes.ask_id, "node ask_id").title).toBe("Ask for the account number")
    expect(defined(nodes.choose_account, "node choose_account").title).toBe(
      "Ask: Which one do you mean?",
    )
    expect(Object.values(nodes).every((n) => typeof n.title === "string" && n.title !== "")).toBe(
      true,
    )
    expect(withNodeTitles(titled)).toBe(titled)
  })
})

describe("plain validation", () => {
  const names = new Map([
    ["handoff_1", "Hand to a person"],
    ["ask", "Ask: Which problem?"],
  ])

  it("names nodes, speaks exits in words and asks an empty canvas for a first step", () => {
    const missing = plainDiagnostic({
      d: {
        code: "V016",
        message: "HANDOFF node 'handoff_1' is missing required edge label 'release'",
        yaml_path: "nodes.handoff_1",
      },
      source: null,
      names,
    }).sentence

    expect(missing).toBe(
      "‘Hand to a person’ needs to say where it goes for “When the person hands back”.",
    )
    const empty = plainDiagnostic({
      d: {
        code: "V001",
        message: "Dictionary should have at least 1 item after validation, not 0",
        yaml_path: "nodes",
      },
    }).sentence

    expect(empty).toBe("Add a first step on the canvas.")
    const loop = plainDiagnostic({
      d: {
        code: "V015",
        message: "unbounded cycle through ask, handoff_1",
        yaml_path: "nodes.ask",
      },
      source: null,
      names,
    })

    expect(loop.sentence).toContain("‘Ask: Which problem?’, ‘Hand to a person’")

    for (const s of [missing, empty, loop.sentence]) {
      expect(s).not.toMatch(/V0\d\d|nodes\.|missing required|Dictionary/)
    }
  })
})

describe("no engine words in status lines", () => {
  it("counts steps, never nodes or edges", () => {
    expect(canvasStatus({ nodes: 0, edges: 0, autoPlaced: null })).toBe("No steps yet")
    expect(canvasStatus({ nodes: 11, edges: 19, autoPlaced: 11 })).toBe("11 steps")
    expect(canvasStatus({ nodes: 1, edges: 0, autoPlaced: null })).toBe("1 step")
  })

  it("says how many things to fix, with no environment, version or revision", () => {
    expect(validationVerdict({ errors: 0, warnings: 0 })).toBe("✓ Ready: nothing to fix")
    expect(validationVerdict({ errors: 2, warnings: 1 })).toBe("✗ 2 things to fix · 1 suggestion")
  })

  it("names the step in a save conflict as its card does, and a title change as its name", () => {
    const names = new Map([["tell_ticket", "Tell: Your ticket is ‹ticket id›"]])

    expect(describeConflict("spec.nodes.tell_ticket.title", names)).toBe(
      "the step ‘Tell: Your ticket is ‹ticket id›’ (name)",
    )
    expect(describeConflict("spec.nodes.tell_ticket.message")).toBe(
      "the step ‘Tell ticket’ (message)",
    )
  })
})
