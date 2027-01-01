import { describe, expect, it } from "vitest"

import { CONVERSATION_END } from "@/entities/flow/model/conversation-end"
import type { FlowCopy } from "@/entities/flow/model/flow-edits"
import {
  applyExhaustedFix,
  applyLoopFix,
  destinations,
  NEW_ENDING,
  triesFixFor,
} from "@/pages/draft/model/graph/loop-fix"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject } from "@/shared/lib/json"

const V015 = { code: "V015", message: "unbounded cycle through ask, check" }

function copy(extra: JsonObject = {}): FlowCopy {
  return {
    layout: null,
    spec: {
      graph: { id: "g", version: 1, kind: "ROOT" },
      entry: "ask",
      nodes: {
        ask: { type: "CHOOSE", edges: { a: "check", b: "check" } },
        check: { type: "CONFIRM", edges: { yes: "done", no: "ask" } },
        done: { type: "COMPLETE", outcome: "DONE" },
        ...extra,
      },
    },
  }
}

describe("triesFixFor", () => {
  it("offers a loop fix on the busiest step of the loop", () => {
    const fix = triesFixFor(copy().spec, V015)

    expect(fix).toMatchObject({ kind: "loop", members: ["ask", "check"] })
  })
  it("offers the exhausted fix for a question missing that exit", () => {
    const d = {
      code: "V016",
      message: "COLLECT node 'q' is missing required edge label 'exhausted'",
    }

    expect(triesFixFor(copy({ q: { type: "COLLECT" } }).spec, d)).toEqual({
      kind: "exhausted",
      node: "q",
    })
    expect(triesFixFor(copy().spec, d)).toBeNull()
  })
  it("offers nothing for other findings or vanished steps", () => {
    expect(triesFixFor(copy().spec, { code: "V001", message: "x" })).toBeNull()
    expect(
      triesFixFor(copy().spec, { code: "V015", message: "unbounded cycle through gone" }),
    ).toBeNull()
  })
})

describe("destinations", () => {
  it("lists hand-offs first, then endings, then a new ending", () => {
    const c = copy({ person: { type: "HANDOFF", title: "Care team" } })

    expect(destinations(c).map((d) => d.value)).toEqual(["person", "done", NEW_ENDING])
    expect(defined(destinations(c)[0], "first destination").label).toBe(
      "Hand to a person: Care team",
    )
  })
})

describe("applyLoopFix", () => {
  const fix = { kind: "loop" as const, members: ["ask", "check"], hub: "ask" }

  it("counts tries in front of the loop and leaves it after N", () => {
    const out = applyLoopFix({ copy: copy(), fix, tries: 3, dest: "done" })
    const nodes = asObject(out.spec.nodes)

    // the way back into the loop goes through the counter, never straight to the step
    expect(asObject(asObject(nodes.check).edges).no).toBe("count_a_try")
    expect(asObject(nodes.count_a_try)).toMatchObject({
      type: "SET",
      set: { "ctx.tries_1": "has(ctx.tries_1) ? ctx.tries_1 + 1 : 1" },
      edges: { next: "too_many_tries" },
    })
    expect(asObject(nodes.too_many_tries).edges).toEqual({
      next: [{ when: "ctx.tries_1 >= 3", to: "done" }, { to: "ask" }],
    })
    expect(asObject(out.spec.context).tries_1).toEqual({ type: "int", source: "COMPUTED" })
    expect(out.spec.entry).toBe("ask")
  })

  it('makes the shared ending on "+ new"', () => {
    const out = applyLoopFix({ copy: copy(), fix, tries: 2, dest: NEW_ENDING })

    expect(asObject(asObject(out.spec.nodes)[CONVERSATION_END]).type).toBe("COMPLETE")
    expect(asObject(asObject(out.spec.nodes).too_many_tries).edges).toEqual({
      next: [{ when: "ctx.tries_1 >= 2", to: CONVERSATION_END }, { to: "ask" }],
    })
  })

  it("keeps a limit of at least one and a free counter name", () => {
    const c = copy()

    c.spec.context = { tries_1: { type: "int", source: "COMPUTED" } }
    const out = applyLoopFix({ copy: c, fix, tries: 0, dest: "done" })

    expect(JSON.stringify(out.spec)).toContain("ctx.tries_2 >= 1")
  })
})

describe("applyExhaustedFix", () => {
  it("connects the exit after too many tries", () => {
    const out = applyExhaustedFix({
      copy: copy({ q: { type: "COLLECT", edges: { next: "done" } } }),
      node: "q",
      dest: "done",
    })

    expect(asObject(asObject(asObject(out.spec.nodes).q).edges)).toEqual({
      next: "done",
      exhausted: "done",
    })
  })
})
