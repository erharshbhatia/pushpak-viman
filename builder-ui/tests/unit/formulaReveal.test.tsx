/**
 * Plain settings words and the "Show formula" toggle: ops see "Text", "ready-made flow" and a
 * sentence by default, never a type name, a formula or a code; the formula is one link away.
 */
import { renderToStaticMarkup } from "react-dom/server"
import { afterEach, describe, expect, it, vi } from "vitest"

import { plainType } from "@/entities/flow/model/plain-words"
import { valueWords, whenWords } from "@/pages/draft/model/editors/decide/rule-summary"
import { FormulaReveal } from "@/pages/draft/ui/values/FormulaReveal"

describe("plainType", () => {
  it("says Text, Number and Yes/No instead of the engine type", () => {
    expect(plainType("string")).toBe("Text")
    expect(plainType("int")).toBe("Whole number")
    expect(plainType("bool")).toBe("Yes/No")
    expect(plainType("decimal")).toBe("Number")
  })
  it("reads lists and named types", () => {
    expect(plainType("list<string>")).toBe("List of text")
    expect(plainType("local.Gpu_reading")).toBe("GPU reading")
  })
})

describe("rule summaries", () => {
  it("describe a result without code", () => {
    expect(valueWords("'Check the instance'")).toBe("Check the instance")
    expect(valueWords("ctx.account.account_id")).toBe("Account › Account ID")
    expect(valueWords("size(ctx.items) > 2 ? 1 : 2")).toBe("set by a formula")
    expect(valueWords(undefined)).toBe("nothing yet")
  })
  it("describe a condition, or stand in for one", () => {
    expect(whenWords("", [])).toBe("no condition yet")
    expect(whenWords("ctx.items.exists_one(i, i.open)", [])).toBe("a custom rule")
  })
})

const render = () =>
  renderToStaticMarkup(
    <FormulaReveal storeKey="g:nodes.n.x" summary="Set by a formula" testId="f">
      <textarea data-testid="raw">{"ctx.amount > 0"}</textarea>
    </FormulaReveal>,
  )

describe("FormulaReveal", () => {
  afterEach(() => vi.unstubAllGlobals())

  it("is closed by default: a plain summary and the link, no formula", () => {
    const html = render()

    expect(html).toContain("Set by a formula")
    expect(html).toContain("Show formula")
    expect(html).not.toContain("ctx.amount")
  })

  it("opens from what the browser remembers, with the formula and a way to hide it", () => {
    vi.stubGlobal("window", {
      localStorage: { getItem: (k: string) => (k.endsWith("g:nodes.n.x") ? "1" : null) },
    })
    const html = render()

    expect(html).toContain("ctx.amount")
    expect(html).toContain("Hide formula")
    expect(html).not.toContain("Set by a formula")
  })

  it("survives blocked storage", () => {
    vi.stubGlobal("window", {
      localStorage: {
        getItem: () => {
          throw new Error("blocked")
        },
      },
    })
    expect(render()).toContain("Show formula")
  })
})
