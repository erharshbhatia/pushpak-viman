import { describe, expect, it } from "vitest"

import { isPreviewSession, isPydanticSchema } from "@/shared/api/builder/checks"
import { isBuilderSchema } from "@/shared/api/builder/schema-wire"
import { type WireSchemas, wireMismatch } from "@/shared/api/wire-schema"

const defs: WireSchemas = {
  Item: {
    type: "object",
    properties: {
      id: { type: "string" },
      count: { type: "integer" },
      note: { anyOf: [{ type: "string" }, { type: "null" }] },
      kind: { enum: ["A", "B"] },
      tags: { type: "array", items: { type: "string" } },
      extra: { type: "object", additionalProperties: { type: "number" } },
    },
    required: ["id", "count"],
  },
}
const item = { $ref: "Item" }

describe("wireMismatch", () => {
  it("passes a matching body, extra fields and absent optional fields included", () => {
    expect(wireMismatch({ id: "a", count: 1, more: true }, { schema: item, defs })).toBeNull()
    expect(
      wireMismatch(
        { id: "a", count: 1.5, note: null, kind: "B", tags: [], extra: { x: 1 } },
        { schema: item, defs },
      ),
    ).toBeNull()
  })

  it("names the first path that breaks the schema", () => {
    const cases: [unknown, string][] = [
      [null, "$"],
      [[], "$"],
      [{ count: 1 }, "$.id"],
      [{ id: 1, count: 1 }, "$.id"],
      [{ id: "a", count: 1, note: 3 }, "$.note"],
      [{ id: "a", count: 1, kind: "C" }, "$.kind"],
      [{ id: "a", count: 1, tags: ["x", 2] }, "$.tags[1]"],
      [{ id: "a", count: 1, extra: { y: "1" } }, "$.extra.y"],
    ]

    expect(cases.map(([value]) => wireMismatch(value, { schema: item, defs }))).toEqual(
      cases.map(([, path]) => path),
    )
  })

  it("reports a $ref to no schema", () => {
    expect(wireMismatch({}, { schema: { $ref: "Missing" }, defs })).toBe(
      "$ (no schema named Missing)",
    )
  })
})

describe("builder response checks", () => {
  it("check generated components and record where a body failed", () => {
    const problems: string[] = []
    const isActivated = isBuilderSchema("ActivatedOut")

    expect(isActivated({ ref: "g@2", previous: null, changed: true }, problems)).toBe(true)
    expect(isActivated({ ref: "g@2", previous: "1", changed: true }, problems)).toBe(false)
    expect(problems).toEqual(["$.previous"])
  })

  it("takes a field with a default left out, as the engine drops `remove_check: false`", () => {
    const isFixTarget = isBuilderSchema("FixTarget")
    const target = {
      node: "done_failed",
      edge: null,
      entry_index: null,
      check: "outcome",
      fixture: "ticket_opened",
      setting: null,
    }

    expect(isFixTarget(target)).toBe(true)
    expect(isFixTarget({ ...target, remove_check: "no" })).toBe(false)
  })

  it("takes a session without `mode`, as dto.ts types it", () => {
    const problems: string[] = []

    expect(isPreviewSession({ preview_id: "p" }, problems)).toBe(false)
    expect(problems[0]).not.toBe("$.mode")
  })

  it("checks a JSON Schema answer loosely: known keywords typed, others free", () => {
    expect(isPydanticSchema({ type: "object", properties: { a: { type: "string" } }, x: 1 })).toBe(
      true,
    )
    expect(isPydanticSchema({ properties: { a: { type: 3 } } })).toBe(false)
  })
})
