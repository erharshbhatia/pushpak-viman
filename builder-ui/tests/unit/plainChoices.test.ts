/**
 * A field of a lookup result, how a workflow ends, and a value read before it is saved. Pure parts:
 *
 * - `pages/draft/model/values/item-field-choices.ts`: the fields of a list's items by title, from
 *   the catalog's types;
 * - `editors/plain/endings.ts`: the endings to pick from, and the code made from words;
 * - `entities/flow/model/slot-flow.ts skippedSave` + `entities/flow/model/findings.ts
 *   anchorFindings` + `plainDiagnostic`: the "read before every path has saved it" finding says how
 *   to fix it and opens on the exit to fix.
 */
import { describe, expect, it } from "vitest"

import { anchorFindings } from "@/entities/flow/model/findings"
import { plainDiagnostic } from "@/entities/flow/model/plain-errors"
import type { ScopeVocabulary } from "@/entities/flow/model/scope-words"
import { skippedSave } from "@/entities/flow/model/slot-flow"
import { endingChoices, endingCode } from "@/pages/draft/model/editors/plain/endings"
import { itemFieldChoices } from "@/pages/draft/model/values/item-field-choices"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

import { objectAt } from "./support/json"

const vocabulary: ScopeVocabulary = {
  types: [
    {
      name: "acme.Account",
      fields: [
        { name: "account_id", type: "string", title: "Account ID" },
        { name: "holder_name", type: "string" },
      ],
    },
  ],
  valueLabels: new Map(),
}

describe("itemFieldChoices", () => {
  it("lists the fields of a list item by title, else the name in words", () => {
    expect(itemFieldChoices({ listType: "list<acme.Account>", spec: {}, vocabulary })).toEqual([
      { name: "account_id", title: "Account ID" },
      { name: "holder_name", title: "Holder name" },
    ])
  })
  it("is empty for a type that is not a list or not known", () => {
    expect(itemFieldChoices({ listType: "acme.Account", spec: {}, vocabulary })).toEqual([])
    expect(itemFieldChoices({ listType: "list<acme.Nope>", spec: {}, vocabulary })).toEqual([])
    expect(itemFieldChoices({ listType: null, spec: {}, vocabulary })).toEqual([])
  })
  it("knows the graph’s own record kinds", () => {
    const spec: JsonObject = { types: { Line: { fields: { unit_price: { type: "decimal" } } } } }

    expect(itemFieldChoices({ listType: "list<local.Line>", spec, vocabulary })).toEqual([
      { name: "unit_price", title: "Unit price" },
    ])
  })
})

describe("endings", () => {
  it("makes a code from the words and never types one", () => {
    expect(endingCode(" Sent to field team! ")).toBe("SENT_TO_FIELD_TEAM")
  })
  it("offers the graph’s endings first, in plain words, then the common ones", () => {
    const spec: JsonObject = {
      nodes: { a: { type: "COMPLETE", outcome: "DONE_FAST" }, b: { type: "SET" } },
    }
    const choices = endingChoices({ spec, declared: ["EXPLAINED"], current: "LEGACY_CODE" })

    expect(choices.slice(0, 3).map((c) => c.code)).toEqual([
      "EXPLAINED",
      "DONE_FAST",
      "LEGACY_CODE",
    ])
    expect(defined(choices[0], "first choice").label).toBe("Explained")
    expect(choices.map((c) => c.code)).toContain("HANDLED")
    expect(new Set(choices.map((c) => c.code)).size).toBe(choices.length)
  })
})

const spec: JsonObject = {
  entry: "ask",
  nodes: {
    ask: {
      type: "COLLECT",
      save_as: "ctx.location",
      edges: { next: "use", timeout: "use", exhausted: "use" },
    },
    use: { type: "SET", set: { "ctx.where": "ctx.location" }, edges: { next: "end" } },
    end: { type: "COMPLETE", outcome: "HANDLED" },
  },
}

describe("a value read before every path saved it", () => {
  it("finds the exit that leaves without saving it", () => {
    const gap = skippedSave({ spec, reader: "use", slot: "location" })

    expect(gap?.node).toBe("ask")
    expect(["timeout", "exhausted"]).toContain(gap?.label)
  })
  it("finds nothing when every way in saves it", () => {
    const ok: JsonObject = {
      ...spec,
      nodes: {
        ...objectAt(spec.nodes, "spec.nodes"),
        ask: { type: "COLLECT", save_as: "ctx.location", edges: { next: "use" } },
      },
    }

    expect(skippedSave({ spec: ok, reader: "use", slot: "location" })).toBeNull()
  })
  it("moves the finding to that exit and says how to fix it", () => {
    const finding = {
      code: "V006",
      severity: "error" as const,
      yaml_path: "nodes.use",
      message: "ctx.location is read by node 'use' but is not written on every path",
    }
    const moved = defined(anchorFindings([finding], spec)[0], "finding moved to an exit")

    expect(moved.yaml_path).toMatch(/^nodes\.ask\.edges\.(timeout|exhausted)$/)
    const names = new Map([
      ["ask", "Ask location"],
      ["use", "Use the location"],
    ])
    const plain = plainDiagnostic({ d: moved, source: null, names })

    expect(plain.sentence).toContain("‘Location’ is used by ‘Use the location’")
    expect(plain.sentence).toContain("on ‘Ask location’")
    expect(plain.sentence).toContain("To fix it")
    expect(plain.node).toBe("ask")
  })
})
