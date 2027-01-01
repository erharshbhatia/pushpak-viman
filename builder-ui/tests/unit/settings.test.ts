/** Settings sections, the policy decision table, template completion, schema help. */
import { describe, expect, it } from "vitest"

import {
  freshKey,
  paramFromText,
  paramKind,
  removeEntry,
  renameEntry,
  revertSettings,
  settingsPart,
  splitLines,
  splitList,
  withKey,
} from "@/entities/flow/model/sections"
import {
  celFromText,
  celText,
  moveRow,
  newRow,
  policyTable,
  setCell,
  withTable,
} from "@/pages/draft/model/settings/policy-table"
import { enumOptions, fieldHelp, definition } from "@/pages/draft/model/settings/schema-help"
import {
  applyCompletion,
  templateCompletions,
} from "@/pages/draft/model/settings/template-completions"
import type { PydanticSchema } from "@/shared/api/builder/json-schema"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

import { graphFixture } from "./fixtures"
import { objectAt, objectsAt } from "./support/json"

describe("sections", () => {
  it("the Settings part leaves out the canvas keys; reverting it keeps unsaved canvas edits", () => {
    const loaded: JsonObject = {
      graph: { title: "Old" },
      entry: "a",
      nodes: { a: { type: "FAIL" } },
      params: { n: 1 },
    }
    const current: JsonObject = {
      graph: { title: "New" },
      entry: "b",
      nodes: { a: { type: "FAIL" }, b: { type: "FAIL" } },
      prompts: { p: "x" },
    }

    expect(settingsPart(current)).toEqual({
      graph: { title: "New" },
      entry: "b",
      prompts: { p: "x" },
    })
    // `entry` is a Settings field (General): reverting puts it back; the canvas's nodes stay.
    expect(revertSettings({ current, loaded })).toEqual({
      graph: { title: "Old" },
      entry: "a",
      params: { n: 1 },
      nodes: current.nodes,
    })
  })

  it("changes one key and keeps every other key, unknown ones included", () => {
    const doc: JsonObject = {
      graph: { id: "g" },
      nodes: { a: { type: "FAIL" } },
      x_future: { keep: true },
    }
    const next = withKey({ document: doc, key: "params", value: { n: 1 } })

    expect(next).toEqual({ ...doc, params: { n: 1 } })
    expect(doc).not.toHaveProperty("params")
  })

  it("renames an entry in place and refuses a clash or an empty name", () => {
    const map = { a: 1, b: 2, c: 3 }

    expect(
      Object.keys(defined(renameEntry({ map, from: "b", to: "z" }), "map with b renamed")),
    ).toEqual(["a", "z", "c"])
    expect(renameEntry({ map, from: "b", to: "c" })).toBeNull()
    expect(renameEntry({ map, from: "b", to: "" })).toBeNull()
    expect(removeEntry(map, "a")).toEqual({ b: 2, c: 3 })
    expect(freshKey(map, "a")).toBe("a_2")
    expect(freshKey(map, "d")).toBe("d")
  })

  it("types param values from text by their kind", () => {
    expect(paramFromText("3", "number")).toBe(3)
    // A number param stays a number: text that is not a number stores 0.
    expect(paramFromText("x", "number")).toBe(0)
    expect(paramFromText("true", "boolean")).toBe(true)
    expect(paramFromText("16m", "string")).toBe("16m")
    expect(paramKind(2)).toBe("number")
    expect(paramKind(false)).toBe("boolean")
    expect(paramKind("a")).toBe("string")
  })

  it("splits lists by comma or newline, lines by newline only", () => {
    expect(splitList("a, b\n c,,")).toEqual(["a", "b", "c"])
    expect(splitLines("one, two\n three ")).toEqual(["one, two", "three"])
  })
})

describe("policy decision table", () => {
  const spec = graphFixture("restart_instance").spec
  const policies = objectAt(spec.policies, "policies")
  const cooldown = objectAt(policies.cooldown, "policies.cooldown")

  it("reads a stored policy as rows and output columns", () => {
    const table = policyTable(cooldown)

    expect(table.columns).toEqual(Object.keys(objectAt(cooldown.output, "cooldown.output")))
    expect(table.rows.map((r) => r.id)).toEqual(["C1_RESTING", "C2_RESTED", "C3_FREE"])
    expect(table.onUnknown).toEqual({ expired: false, blocked: true })
  })

  it("writes an unchanged table back losslessly", () => {
    expect(withTable(cooldown, policyTable(cooldown))).toEqual(cooldown)
  })

  it("keeps unknown policy and rule keys", () => {
    const policy = {
      rules: [{ id: "R1", when: "true", then: {}, note: "x" }],
      output: {},
      x_extra: 1,
    }
    const back = withTable(policy, policyTable(policy))

    expect(back.x_extra).toBe(1)
    expect(defined(objectsAt(back.rules, "rules")[0], "first rule read back").note).toBe("x")
  })

  it("edits cells as CEL text: literals typed, empty cell unsets", () => {
    const row = defined(policyTable(cooldown).rows[0], "first policy table row")

    expect(setCell({ row, column: "blocked", text: "false" }).then.blocked).toBe(false)
    expect(setCell({ row, column: "until", text: "" }).then).not.toHaveProperty("until")
    expect(setCell({ row, column: "until", text: 'now + duration("1h")' }).then.until).toBe(
      'now + duration("1h")',
    )
    expect(celFromText("42")).toBe(42)
    expect(celText(true)).toBe("true")
    expect(celText("ctx.a")).toBe("ctx.a")
  })

  it("reorders rows (first match wins) and adds fresh rule ids", () => {
    const rows = policyTable(cooldown).rows

    expect(moveRow({ rows, index: 0, delta: 1 }).map((r) => r.id)).toEqual([
      "C2_RESTED",
      "C1_RESTING",
      "C3_FREE",
    ])
    expect(moveRow({ rows, index: 0, delta: -1 })).toBe(rows)
    expect(newRow(rows).id).toBe("R4")
  })
})

describe("template completion", () => {
  const scope = {
    filters: ["datetime", "mask", "upper"],
    ctx: ["account", "amount"],
    params: ["max_tries"],
  }

  it("completes filters after a pipe inside an expression block", () => {
    const text = "{{ ctx.amount | d"

    expect(templateCompletions({ text, caret: text.length, scope })).toEqual([
      { insert: "datetime", replace: 1, kind: "filter" },
    ])
  })

  it("completes ctx slots and params", () => {
    const text = "Due {{ ctx.a"

    expect(templateCompletions({ text, caret: text.length, scope }).map((c) => c.insert)).toEqual([
      "account",
      "amount",
    ])
    const p = "{% if params.m"

    expect(templateCompletions({ text: p, caret: p.length, scope }).map((c) => c.insert)).toEqual([
      "max_tries",
    ])
  })

  it("completes nothing outside a block", () => {
    const text = "Plain | i"

    expect(templateCompletions({ text, caret: text.length, scope })).toEqual([])
    const closed = "{{ ctx.amount }} | i"

    expect(templateCompletions({ text: closed, caret: closed.length, scope })).toEqual([])
  })

  it("applies a completion at the caret", () => {
    const text = "{{ ctx.am }}"
    const caret = "{{ ctx.am".length
    const [c] = templateCompletions({ text, caret, scope })

    expect(applyCompletion({ text, caret, completion: defined(c, "amount completion") })).toEqual({
      text: "{{ ctx.amount }}",
      caret: "{{ ctx.amount".length,
    })
  })
})

describe("schema help", () => {
  // The shape `GET /catalog/graph-schema` returns (Pydantic: $defs, $ref, anyOf for optionals).
  const schema: PydanticSchema = {
    properties: { requires: { anyOf: [{ $ref: "#/$defs/RequiresSpec" }, { type: "null" }] } },
    $defs: {
      RequiresSpec: {
        properties: {
          assurance: { anyOf: [{ enum: ["L0", "L1", "L2"], type: "string" }, { type: "null" }] },
        },
      },
      FactSource: { description: "Where a value comes from", enum: ["ENTERPRISE", "COMPUTED"] },
      ContextSlotSpec: {
        required: ["type", "source"],
        properties: { source: { $ref: "#/$defs/FactSource" } },
      },
      Identifier: { pattern: "^[a-z]+$", type: "string" },
      GraphManifest: { required: ["id"], properties: { id: { $ref: "#/$defs/Identifier" } } },
    },
  }

  it("reads enum options through anyOf and $ref", () => {
    expect(
      fieldHelp({ schema, owner: definition(schema, "RequiresSpec"), field: "assurance" }).options,
    ).toEqual(["L0", "L1", "L2"])
    expect(enumOptions({ schema, name: "FactSource" })).toEqual(["ENTERPRISE", "COMPUTED"])
    expect(enumOptions({ schema: undefined, name: "FactSource", fallback: ["X"] })).toEqual(["X"])
  })

  it("reads descriptions, patterns and required flags", () => {
    const source = fieldHelp({
      schema,
      owner: definition(schema, "ContextSlotSpec"),
      field: "source",
    })

    expect(source).toMatchObject({ required: true, description: "Where a value comes from" })
    expect(
      fieldHelp({ schema, owner: definition(schema, "GraphManifest"), field: "id" }),
    ).toMatchObject({
      required: true,
      pattern: "^[a-z]+$",
    })
    expect(fieldHelp({ schema: undefined, owner: undefined, field: "x" })).toEqual({
      required: false,
    })
  })
})
