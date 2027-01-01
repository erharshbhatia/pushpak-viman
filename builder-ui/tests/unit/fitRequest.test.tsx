// @vitest-environment jsdom
import { renderHook } from "@testing-library/react"
import { describe, expect, it } from "vitest"

import { useFitRequest } from "@/features/flow-canvas/model/use-fit-request"

describe("useFitRequest", () => {
  it("asks for the first fit, is used up once taken, and can be asked again or dropped", () => {
    const { result, rerender } = renderHook(() => useFitRequest())
    const first = result.current

    expect(first.take()).toBe(true)
    expect(first.take()).toBe(false)
    first.ask()
    expect(first.take()).toBe(true)
    first.ask()
    first.drop()
    expect(first.take()).toBe(false)
    rerender()
    expect(result.current).toBe(first)
  })
})
