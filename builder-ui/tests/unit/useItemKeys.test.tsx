// @vitest-environment jsdom
/**
 * useItemKeys (draft condition and policy rows): a row keeps its React key while it is the same
 * object, a row edited in place keeps the key of the row it replaced, and a new row gets a new key.
 */
import { cleanup, renderHook } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"

import { useItemKeys } from "@/pages/draft/model/use-item-keys"

afterEach(() => {
  cleanup()
})

/** The hook over a list the test swaps with `rerender`. */
function keysFor(first: readonly object[]) {
  return renderHook(({ items }) => useItemKeys(items), { initialProps: { items: first } })
}

const A = { field: "amount", op: ">", value: 100 }
const B = { field: "status", op: "==", value: "open" }
const C = { field: "channel", op: "==", value: "WEB" }

describe("useItemKeys", () => {
  it("gives each item its own key", () => {
    const { result } = keysFor([A, B, C])

    expect(result.current).toHaveLength(3)
    expect(new Set(result.current).size).toBe(3)
  })

  it("keeps the keys for the same list, and for a new list with the same contents", () => {
    const items = [A, B, C]
    const { result, rerender } = keysFor(items)
    const before = result.current

    rerender({ items })
    expect(result.current).toBe(before)
    rerender({ items: [{ ...A }, { ...B }, { ...C }] })
    expect(result.current).toEqual(before)
  })

  it("keeps each remaining row's key when a row above is removed", () => {
    const { result, rerender } = keysFor([A, B, C])
    const [, keyB, keyC] = result.current

    rerender({ items: [B, C] })
    expect(result.current).toEqual([keyB, keyC])
  })

  it("hands a row edited in place the key of the row it replaced", () => {
    const { result, rerender } = keysFor([A, B, C])
    const before = result.current

    rerender({ items: [A, { ...B, value: "closed" }, C] })
    expect(result.current).toEqual(before)
  })

  it("gives a new key to a row added at the start or the end", () => {
    const { result, rerender } = keysFor([A, B])
    const [keyA, keyB] = result.current

    rerender({ items: [C, A, B] })
    const [first, ...rest] = result.current

    expect(rest).toEqual([keyA, keyB])
    expect([keyA, keyB]).not.toContain(first)

    const added = { field: "language", op: "==", value: "bn" }

    rerender({ items: [C, A, B, added] })
    expect(result.current.slice(0, 3)).toEqual([first, keyA, keyB])
    expect([first, keyA, keyB]).not.toContain(result.current[3])
  })
})
