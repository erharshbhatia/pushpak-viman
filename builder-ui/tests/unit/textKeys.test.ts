/** textKeys: React keys from each item's text, unique even when texts repeat or look numbered. */
import { describe, expect, it } from "vitest"

import { textKeys } from "@/shared/lib/text-keys"

/** The keys alone, for texts that are their own items. */
function keysOf(texts: string[]): string[] {
  return textKeys(texts, (text) => text).map(([key]) => key)
}

describe("textKeys", () => {
  it("keys each item by its text, in order, with the item beside its key", () => {
    const items = [{ id: "pay" }, { id: "ask" }]

    expect(textKeys(items, (item) => item.id)).toEqual([
      ["pay", items[0]],
      ["ask", items[1]],
    ])
  })

  it("numbers a repeated text from #2", () => {
    expect(keysOf(["a", "b", "a", "a"])).toEqual(["a", "b", "a#2", "a#3"])
  })

  it("gives no key twice when a text already looks like a numbered repeat", () => {
    expect(keysOf(["a", "a#2", "a"])).toEqual(["a", "a#2", "a#3"])
    expect(keysOf(["a", "a", "a#2"])).toEqual(["a", "a#2", "a#2#2"])
  })

  it("keeps every key unique on a long mixed list", () => {
    const keys = keysOf(["a", "a#2", "a", "a#3", "a", "a#2", "b", "a"])

    expect(new Set(keys).size).toBe(keys.length)
  })

  it("is empty for no items", () => {
    expect(textKeys([], (text: string) => text)).toEqual([])
  })
})
