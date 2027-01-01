import { describe, expect, it } from "vitest"

import {
  removeExpectation,
  readDiagnosis,
  applyExpectation,
} from "@/features/check-run/model/diagnosis/diagnosis"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

const scenario = (): JsonObject => ({
  id: "test",
  script: [{ user: "Usage" }, { expect: { says: ["Ready"], cursor: "ask" } }],
  assert: { outcome: "DONE" },
})

const read = (target: object) =>
  defined(
    readDiagnosis({
      category: "EXPECTATION_MISMATCH",
      fixes: [{ action: "UPDATE_EXPECTATION", target }],
    }),
    "diagnosis",
  ).fixes[0].target

describe("explicit check removal", () => {
  it("removes only the named check without mutating the input", () => {
    const original = scenario()

    expect(removeExpectation({ scenario: original, entryIndex: 1, check: "says" })).toEqual({
      ...original,
      script: [{ user: "Usage" }, { expect: { cursor: "ask" } }],
    })
    expect(original).toEqual(scenario())
  })
  it("removes an emptied expect entry, including root-only remnants", () => {
    expect(
      removeExpectation({
        scenario: {
          script: [{ user: "Usage" }, { expect: { root: "usage_and_cost", says: ["Ready"] } }],
        },
        entryIndex: 1,
        check: "says",
      }),
    ).toEqual({ script: [{ user: "Usage" }] })
  })
  it("refuses to leave an empty script", () => {
    expect(
      removeExpectation({
        scenario: { script: [{ expect: { says: ["Ready"] } }] },
        entryIndex: 0,
        check: "says",
      }),
    ).toBeNull()
  })
  it.each([
    [-1, "says"],
    [5, "says"],
    [0, "says"],
    [1, "missing"],
    [null, "says"],
    [1, "ctx.amount"],
  ] as const)("refuses missing, unsupported or ambiguous targets %s %s", (entry, check) => {
    expect(removeExpectation({ scenario: scenario(), entryIndex: entry, check })).toBeNull()
  })
  it("refuses mixed-action entries and competing reply fields", () => {
    expect(
      removeExpectation({
        scenario: { script: [{ user: "Usage", expect: { says: ["Ready"] } }] },
        entryIndex: 0,
        check: "says",
      }),
    ).toBeNull()
    expect(
      removeExpectation({
        scenario: { script: [{ expect: { says: ["Ready"], reply: "Ready", cursor: "ask" } }] },
        entryIndex: 0,
        check: "reply",
      }),
    ).toBeNull()
  })
  it("preserves removal intent independently of a missing or explicit null replacement", () => {
    expect(read({ check: "says", entry_index: 1, remove_check: true })).toEqual({
      check: "says",
      entry_index: 1,
      remove_check: true,
    })
    expect(read({ check: "ctx.optional", remove_check: null, suggested_value: null })).toEqual({
      check: "ctx.optional",
      suggested_value: null,
    })
    expect(read({ remove_check: false })).toEqual({ remove_check: false })
    expect(
      applyExpectation({
        scenario: { script: [{ expect: { ctx: { optional: true } } }] },
        entryIndex: 0,
        check: "ctx.optional",
        suggestedValue: null,
      }),
    ).toEqual({
      script: [{ expect: { ctx: { optional: null } } }],
    })
  })
})
