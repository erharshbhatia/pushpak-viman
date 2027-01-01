import { describe, expect, it } from "vitest"

import { newStepName } from "@/entities/flow/model/new-step-name"
import { groupTargets } from "@/pages/draft/model/editors/inline/targets"

describe("newStepName", () => {
  it("names the step from the way out it was made for, not from its kind", () => {
    expect(newStepName("If Yes", [])).toBe("After Yes")
    expect(newStepName("When it is done", [])).toBe("After it is done")
    expect(newStepName("Out of stock", [])).toBe("After Out of stock")
    expect(newStepName(undefined, [])).toBe("New step")
  })

  it("never gives two steps one name", () => {
    expect(newStepName("Yes", ["After Yes"])).toBe("After Yes 2")
    expect(newStepName("Yes", ["after yes", "After Yes 2"])).toBe("After Yes 3")
  })
})

describe("groupTargets", () => {
  const targets = [
    { id: "a", label: "A", type: "RESPOND" },
    { id: "b", label: "B", type: "RESPOND" },
  ]

  it("leaves the step itself out of its own way out", () => {
    expect(groupTargets({ targets, self: "a", value: "" })[0]?.[1].map((t) => t.id)).toEqual(["b"])
  })
})
