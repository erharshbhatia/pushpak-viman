/** parseVersion: a version from a route or query string is a positive whole number, or nothing. */
import { describe, expect, it } from "vitest"

import { parseVersion } from "@/shared/lib/parse-version"

describe("parseVersion", () => {
  it("reads a positive whole number", () => {
    expect(parseVersion("1")).toBe(1)
    expect(parseVersion("12")).toBe(12)
    expect(parseVersion("007")).toBe(7)
  })

  it("is null when there is no value", () => {
    expect(parseVersion(null)).toBeNull()
    expect(parseVersion(undefined)).toBeNull()
    expect(parseVersion("")).toBeNull()
  })

  it("is null for zero", () => {
    expect(parseVersion("0")).toBeNull()
    expect(parseVersion("000")).toBeNull()
  })

  it("is null for anything but digits", () => {
    for (const value of ["-1", "+1", "1.5", "1e3", " 1", "1 ", "v2", "0x10", "Infinity", "2a"]) {
      expect(parseVersion(value), value).toBeNull()
    }
  })
})
