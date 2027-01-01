import { describe, expect, it } from "vitest"

import { EXPLANATIONS, explain } from "@/entities/release/model/refusals"
import { BAD_RESPONSE, HTTP_ERROR, NETWORK } from "@/shared/api/builder/errors"
import { defined } from "@/shared/lib/defined"
/**
 * Every error code the builder API can answer with has a plain-language explanation.
 * The codes come from the engine source (RefusalCode in application/builder/results.py, the
 * problem codes in entrypoints/api/problems.py) through `npm run build:fixtures`, so a new
 * code fails this test once the fixtures are refreshed, until the UI explains it.
 */
import { lookup } from "@/shared/lib/guards"

import { engineCodes } from "./fixtures"

const { refusal, problem } = engineCodes()

describe("refusal explanations", () => {
  it("finds the engine codes", () => {
    expect(refusal).toContain("INTENT_CLASH")
    expect(problem).toContain("CONFLICT")
  })

  it.each([...refusal, ...problem, NETWORK, HTTP_ERROR, BAD_RESPONSE])("explains %s", (code) => {
    const explanation = defined(lookup(EXPLANATIONS, code), `explanation for ${code}`)

    expect(explanation.meaning.length).toBeGreaterThan(10)
    expect(explanation.action.length).toBeGreaterThan(5)
  })

  it("gives an unknown code a generic explanation", () => {
    expect(explain("SOMETHING_NEW").title).toBe("SOMETHING_NEW")
  })
})
