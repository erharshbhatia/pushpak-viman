// @vitest-environment jsdom
/**
 * The shared hooks in src/shared/hooks that no page test covers on its own: the session check,
 * timers, listeners, the media query, the resize observer and stored state. useConsoleScope and
 * useSidebarRail are covered in consoleUi and consoleShell.
 */
import { act, cleanup, renderHook } from "@testing-library/react"
import type { ReactNode } from "react"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { afterEach, describe, expect, it, vi } from "vitest"

import { useDelayedToggle } from "@/shared/hooks/use-delayed-toggle"
import { useEventListener } from "@/shared/hooks/use-event-listener"
import { useGraphId } from "@/shared/hooks/use-graph-id"
import { useHotkey } from "@/shared/hooks/use-hotkey"
import { useLatest } from "@/shared/hooks/use-latest"
import { useIsMobile } from "@/shared/hooks/use-mobile"
import { useNow } from "@/shared/hooks/use-now"
import { useResizeObserver } from "@/shared/hooks/use-resize-observer"
import { useStoredState, type StorageCodec } from "@/shared/hooks/use-stored-state"
import { defined } from "@/shared/lib/defined"

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  window.localStorage.clear()
})

/** Moves the fake clock on by `ms`, letting React apply what the timers set. */
function advance(ms: number): void {
  act(() => {
    vi.advanceTimersByTime(ms)
  })
}

/** A router at `path`, rendering the hook on the `/flows/:graphId` route or on a route without it. */
function routerAt(path: string) {
  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/flows/:graphId" element={children} />
          <Route path="*" element={children} />
        </Routes>
      </MemoryRouter>
    )
  }
}

/** Presses `key` on `target`, bubbling up to window; returns the event to check. */
function press(key: string, init: KeyboardEventInit, target: EventTarget = window): KeyboardEvent {
  const event = new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true, ...init })

  target.dispatchEvent(event)

  return event
}

/** A matchMedia whose answer starts as `matches`; the returned function changes it and tells listeners. */
function stubMedia(matches: boolean): (next: boolean) => void {
  const listeners = new Set<() => void>()
  const media = {
    matches,
    addEventListener: (_type: string, listener: () => void) => listeners.add(listener),
    removeEventListener: (_type: string, listener: () => void) => listeners.delete(listener),
  }

  vi.stubGlobal("matchMedia", () => media)

  return (next) => {
    media.matches = next

    for (const listener of listeners) listener()
  }
}

/** What the test sees of one resize observer: its callback, what it watches, whether it stopped. */
interface ObserverRecord {
  notify: () => void
  observed: Element[]
  disconnected: boolean
}

/** Stands in for ResizeObserver (jsdom has none); returns the observers made, in order. */
function stubResizeObserver(): ObserverRecord[] {
  const observers: ObserverRecord[] = []

  vi.stubGlobal(
    "ResizeObserver",
    class {
      private readonly record: ObserverRecord

      constructor(callback: () => void) {
        this.record = { notify: callback, observed: [], disconnected: false }
        observers.push(this.record)
      }

      observe(element: Element) {
        this.record.observed.push(element)
      }

      disconnect() {
        this.record.disconnected = true
      }
    },
  )

  return observers
}

/** A number stored as text; nothing stored (or not a number) reads as 0, and 0 is not stored. */
const counter: StorageCodec<number> = {
  read: (raw) => Number(raw ?? "0") || 0,
  write: (value) => (value === 0 ? null : String(value)),
}

describe("useDelayedToggle", () => {
  it("turns on only after the pause, and off at once", () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useDelayedToggle(200))

    act(() => result.current[1](true))
    advance(199)
    expect(result.current[0]).toBe(false)
    advance(1)
    expect(result.current[0]).toBe(true)
    act(() => result.current[1](false))
    expect(result.current[0]).toBe(false)
  })

  it("stays off when turned off before the pause ends", () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useDelayedToggle(200))

    act(() => result.current[1](true))
    advance(100)
    act(() => result.current[1](false))
    advance(500)
    expect(result.current[0]).toBe(false)
  })
})

describe("useEventListener", () => {
  it("calls the latest handler, and stops when disabled or unmounted", () => {
    const first = vi.fn()
    const second = vi.fn()
    const { rerender, unmount } = renderHook(
      ({ handler, enabled }) =>
        useEventListener({ target: "window", type: "resize", handler, enabled }),
      { initialProps: { handler: first, enabled: true } },
    )

    window.dispatchEvent(new Event("resize"))
    expect(first).toHaveBeenCalledTimes(1)

    rerender({ handler: second, enabled: true })
    window.dispatchEvent(new Event("resize"))
    expect(first).toHaveBeenCalledTimes(1)
    expect(second).toHaveBeenCalledTimes(1)

    rerender({ handler: second, enabled: false })
    window.dispatchEvent(new Event("resize"))
    expect(second).toHaveBeenCalledTimes(1)

    rerender({ handler: second, enabled: true })
    unmount()
    window.dispatchEvent(new Event("resize"))
    expect(second).toHaveBeenCalledTimes(1)
  })

  it("listens on document when asked", () => {
    const handler = vi.fn()

    renderHook(() => useEventListener({ target: "document", type: "visibilitychange", handler }))
    document.dispatchEvent(new Event("visibilitychange"))
    expect(handler).toHaveBeenCalledTimes(1)
  })
})

describe("useGraphId", () => {
  it("reads :graphId from the route", () => {
    const { result } = renderHook(() => useGraphId(), {
      wrapper: routerAt("/flows/restart_instance"),
    })

    expect(result.current).toBe("restart_instance")
  })

  it("throws on a route without :graphId", () => {
    // React reports the thrown render error to the console; keep the test output clean.
    vi.spyOn(console, "error").mockImplementation(() => undefined)

    expect(() => renderHook(() => useGraphId(), { wrapper: routerAt("/help") })).toThrow(
      "route without :graphId",
    )
  })
})

describe("useHotkey", () => {
  it("runs on Ctrl or ⌘ with the exact key, and prevents the browser's own action", () => {
    const handler = vi.fn()

    renderHook(() => useHotkey({ key: "s", handler }))

    expect(press("s", { ctrlKey: true }).defaultPrevented).toBe(true)
    expect(press("s", { metaKey: true }).defaultPrevented).toBe(true)
    expect(handler).toHaveBeenCalledTimes(2)

    expect(press("s", {}).defaultPrevented).toBe(false)
    expect(press("S", { ctrlKey: true }).defaultPrevented).toBe(false)
    expect(handler).toHaveBeenCalledTimes(2)
  })

  it("leaves the key to a text field when told to", () => {
    const input = document.body.appendChild(document.createElement("input"))
    const inFields = vi.fn()
    const notInFields = vi.fn()

    renderHook(() => useHotkey({ key: "b", handler: inFields }))
    renderHook(() => useHotkey({ key: "b", handler: notInFields, notInFields: true }))
    press("b", { ctrlKey: true }, input)
    input.remove()

    expect(inFields).toHaveBeenCalledTimes(1)
    expect(notInFields).not.toHaveBeenCalled()
  })
})

describe("useLatest", () => {
  it("holds the value of the last render in the same ref", () => {
    const { result, rerender } = renderHook(({ value }) => useLatest(value), {
      initialProps: { value: 1 },
    })
    const ref = result.current

    rerender({ value: 2 })
    expect(result.current).toBe(ref)
    expect(ref.current).toBe(2)
  })
})

describe("useIsMobile", () => {
  it("follows the narrow-screen media query", () => {
    const change = stubMedia(false)
    const { result } = renderHook(() => useIsMobile())

    expect(result.current).toBe(false)
    act(() => change(true))
    expect(result.current).toBe(true)
  })
})

describe("useNow", () => {
  it("ticks every interval while active, and holds still when not", () => {
    vi.useFakeTimers({ now: 1_000_000 })
    const { result, rerender } = renderHook(({ active }) => useNow(1000, active), {
      initialProps: { active: true },
    })

    expect(result.current).toBe(1_000_000)
    advance(1000)
    expect(result.current).toBe(1_001_000)

    rerender({ active: false })
    advance(5000)
    expect(result.current).toBe(1_001_000)
  })
})

describe("useResizeObserver", () => {
  it("reads the element at once, then once after a burst of resizes settles", () => {
    vi.useFakeTimers()
    const observers = stubResizeObserver()
    const element = document.createElement("div")
    const onResize = vi.fn()
    const { unmount } = renderHook(() =>
      useResizeObserver({ ref: { current: element }, onResize, debounceMs: 100 }),
    )
    const observer = defined(observers[0], "first observer")

    expect(onResize).toHaveBeenCalledExactlyOnceWith(element)
    expect(observer.observed).toEqual([element])

    observer.notify()
    advance(50)
    observer.notify()
    advance(99)
    expect(onResize).toHaveBeenCalledTimes(1)
    advance(1)
    expect(onResize).toHaveBeenCalledTimes(2)

    unmount()
    expect(observer.disconnected).toBe(true)
  })

  it("does nothing without an element", () => {
    const observers = stubResizeObserver()
    const onResize = vi.fn()

    renderHook(() => useResizeObserver({ ref: { current: null }, onResize, debounceMs: 100 }))
    expect(onResize).not.toHaveBeenCalled()
    expect(observers).toEqual([])
  })
})

describe("useStoredState", () => {
  it("reads the stored value, and stores each value set", () => {
    window.localStorage.setItem("test.count", "3")
    const { result } = renderHook(() => useStoredState({ key: "test.count", codec: counter }))

    expect(result.current[0]).toBe(3)
    act(() => result.current[1](5))
    expect(result.current[0]).toBe(5)
    expect(window.localStorage.getItem("test.count")).toBe("5")
    act(() => result.current[1](0))
    expect(window.localStorage.getItem("test.count")).toBeNull()
  })

  it("stores the value read on mount only with writeOnMount", () => {
    const fresh: StorageCodec<string> = { read: (raw) => raw ?? "made-up", write: (v) => v }

    renderHook(() => useStoredState({ key: "test.plain", codec: fresh }))
    expect(window.localStorage.getItem("test.plain")).toBeNull()
    renderHook(() => useStoredState({ key: "test.kept", codec: fresh, writeOnMount: true }))
    expect(window.localStorage.getItem("test.kept")).toBe("made-up")
  })

  it("keeps the value for the page when storage is blocked", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("blocked")
    })
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("blocked")
    })
    const { result } = renderHook(() => useStoredState({ key: "test.count", codec: counter }))

    expect(result.current[0]).toBe(0)
    act(() => result.current[1](7))
    expect(result.current[0]).toBe(7)
  })
})
