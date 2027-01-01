import { describe, expect, it } from "vitest"

import { randomUuid } from "@/shared/lib/random-uuid"

const V4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/

describe("randomUuid", () => {
  it("uses crypto.randomUUID when the page is a secure context", () => {
    const api = {
      randomUUID: () => "11111111-2222-4333-8444-555555555555" as const,
      getRandomValues: crypto.getRandomValues.bind(crypto),
    }

    expect(randomUuid(api)).toBe("11111111-2222-4333-8444-555555555555")
  })

  it("builds a v4 UUID from getRandomValues on a plain-HTTP page (no randomUUID)", () => {
    const api = { getRandomValues: crypto.getRandomValues.bind(crypto) }
    const ids = new Set(Array.from({ length: 50 }, () => randomUuid(api)))

    for (const id of ids) expect(id).toMatch(V4)

    expect(ids.size).toBe(50)
  })

  it("sets the version and variant bits whatever the random bytes are", () => {
    const api = {
      getRandomValues: <T extends ArrayBufferView | null>(a: T) => {
        if (a !== null) new Uint8Array(a.buffer).fill(0xff)

        return a
      },
    }

    expect(randomUuid(api)).toBe("ffffffff-ffff-4fff-bfff-ffffffffffff")
  })
})
