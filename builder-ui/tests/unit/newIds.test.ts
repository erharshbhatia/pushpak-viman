/**
 * A new step's id follows the name typed after it was added, at the save (the rule the
 * old canvas's save had); saved steps and ids an author chose keep theirs, and every
 * reference follows.
 */
import { describe, expect, it } from "vitest"

import { idsFromNames } from "@/pages/draft/model/graph/new-ids"
import type { WorkingCopy } from "@/pages/draft/model/graph/session"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

import { objectAt, objectMapAt } from "./support/json"

const copy = (nodes: JsonObject, entry = "ask"): WorkingCopy => ({
  spec: { graph: { id: "g", version: 1, kind: "ROOT" }, entry, nodes, responses: {} },
  layout: {
    format: "workflowbuilder-sdk/1",
    direction: "DOWN",
    nodes: { extract_1: { flow: { x: 1, y: 2 } } },
  },
  scenarios: [{ id: "S1", script: [{ say: "hi", expect: { cursor: "extract_1" } }] }],
})

describe("new steps take their id from their name at the save", () => {
  it("a made-up id follows the name; edges, the start, layout and scenarios follow too", () => {
    const before = copy(
      {
        ask: { type: "CONFIRM", edges: { yes: "extract_1", no: "done" } },
        extract_1: { type: "EXTRACT", title: "Read the note", edges: { next: "done" } },
        done: { type: "COMPLETE" },
      },
      "extract_1",
    )
    const { copy: after, renamed } = idsFromNames(before, { nodes: { ask: {}, done: {} } })

    expect([...renamed]).toEqual([["extract_1", "read_the_note"]])
    const nodes = objectMapAt(after.spec.nodes, "nodes")

    expect(Object.keys(nodes).toSorted()).toEqual(["ask", "done", "read_the_note"])
    expect(defined(nodes.ask, "node ask").edges).toEqual({ yes: "read_the_note", no: "done" })
    expect(after.spec.entry).toBe("read_the_note")
    expect(objectAt(objectAt(after.layout, "layout").nodes, "layout.nodes").read_the_note).toEqual({
      flow: { x: 1, y: 2 },
    })
    expect(JSON.stringify(after.scenarios)).toContain("read_the_note")
  })

  it("saved steps, chosen ids, nameless and placeholder-named steps keep their ids; a taken name gets a number", () => {
    const before = copy({
      ask: { type: "CONFIRM", title: "Something else now" },
      extract_1: { type: "EXTRACT", title: "Ask" },
      branch_1: { type: "BRANCH" },
      set_1: { type: "SET", title: "Set a value" },
      my_step: { type: "INFORM", title: "Another name" },
    })
    const { copy: after, renamed } = idsFromNames(before, { nodes: { ask: {} } })

    expect([...renamed]).toEqual([["extract_1", "ask_2"]])
    expect(Object.keys(objectAt(after.spec.nodes, "nodes")).toSorted()).toEqual([
      "ask",
      "ask_2",
      "branch_1",
      "my_step",
      "set_1",
    ])
  })

  it("nothing to rename: the same copy back", () => {
    const before = copy({ ask: { type: "CONFIRM" } })

    expect(idsFromNames(before, { nodes: {} }).copy).toBe(before)
  })
})
