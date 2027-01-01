/**
 * The account's id in one pick, and the teams list. Pure parts:
 *
 * - `pages/draft/model/values/first-item.ts`: a saved list of records offers its first record's
 *   plain fields;
 * - `entities/flow/model/cel-literal.ts FIELD_PATH`: `ctx.accounts[0].account_id` reads as a saved field,
 *   a bare `ctx.accounts[0]` stays the "first item" helper;
 * - the teams list is part of the editor catalog fixture the API serves.
 */
import { describe, expect, it } from "vitest"

import { FIELD_PATH } from "@/entities/flow/model/cel-literal"
import type { ScopeEntry } from "@/entities/flow/model/data-scope"
import type { WordedField } from "@/entities/flow/model/scope-words"
import { withFirstItemFields } from "@/pages/draft/model/values/first-item"
import { detectValue } from "@/pages/draft/model/values/value-mode"

import { editorCatalogFixture } from "./editorFixtures"

const types = new Map<string, readonly WordedField[]>([
  [
    "acme.Account",
    [
      { name: "account_id", type: "string", title: "Account ID" },
      { name: "holder_name", type: "string" },
      { name: "racks", type: "list<acme.Rack>" },
    ],
  ],
])

const accounts: ScopeEntry = {
  path: "ctx.accounts",
  type: "list<acme.Account>",
  origin: "context",
  label: "Accounts",
  group: "Accounts",
  availability: "always",
}

describe("withFirstItemFields", () => {
  it("offers the first record’s plain fields, named in words, and not its nested lists", () => {
    const out = withFirstItemFields([accounts], types)

    expect(out.map((e) => [e.path, e.label])).toEqual([
      ["ctx.accounts", "Accounts"],
      ["ctx.accounts[0].account_id", "First account › Account ID"],
      ["ctx.accounts[0].holder_name", "First account › Holder name"],
    ])
    expect(out[1]).toMatchObject({ type: "string", group: "Accounts", availability: "always" })
  })

  it("leaves a single record, an unknown type and other origins alone", () => {
    const scope: ScopeEntry[] = [
      { path: "ctx.account", type: "acme.Account", origin: "context" },
      { path: "ctx.things", type: "list<acme.Nope>", origin: "context" },
      { path: "input.accounts", type: "list<acme.Account>", origin: "input" },
    ]

    expect(withFirstItemFields(scope, types)).toEqual(scope)
  })
})

describe("a first record’s field as a saved field", () => {
  it("is a field path, while the bare first item stays a helper", () => {
    expect(FIELD_PATH.test("ctx.accounts[0].account_id")).toBe(true)
    expect(FIELD_PATH.test("ctx.accounts[1].account_id")).toBe(false)
    expect(FIELD_PATH.test("ctx.accounts[0]")).toBe(false)
    expect(detectValue("ctx.accounts[0].account_id")).toEqual({
      mode: "field",
      text: "ctx.accounts[0].account_id",
    })
    expect(detectValue("ctx.accounts[0]").mode).toBe("helper")
  })
})

describe("the teams the engine lists", () => {
  it("reach the editors with a plain title and reasons", () => {
    const teams = editorCatalogFixture().teams

    expect(teams.map((t) => t.name)).toEqual([
      "site_safety",
      "gpu_support",
      "compute_operations",
      "support_desk",
    ])
    expect(teams.find((t) => t.name === "gpu_support")).toMatchObject({
      title: "GPU support",
    })
  })
})
