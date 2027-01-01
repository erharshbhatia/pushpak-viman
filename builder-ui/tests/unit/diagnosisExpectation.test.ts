import { describe, expect, it } from "vitest"

import { applyExpectation } from "@/features/check-run/model/diagnosis/diagnosis"
import { defined } from "@/shared/lib/defined"
import type { JsonObject, JsonValue } from "@/shared/lib/json"

import { objectAt, objectsAt } from "./support/json"

const scenario = (): JsonObject => ({
  id: "restart",
  fixture: "customer",
  script: [
    { user: "Restart" },
    {
      expect: {
        cursor: "ask",
        status: "AWAITING_INPUT",
        says: ["Ready?"],
        ctx: { existing: true },
      },
    },
  ],
  assert: { outcome: "RESTARTED", tool_calls: { existing: 1 } },
})

describe("applyExpectation", () => {
  it.each<[string, JsonValue, JsonValue]>([
    ["cursor", "end", "end"],
    ["status", "COMPLETED", "COMPLETED"],
    ["last_edge", "ask->end:no", "ask->end:no"],
    ["says", "Cancelled", ["Cancelled"]],
    ["says", ["Cancelled"], ["Cancelled"]],
    ["reply", "Cancelled", ["Cancelled"]],
    ["ctx", { amount: 0 }, { amount: 0 }],
    [
      "binding",
      { act: "RESTART_INSTANCE", target: "compute" },
      { act: "RESTART_INSTANCE", target: "compute" },
    ],
    ["binding", { act: "CANCEL", target: null }, { act: "CANCEL", target: null }],
  ])("updates expect check %s without changing the original", (check, value, expected) => {
    const original = scenario()
    const before = JSON.stringify(original)
    const updated = defined(
      applyExpectation({
        scenario: original,
        entryIndex: 1,
        check,
        suggestedValue: value,
      }),
      "scenario with the expectation applied",
    )
    const entry = objectAt(defined(objectsAt(updated.script)[1], "second script entry").expect)

    expect(entry[check === "reply" ? "says" : check]).toEqual(expected)
    expect(updated.id).toBe("restart")
    expect(updated.assert).toEqual(original.assert)
    expect(JSON.stringify(original)).toBe(before)
  })

  it.each<[string, JsonValue]>([
    ["outcome", "CANCELLED"],
    ["outcomes", { compute: "CANCELLED" }],
    ["visited", ["ask", "end"]],
    ["visit_count", { ask: 2 }],
    ["tool_calls", { "instances.restart": 0 }],
    ["decisions", { ask: "NO" }],
    ["created", { tickets: 0 }],
  ])("updates final assert check %s", (check, value) => {
    const original = scenario()
    const updated = defined(
      applyExpectation({
        scenario: original,
        entryIndex: null,
        check,
        suggestedValue: value,
      }),
      "scenario with the expectation applied",
    )

    expect(objectAt(updated.assert)[check]).toEqual(value)
    expect(updated.script).toEqual(original.script)

    if (check !== "outcome") expect(objectAt(updated.assert).outcome).toBe("RESTARTED")

    expect(objectAt(original.assert).outcome).toBe("RESTARTED")
  })

  it.each<[number | null, string, JsonValue, string, string]>([
    [1, "ctx.amount", 0, "ctx", "amount"],
    [1, "ctx.optional", null, "ctx", "optional"],
    [null, "tool_calls.instances.restart", 0, "tool_calls", "instances.restart"],
    [null, "visit_count.compute/ask", 2, "visit_count", "compute/ask"],
    [null, "outcomes.compute", "CANCELLED", "outcomes", "compute"],
    [null, "decisions.compute/ask", "NO", "decisions", "compute/ask"],
    [null, "created.tickets", 0, "created", "tickets"],
  ])(
    "updates a named map check %s %s, preserving other keys",
    (entryIndex, check, value, map, key) => {
      const updated = defined(
        applyExpectation({
          scenario: scenario(),
          entryIndex,
          check,
          suggestedValue: value,
        }),
        "scenario with the expectation applied",
      )
      const block =
        entryIndex === null
          ? objectAt(updated.assert)
          : objectAt(
              defined(objectsAt(updated.script)[entryIndex], `script entry ${entryIndex}`).expect,
            )

      expect(objectAt(block[map])[key]).toEqual(value)

      if (map === "ctx" || map === "tool_calls")
        expect(objectAt(block[map]).existing).toBe(map === "ctx" ? true : 1)
    },
  )

  it("handles final assert creation and root-qualified checks", () => {
    expect(
      applyExpectation({
        scenario: { script: [] },
        entryIndex: null,
        check: "outcome",
        suggestedValue: "DONE",
      }),
    ).toEqual({
      script: [],
      assert: { outcome: "DONE" },
    })
    const input = { script: [{ expect: { root: "compute", ctx: { amount: 2 } } }] }

    expect(
      applyExpectation({
        scenario: input,
        entryIndex: 0,
        check: "compute.ctx.amount",
        suggestedValue: 3,
      }),
    ).toEqual({
      script: [{ expect: { root: "compute", ctx: { amount: 3 } } }],
    })
    expect(
      applyExpectation({
        scenario: input,
        entryIndex: 0,
        check: "other.ctx.amount",
        suggestedValue: 3,
      }),
    ).toBeNull()
  })

  it.each<[number | null, string, JsonValue]>([
    [1, "cursor", "Not a node"],
    [null, "visited", ["Not a node"]],
    [null, "visit_count", { "Not a node": 1 }],
    [null, "outcomes", { "not/a/root": "DONE" }],
    [null, "tool_calls", {}],
    [1, "ctx", {}],
    [-1, "cursor", "ask"],
    [0, "cursor", "ask"],
    [20, "cursor", "ask"],
    [1.5, "cursor", "ask"],
    [1, "status", "none"],
    [1, "cursor", null],
    [1, "cursor", ""],
    [1, "outcome", "DONE"],
    [null, "status", "STOPPED"],
    [1, "never_says", "bad reply"],
    [1, "never_says", ["bad reply"]],
    [1, "unknown", "value"],
    [null, "tool_calls.instances.restart", "2"],
    [null, "tool_calls", 2],
    [null, "tool_calls.x", -1],
    [null, "visit_count.x", 1.5],
    [null, "outcome", null],
    [null, "outcome", ""],
    [null, "visited", []],
    [null, "visited", [1]],
    [null, "outcomes", { compute: 1 }],
    [1, "binding", "RESTART_INSTANCE"],
    [1, "binding", { act: "not an act" }],
    [1, "binding", { act: "RESTART_INSTANCE", target: 2 }],
    [1, "says", []],
    [1, "says", ""],
    [1, "ctx.amount", Infinity],
    [1, "ctx.__proto__", "bad"],
    [1, "ctx.constructor", "bad"],
    [null, "tool_calls.x..y", 1],
  ])("rejects unsafe target/check/value %s %s %j", (entryIndex, check, value) => {
    expect(
      applyExpectation({ scenario: scenario(), entryIndex, check, suggestedValue: value }),
    ).toBeNull()
  })

  it("does not replace malformed entries, checks or ambiguous reply constraints", () => {
    const invalid: JsonValue[] = [
      null,
      [],
      {},
      { script: [{ expect: "bad" }] },
      { script: [{ expect: {}, user: "Restart" }] },
      { script: [], assert: "bad" },
    ]

    for (const input of invalid) {
      expect(
        applyExpectation({
          scenario: input,
          entryIndex: 0,
          check: "cursor",
          suggestedValue: "end",
        }),
      ).toBeNull()
    }

    expect(
      applyExpectation({
        scenario: { script: [], assert: "bad" },
        entryIndex: null,
        check: "outcome",
        suggestedValue: "DONE",
      }),
    ).toBeNull()
    expect(
      applyExpectation({
        scenario: { script: [{ expect: { ctx: "bad" } }] },
        entryIndex: 0,
        check: "ctx.amount",
        suggestedValue: 3,
      }),
    ).toBeNull()
    expect(
      applyExpectation({
        scenario: { script: [{ expect: { says: ["First", "Second"] } }] },
        entryIndex: 0,
        check: "reply",
        suggestedValue: "Actual",
      }),
    ).toBeNull()
  })
})
