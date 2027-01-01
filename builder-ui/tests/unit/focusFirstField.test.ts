/**
 * "＋ new …" opens the step it made and focuses its first field once its panel mounts. The wait
 * ends at the author's next action, so a late focus never lands in that step's panel when it is
 * opened again later (an action search once reopened under a test).
 */
import { afterEach, describe, expect, it, vi } from "vitest"

import { focusFirstField } from "@/pages/draft/model/focus-field"
import { defined } from "@/shared/lib/defined"

type Listener = () => void

function fakeDocument() {
  const listeners = new Map<string, Set<Listener>>()
  let field: { focus: () => void } | null = null
  const doc = {
    querySelector: () => (field ? { querySelector: () => field } : null),
    addEventListener: (type: string, fn: Listener) => {
      if (!listeners.has(type)) listeners.set(type, new Set())

      defined(listeners.get(type), `${type} listener`).add(fn)
    },
    removeEventListener: (type: string, fn: Listener) => listeners.get(type)?.delete(fn),
  }

  return {
    doc,
    mount: (f: { focus: () => void }) => (field = f),
    fire: (type: string) => [...(listeners.get(type) ?? [])].forEach((fn) => fn()),
    count: () => [...listeners.values()].reduce((n, s) => n + s.size, 0),
  }
}

describe("focusFirstField", () => {
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it("focuses the field once the panel mounts, then stops listening", () => {
    vi.useFakeTimers()
    const fake = fakeDocument()

    vi.stubGlobal("document", fake.doc)
    const focus = vi.fn()

    focusFirstField("made")
    fake.mount({ focus })
    vi.advanceTimersByTime(100)
    expect(focus).toHaveBeenCalledTimes(1)
    expect(fake.count()).toBe(0)
  })

  it("gives up at the author’s next action: a later reopening is not focused", () => {
    vi.useFakeTimers()
    const fake = fakeDocument()

    vi.stubGlobal("document", fake.doc)
    const focus = vi.fn()

    focusFirstField("made")
    fake.fire("pointerdown")
    fake.mount({ focus })
    vi.advanceTimersByTime(2_000)
    expect(focus).not.toHaveBeenCalled()
    expect(fake.count()).toBe(0)
  })
})
