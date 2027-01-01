import { describe, expect, it } from "vitest"

import { classify, nodeForm } from "@/entities/flow/model/schema-form"

import { catalogFixture } from "./fixtures"

describe("classify", () => {
  const none = {}

  it("maps primitives, enums and unions", () => {
    expect(classify({ property: { type: "string" }, defs: none, name: "save_as" })).toEqual({
      kind: "text",
    })
    expect(classify({ property: { type: "string" }, defs: none, name: "message" })).toEqual({
      kind: "longtext",
    })
    expect(classify({ property: { type: "integer" }, defs: none, name: "n" })).toEqual({
      kind: "number",
    })
    expect(classify({ property: { type: "boolean" }, defs: none, name: "b" })).toEqual({
      kind: "boolean",
    })
    expect(classify({ property: { enum: ["A", "B"] }, defs: none, name: "mode" })).toEqual({
      kind: "enum",
      options: ["A", "B"],
    })
    expect(
      classify({
        property: { anyOf: [{ type: "string" }, { type: "null" }] },
        defs: none,
        name: "x",
      }),
    ).toEqual({
      kind: "text",
    })
    expect(
      classify({
        property: { anyOf: [{ type: "string" }, { type: "integer" }] },
        defs: none,
        name: "value",
      }),
    ).toEqual({
      kind: "cel",
    })
    expect(classify({ property: { type: "object" }, defs: none, name: "map" })).toEqual({
      kind: "json",
    })
    expect(
      classify({
        property: { anyOf: [{ type: "object" }, { type: "string" }] },
        defs: none,
        name: "mixed",
      }),
    ).toEqual({
      kind: "json",
    })
  })

  it("follows $ref into $defs", () => {
    const defs = { Mode: { enum: ["X", "Y"] } }

    expect(classify({ property: { $ref: "#/$defs/Mode" }, defs, name: "mode" })).toEqual({
      kind: "enum",
      options: ["X", "Y"],
    })
  })
})

describe("nodeForm", () => {
  it("leaves type, edges and description out of the field plan", () => {
    const form = nodeForm({
      properties: {
        type: { const: "X" },
        edges: { type: "object" },
        description: { type: "string" },
        save_as: { type: "string" },
      },
      required: ["save_as"],
    })

    expect(form.fields).toEqual([{ name: "save_as", kind: "text", required: true }])
    expect(form.schema.required).toEqual(["label", "save_as"])
  })

  it("builds a form for every catalog node type", () => {
    const catalog = catalogFixture()

    expect(Object.keys(catalog.forms)).toHaveLength(18)

    for (const form of Object.values(catalog.forms)) {
      expect(form.schema.type).toBe("object")
      expect(form.uischema.type).toBe("VerticalLayout")
    }
  })
})
