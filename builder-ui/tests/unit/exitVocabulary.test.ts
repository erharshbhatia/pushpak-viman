import { describe, expect, it } from "vitest"

import { exitText } from "@/entities/flow/model/exit-plan"
import { exitOptions } from "@/entities/flow/model/step-exits"
import { countRangeConditions } from "@/pages/draft/model/editors/edges/count-ranges"
import { exitWords } from "@/pages/draft/model/editors/exits/plain-exits"
import { usedValues } from "@/pages/draft/model/graph/used-values"

describe("one exit vocabulary", () => {
  const types = ["ACT", "FETCH", "COLLECT", "HANDOFF", "CONFIRM", "BRANCH", "WAIT_EVENT"]
  const labels = [
    "next",
    "confirmed",
    "failed",
    "unknown",
    "error",
    "release",
    "sla_breach",
    "timeout",
  ]

  it("panel words equal drawer/card words for every type and label", () => {
    for (const type of types) {
      for (const label of labels) {
        expect(exitWords(label, { type, config: {} })).toBe(exitText(label, { type }))
      }
    }
  })
  it("keeps the panel facts: refusal label, option text, tries", () => {
    expect(
      exitWords("business_error.X", { type: "FETCH", config: {}, reasonLabel: () => "Closed" }),
    ).toBe("Closed")
    expect(exitWords("option.a", { type: "CHOOSE", config: {}, optionLabel: () => "Other" })).toBe(
      "Other",
    )
    expect(exitWords("exhausted", { type: "COLLECT", config: { max_attempts: 3 } })).toBe(
      "After 3 tries",
    )
  })
  it("orders options in business order", () => {
    const o = exitOptions({
      labels: ["error", "failed", "confirmed"],
      words: (l) => exitText(l, { type: "ACT" }),
      ctx: {
        type: "ACT",
      },
    })

    expect(o.map((x) => x.label)).toEqual(["confirmed", "failed", "error"])
  })
})

describe("existing values", () => {
  it("collects compared text values once", () => {
    const spec = {
      nodes: {
        a: { edges: { next: [{ when: "ctx.tier == \"Gold\" && ctx.x != 'Open'", to: "z" }] } },
        b: { guard: 'ctx.tier in ["Gold", "Silver"]' },
        c: { text: "a == b" },
      },
    }

    expect(usedValues(spec)).toEqual(["Gold", "Open", "Silver"])
  })
  it('count split makes only "exactly 1"', () => {
    expect(countRangeConditions("ctx.items")).toEqual(["size(ctx.items) == 1"])
  })
})

describe("time runs out is offered on every kind of step it can end", () => {
  it("lists the ask and confirm kinds, not a plain reply", async () => {
    const { canTimeOut } = await import("@/entities/flow/model/exit-plan")

    for (const type of ["COLLECT", "CONFIRM", "ACT", "FETCH", "WAIT_EVENT"])
      expect(canTimeOut(type)).toBe(true)

    expect(canTimeOut("RESPOND")).toBe(false)
  })
})
