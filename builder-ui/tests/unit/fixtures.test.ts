import { describe, expect, it } from "vitest"

import { fixtureBase, formatFixture, parseFixture } from "@/entities/scenario/model/fixture"
import {
  describeError,
  fixtureList,
  ORIGIN_WORDS,
  summarizeFixture,
  validateDescribe,
} from "@/pages/draft/model/tests/describe-fixture"
import type { Fixture } from "@/shared/api/builder/dto"
import { ApiError } from "@/shared/api/builder/errors"
import { defined } from "@/shared/lib/defined"
import type { JsonValue } from "@/shared/lib/json"

const fixture = (patch: Partial<Fixture> = {}): Fixture => ({
  id: "standard",
  base: null,
  data: {},
  covers: [],
  origin: "HAND",
  created_by: "local",
  revision: 1,
  ...patch,
})

describe("test customers", () => {
  it("merges packaged and stored customers without replacing a read-only customer", () => {
    const builtIn = {
      id: "standard",
      title: "Standard customer",
      summary: null,
      covers: { intents: [], tools: [] },
    }
    const stored = fixture({ id: "custom" })
    const rows = fixtureList([builtIn], [fixture(), stored])

    expect(rows.map((row) => [row.id, row.origin, row.readOnly])).toEqual([
      ["custom", "Added by hand", false],
      ["standard", "Built in", true],
    ])
    expect(rows[1]?.fixture).toBeNull()
    expect(fixtureList([], [])).toEqual([])
    expect(Object.values(ORIGIN_WORDS)).toEqual([
      "Added by hand",
      "Generated for a test",
      "From a description",
    ])
  })

  it("requires describe text and translates missing-model errors", () => {
    expect(validateDescribe(" \n ")).toBe("Describe the customer you need.")
    expect(validateDescribe("Two stopped instances")).toBeNull()
    expect(
      describeError(new ApiError({ status: 503, code: "model_not_configured", detail: "missing" })),
    ).toBe("Describing a customer needs the model; set GOOGLE_API_KEY on the engine and try again.")
    expect(
      describeError(new ApiError({ status: 409, code: "CONFLICT", detail: "Try another name." })),
    ).toBe("Try another name.")
    expect(describeError(null)).toBe("The customer could not be described. Try again.")
  })

  it("parses, formats and summarizes ids and patched bases without changing data", () => {
    const patched = { base: "standard_customer", patch: { balance: 20, accounts: [1, 2] } }

    expect(formatFixture(defined(parseFixture(patched), "patched fixture"))).toEqual(patched)
    expect(
      formatFixture(defined(parseFixture("standard_customer"), "fixture standard_customer")),
    ).toBe("standard_customer")
    expect(formatFixture(defined(parseFixture({ ref: "stored" }), "stored fixture ref"))).toEqual({
      ref: "stored",
    })
    expect(fixtureBase({ ref: "stored" })).toBe("stored")
    expect(summarizeFixture({ ref: "stored" })).toBe("Stored")
    expect(fixtureBase(patched)).toBe("standard_customer")
    expect(summarizeFixture(patched)).toBe("Standard customer with changes")
    expect(summarizeFixture("standard_customer")).toBe("Standard customer")
    expect(summarizeFixture(undefined)).toBe("No test customer selected")
    const invalid: JsonValue[] = [
      null,
      "",
      [],
      { base: "x" },
      { base: "", patch: {} },
      { base: "x", patch: [] },
      { base: "x", patch: {}, other: true },
    ]

    for (const value of invalid) {
      expect(parseFixture(value)).toBeNull()
      expect(fixtureBase(value)).toBeNull()
    }
  })
})
