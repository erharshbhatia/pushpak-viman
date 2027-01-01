import { describe, expect, it } from "vitest"

import { friendlyOf } from "@/entities/flow/model/catalog-friendly"
import { QUICK_KINDS } from "@/entities/flow/model/new-step-name"

describe("QUICK_KINDS", () => {
  it("are plain-titled kinds, never raw type names", () => {
    expect(QUICK_KINDS.length).toBe(6)

    for (const k of QUICK_KINDS) expect(friendlyOf(k).title).not.toBe(k)
  })
})
