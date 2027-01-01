import { describe, expect, it } from "vitest"

import { formsOf } from "@/entities/flow/model/catalog"
import type { ScopeEntry } from "@/entities/flow/model/data-scope"
import { nodeConfigOf, nodePropertiesOf } from "@/entities/flow/model/document"
import { getAt, setAt } from "@/entities/flow/model/json-path"
import { NODE_TYPES, type NodeTypeName } from "@/entities/flow/model/node-types"
import {
  idLike,
  itemFields,
  pickList,
  savedLists,
  setChooseMode,
  startLookupMode,
} from "@/pages/draft/model/editors/answers/choose-mode"
import type { FieldDef } from "@/pages/draft/model/editors/types"
import { editorFor, NODE_EDITORS } from "@/pages/draft/ui/editors/registry"
import type { PydanticSchema } from "@/shared/api/builder/json-schema"
import { defined } from "@/shared/lib/defined"
import { type JsonObject, type JsonValue } from "@/shared/lib/json"
import { unreachable } from "@/shared/lib/unreachable"

import { editorCatalogFixture, sampleNodes } from "./editorFixtures"
import { catalogFixture, graphFixture } from "./fixtures"
import { objectAt } from "./support/json"

const catalog = editorCatalogFixture()
const forms = formsOf(catalogFixture())
const samples = sampleNodes()
const COMMON = new Set(["type", "title", "edges", "description", "timeout", "guard"])

function configOf(node: JsonObject): JsonObject {
  const { type: _type, edges: _edges, ...config } = node

  return config
}

/** Through the canvas encoding and back: what an editor's write becomes in a save. */
function throughCanvas(nodeId: string, type: string, config: JsonObject): JsonObject {
  const plan = forms[type] ?? []
  const decoded = nodeConfigOf(nodePropertiesOf({ id: nodeId, config, plan }), plan)

  expect(decoded.problems).toEqual([])

  return decoded.config
}

/** A value of the right shape for a field, different from typical stored values. */
function sampleValue(field: FieldDef, current: JsonValue | undefined): JsonValue {
  switch (field.kind) {
    case "text":
    case "longtext":
      return "edited_text"
    case "number":
      return field.integer ? 7 : 0.5
    case "boolean":
      return current !== true
    case "enum":
      return "pattern"
    case "enumList":
      return ["attachment"]
    case "stringList":
      return ["FIRST", "SECOND"]
    case "cel":
      return "ctx.edited == 1"
    case "value":
      return "'edited value'"
    case "reasonCodes":
      return "['EDITED']"
    case "idempotencyKey":
      return "'edited:' + conversation.id"
    case "budget":
      return 6
    case "confidence":
      return 0.75
    case "duration":
      return "45m"
    case "intOrExpr":
      return 5
    case "ctxPath":
      return "ctx.edited"
    case "ref":
      return "edited_ref"
    case "typeRef":
      return "local.Edited"
    case "tool":
      return "engine.counter.get"
    case "toolList":
      return ["engine.counter.get"]
    case "subgraph":
      return "collect_feedback@1"
    case "eventSource":
      return "edited_source"
    case "hintList":
      return ["platform_rack_monitor"]
    case "outcome":
      return "EDITED"
    case "celMap":
      return { edited: "'value'" }
    case "refMap":
      return { "2": "edited_ref" }
    case "fieldSpecMap":
      return { edited: { type: "string", required: false } }
    case "object":
      return Object.fromEntries(
        field.fields.map((f) => [String(f.path[0]), sampleValue(f, undefined)]),
      )
    case "objectMap":
      return { edited_call: { tool: "engine.counter.get", input: { namespace: "'n'" } } }
    case "objectList":
      return [{ id: "other", label: "edited_ref" }]
    default:
      return unreachable(field)
  }
}

describe("the editor registry", () => {
  it("has one editor for each of the 18 node types, and the catalog has exactly those", () => {
    expect(Object.keys(NODE_EDITORS).toSorted()).toEqual([...NODE_TYPES].toSorted())
    expect(catalog.nodeTypes.map((t) => t.type).toSorted()).toEqual([...NODE_TYPES].toSorted())

    for (const type of NODE_TYPES) expect(editorFor(type)?.type).toBe(type)

    expect(editorFor("NOT_A_TYPE")).toBeNull()
  })
})

/** The object schema at a property (refs and the nullable `anyOf` resolved). */
function objectSchema(
  schema: PydanticSchema,
  property: PydanticSchema | undefined,
): PydanticSchema | undefined {
  let current = property

  for (let depth = 0; current && depth < 8; depth++) {
    if (current.$ref) current = schema.$defs?.[current.$ref.split("/").pop() ?? ""]
    else if (current.anyOf) current = current.anyOf.find((s) => s.type !== "null")
    else if (current.type === "array") current = current.items
    else if (current.properties) return current
    else if (typeof current.additionalProperties === "object")
      current = current.additionalProperties
    else return undefined
  }

  return current?.properties ? current : undefined
}

function expectCovers(
  schema: PydanticSchema,
  object: PydanticSchema,
  fields: readonly FieldDef[],
  skip: Set<string>,
) {
  const names = new Set(fields.map((f) => String(f.path[0])))
  const missing = Object.keys(object.properties ?? {}).filter((p) => !skip.has(p) && !names.has(p))

  expect(missing).toEqual([])

  for (const field of fields) {
    if (field.kind === "object" || field.kind === "objectMap" || field.kind === "objectList") {
      const nested = objectSchema(schema, object.properties?.[String(field.path[0])])

      expect(nested, `${String(field.path[0])} is an object in the schema`).toBeDefined()

      if (nested) expectCovers(schema, nested, field.fields, new Set())
    }
  }
}

describe.each([...NODE_TYPES])("%s editor", (type: NodeTypeName) => {
  const definition = NODE_EDITORS[type]
  const schema = defined(catalog.schemas[type], `catalog schema ${type}`)
  const sample = samples[type]

  it("covers every field of the node type schema (no raw JSON)", () => {
    expectCovers(schema, schema, definition.fields, COMMON)
  })

  it("reads its spec slice from a stored node unchanged, unknown keys included", () => {
    const config: JsonObject = { ...configOf(sample.node), x_unknown: { kept: [1, "two"] } }

    expect(throughCanvas(sample.nodeId, type, config)).toEqual(config)

    for (const field of definition.fields) {
      const same = setAt({ root: config, path: field.path, value: getAt(config, field.path) })

      if (getAt(config, field.path) !== undefined) expect(same).toEqual(config)
    }
  })

  it("writes each field to exactly its path and keeps every other key", () => {
    const config: JsonObject = { ...configOf(sample.node), x_unknown: { kept: true } }

    for (const field of definition.fields) {
      const value = sampleValue(field, getAt(config, field.path))
      const edited = throughCanvas(
        sample.nodeId,
        type,
        setAt({ root: config, path: field.path, value }),
      )

      expect(getAt(edited, field.path), `${type}.${String(field.path[0])}`).toEqual(value)

      for (const key of Object.keys(config)) {
        if (key !== field.path[0])
          expect(edited[key], `${type}: ${key} untouched`).toEqual(config[key])
      }
    }
  })
})

describe("type-specific behaviour", () => {
  it("CHOOSE switches between data options and fixed choices, unsetting the other mode", () => {
    const data = configOf(
      objectAt(objectAt(graphFixture("find_account").spec.nodes, "nodes").choose_account, "node"),
    )
    const fixed = setChooseMode(
      { ...data, options: "ctx.list", option_id: "item.id", option_label: "x" },
      true,
    )

    expect(fixed.choices).toEqual([])
    expect([fixed.options, fixed.option_id, fixed.option_label]).toEqual([null, null, null])
    const back = setChooseMode({ ...fixed, choices: ["A"] }, false)

    expect(back.choices).toBeNull()
  })

  it("CHOOSE lookup mode survives a save, and typing the answers again undoes it", async () => {
    const { typesAnswers } = await import("@/pages/draft/model/editors/answers/choose-mode")
    const plan = forms.CHOOSE ?? []
    const saved = (config: JsonObject) =>
      nodeConfigOf(nodePropertiesOf({ id: "ask", config, plan }), plan).config
    const typed: JsonObject = {
      type: "CHOOSE",
      prompt: "p",
      choices: ["A", "B"],
      choice_labels: "l",
    }
    const scope: ScopeEntry[] = [
      { path: "ctx.account_id", type: "string", origin: "context", label: "Account ID" },
      {
        path: "ctx.accounts",
        type: "list[gpucloud.Account]",
        origin: "context",
        label: "Accounts",
      },
      { path: "ctx.accounts.id", type: "list[string]", origin: "context" },
      { path: "ctx.later", type: "list[string]", origin: "context", availability: "never" },
    ]
    const lists = savedLists(scope)

    expect(lists).toEqual([
      { path: "ctx.accounts", name: "Accounts", type: "list[gpucloud.Account]" },
    ])
    expect(savedLists(scope.slice(0, 1))).toEqual([])

    // The bug: an empty `options` is dropped by a save and the node reads as typed answers again.
    expect(typesAnswers(saved({ ...setChooseMode(typed, false), options: "" }))).toBe(true)

    const lookup = saved(startLookupMode({ config: typed, list: defined(lists[0], "first list") }))

    expect(typesAnswers(lookup)).toBe(false)
    expect(lookup.options).toBe("ctx.accounts")

    const back = saved(setChooseMode(lookup, true))

    expect(typesAnswers(back)).toBe(true)
    expect(back.choices).toEqual([])
  })

  it("CHOOSE offers the list items' fields by name and defaults to the id-like one", () => {
    const list = { path: "ctx.accounts", name: "Accounts", type: "list[gpucloud.Account]" }
    const catalogTypes = [
      {
        name: "gpucloud.Account",
        fields: [{ name: "nickname", title: "Nickname" }, { name: "account_id" }],
      },
    ]
    const fields = itemFields({ list, spec: {}, catalogTypes })

    expect(fields).toEqual([
      { name: "nickname", label: "Nickname" },
      { name: "account_id", label: "Account ID" },
    ])
    expect(idLike(fields)?.name).toBe("account_id")
    expect(pickList({ config: { type: "CHOOSE" }, list, fields })).toMatchObject({
      options: "ctx.accounts",
      option_id: "item.account_id",
    })
    // No id-like field, or an unknown item shape: unset, never a guessed expression.
    expect(
      pickList({ config: {}, list, fields: [{ name: "nickname", label: "Nickname" }] }).option_id,
    ).toBeNull()
    expect(itemFields({ list, spec: {}, catalogTypes: [] })).toBeNull()
    expect(itemFields({ list: { ...list, type: "list" }, spec: {}, catalogTypes })).toBeNull()
    const local = { ...list, type: "list[local.Row]" }

    expect(
      itemFields({
        list: local,
        spec: { types: { Row: { fields: { id: { type: "string" } } } } },
        catalogTypes: [],
      }),
    ).toEqual([{ name: "id", label: "ID" }])
  })

  it("CHOOSE and WAIT_EVENT add edge labels from their config", () => {
    expect(
      NODE_EDITORS.CHOOSE.edgeLabels?.({ extra_options: [{ id: "none", label: "x" }] }),
    ).toEqual(["option.none"])
    expect(NODE_EDITORS.WAIT_EVENT.edgeLabels?.({ hints: ["a_hint"] })).toEqual(["hint.a_hint"])
    expect(NODE_EDITORS.WAIT_EVENT.requiredCommon).toEqual(["timeout"])
  })

  it("BRANCH edits its switch and edges in one routing editor", () => {
    expect(NODE_EDITORS.BRANCH.routing).toBeDefined()
    expect(NODE_TYPES.filter((t) => NODE_EDITORS[t].routing)).toEqual(["BRANCH"])
  })
})
