/**
 * The flow tab's node panel gets the same handlers for a node on
 * every render (`useFlowPanel` through `perKey`), so an editor that depends on their identity is
 * not handed a new environment each time the document changes.
 */
import { describe, expect, it } from "vitest"

import { perKey } from "@/pages/draft/model/per-key"

const make = (id: string) => ({ id })

describe("perKey: one value per key, made once", () => {
  it("gives the same value back for a key, and a different one for another key", () => {
    let made = 0
    const handlersFor = perKey((id: string) => {
      made += 1

      return { onEdit: () => id }
    })
    const a = handlersFor("ask")

    expect(handlersFor("ask")).toBe(a)
    expect(handlersFor("ask").onEdit).toBe(a.onEdit)
    const b = handlersFor("tell")

    expect(b).not.toBe(a)
    expect(b.onEdit()).toBe("tell")
    expect(made).toBe(2)
  })

  it("a new perKey starts empty (the hook makes one when what the handlers close over changes)", () => {
    const first = perKey(make)
    const second = perKey(make)

    expect(second("ask")).not.toBe(first("ask"))
    expect(second("ask")).toEqual(first("ask"))
  })
})
