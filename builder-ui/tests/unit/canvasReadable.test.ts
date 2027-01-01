/**
 * A readable canvas: compact cards all one size, a port per line of a guarded list, and
 * a line up the page drawn as a chip.
 */
import { describe, expect, it } from "vitest"

import {
  COMPACT_HEIGHT,
  COMPACT_WIDTH,
  compactGeometry,
  compactWidth,
} from "@/entities/flow/model/card"

const exit = (label: string) => ({
  label,
  text: label,
  required: false,
  common: false,
  open: false,
})

describe("compact cards", () => {
  it("are one height, and one, two or three grid widths wide", () => {
    expect(compactWidth(1)).toBe(COMPACT_WIDTH)
    expect(compactWidth(3)).toBe(COMPACT_WIDTH)
    expect(compactWidth(4)).toBeGreaterThan(2 * COMPACT_WIDTH)
    expect(compactWidth(20)).toBe(compactWidth(9))
    const story = { message: "Hello there", buttons: [], lines: [], kind: "Talk" }
    const one = compactGeometry(story, [exit("next")])
    const many = compactGeometry(story, ["a", "b", "c", "d", "e"].map(exit))
    const none = compactGeometry(story, [])

    for (const g of [one, many, none]) expect(g.height).toBe(COMPACT_HEIGHT)

    expect(one.summary).toBe("“Hello there”")
    // Ports on the bottom edge, one per exit, in order.
    expect(many.exits.map((e) => e.port.y)).toEqual(Array(5).fill(COMPACT_HEIGHT))
    const xs = many.exits.map((e) => e.port.x)

    expect([...xs].toSorted((a, b) => a - b)).toEqual(xs)
  })
})
