/** JSON text read into checked JSON values (`parseJson`, `isJsonValue`). */
import { describe, expect, it } from "vitest"

import { isJsonValue, parseJson } from "@/shared/lib/json"

describe("parseJson", () => {
  it("reads every kind of JSON value", () => {
    expect(parseJson('{"a":[1,"two",true,null,{"b":2.5}]}')).toEqual({
      a: [1, "two", true, null, { b: 2.5 }],
    })
    expect(parseJson("42")).toBe(42)
    expect(parseJson('"text"')).toBe("text")
    expect(parseJson("null")).toBeNull()
  })

  it("throws a SyntaxError for text that is not JSON", () => {
    for (const text of ["", "{", "undefined", "{'a':1}"])
      expect(() => parseJson(text)).toThrow(SyntaxError)
  })
})

describe("isJsonValue", () => {
  it("accepts JSON all the way down and refuses anything else", () => {
    expect(isJsonValue({ a: [1, "x", false, null, { b: {} }] })).toBe(true)
    expect(isJsonValue(undefined)).toBe(false)
    expect(isJsonValue({ a: undefined })).toBe(false)
    expect(isJsonValue([1, () => 2])).toBe(false)
    expect(isJsonValue({ count: 1n })).toBe(false)
  })
})
