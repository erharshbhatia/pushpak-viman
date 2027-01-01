import { describe, expect, it } from "vitest"

import {
  configuredExits,
  exitMeaning,
  exitTitle,
  prefixHelp,
} from "@/entities/flow/model/catalog-exits"
import { FRIENDLY, FRIENDLY_GROUPS, friendlyOf } from "@/entities/flow/model/catalog-friendly"
import { handleCatalog, handlesFor } from "@/entities/flow/model/handles"
import { SECTION_HELP } from "@/entities/flow/model/settings-help"
import { typeGroups } from "@/features/flow-canvas/model/exit-choices"
import { TEMPLATES } from "@/features/start-workflow/config/templates"
import { buildFromTemplate, outcomesOf } from "@/features/start-workflow/model/build-template"
import { plainHelp } from "@/pages/draft/model/catalog/plain"
import { MODE_LABELS, withMode } from "@/pages/draft/model/settings/response-modes"
import { defined } from "@/shared/lib/defined"
/**
 * Friendly names, exit meanings, plain help, palette filtering, configured exits,
 * response modes and graph templates (duplicate: naming.test.ts). Templates are checked here for shape and
 * genericity; the e2e (templates.spec.ts) checks each one with `POST /validate`.
 */
import { lookup } from "@/shared/lib/guards"
import { asObject, type JsonValue } from "@/shared/lib/json"

import { catalogFixture } from "./fixtures"
import { textAt } from "./support/json"

const catalog = catalogFixture()
/** Words of the demo business: the builder itself must stay generic. */
const BUSINESS = /\b(akasha|gpus?|instances?|restarts?|quotas?|data cent(er|re)s?)\b/i
const RETIRED = /\b(packs?|steps?|executions?|transitions?|journeys?|subflows?|interpreters?)\b/i

function strings(value: JsonValue): string[] {
  if (typeof value === "string") return [value]

  if (Array.isArray(value)) return value.flatMap(strings)

  if (value === null || typeof value !== "object") return []

  const out: string[] = []

  for (const [k, v] of Object.entries(value)) out.push(k, ...strings(v))

  return out
}

describe("friendly node names", () => {
  it("every catalog type has a friendly title, purpose and group", () => {
    for (const info of catalog.nodeTypes) {
      const entry = defined(lookup(FRIENDLY, info.type), `friendly name of ${info.type}`)

      expect(entry.title.length).toBeGreaterThan(0)
      expect(entry.purpose.length).toBeGreaterThan(0)
      expect(FRIENDLY_GROUPS).toContain(entry.group)
    }

    expect(Object.keys(FRIENDLY).toSorted()).toEqual(
      catalog.nodeTypes.map((t) => t.type).toSorted(),
    )
  })

  it("uses no business words or retired vocabulary", () => {
    for (const entry of Object.values(FRIENDLY)) {
      for (const text of [entry.title, entry.purpose, entry.group]) {
        expect(BUSINESS.exec(text), text).toBeNull()
        expect(RETIRED.exec(text), text).toBeNull()
      }
    }
  })
})

const titles = (groups: ReturnType<typeof typeGroups>) =>
  groups.flatMap(([, items]) => items.map((i) => i.title))

describe("palette (the flow canvas)", () => {
  it("shows friendly titles in friendly groups, in order, with the type in the tooltip", () => {
    const palette = typeGroups(catalog)
    const groups = palette.map(([g]) => g)

    expect(groups).toEqual(FRIENDLY_GROUPS.filter((g) => groups.includes(g)))
    expect(titles(palette)).toContain("Ask for information")
    const act = palette.flatMap(([, items]) => items).find((i) => i.type === "ACT")

    expect(act?.tip).toContain("ACT")
    expect(act?.title).not.toContain("ACT")
  })

  it("hides preview (non-runnable) types unless asked for", () => {
    // The engine runs every type today, so one is made a preview here.
    expect(catalog.nodeTypes.every((t) => t.runnable)).toBe(true)
    const withPreview = {
      ...catalog,
      nodeTypes: catalog.nodeTypes.map((t) =>
        t.type === "WAIT_TIMER" ? { ...t, runnable: false } : t,
      ),
    }
    const { title } = friendlyOf("WAIT_TIMER")

    expect(titles(typeGroups(withPreview))).not.toContain(title)
    expect(titles(typeGroups(withPreview, true))).toContain(title)
    expect(titles(typeGroups(catalog))).toContain(title)
  })
})

describe("exits", () => {
  it("explains every label a catalog type may take", () => {
    for (const info of catalog.nodeTypes) {
      for (const label of [...info.required_edges, ...info.optional_edges, ...info.common_edges]) {
        expect(exitMeaning({ label, type: info.type }), `${info.type}.${label}`).not.toMatch(
          /^the node ended with/,
        )
      }
    }
  })

  it("explains the plain and dotted labels", () => {
    expect(exitTitle({ label: "unknown" })).toBe("unknown: the data needed to decide was missing")
    expect(exitTitle({ label: "turn" })).toBe("turn: the customer wrote while we were waiting")
    expect(exitMeaning({ label: "hint.rack_monitor" })).toContain("an early, unconfirmed signal")
    expect(exitMeaning({ label: "business_error.NOT_FOUND" })).toContain("NOT_FOUND")
    expect(prefixHelp("business_error.")).toContain("Type the error code")
    expect(prefixHelp("business_error.", ["NOT_FOUND"])).toContain("NOT_FOUND")
  })

  it("a time limit and a run-only-if condition bring their exits onto the card", () => {
    expect(configuredExits({ label: "x", timeout: "5m", guard: "" })).toEqual(["timeout"])
    expect(configuredExits({ label: "x", _extra: { guard: "ctx.a" } })).toEqual(["skip"])
    const handles = handleCatalog(catalog.nodeTypes, catalog.subgraphs)
    const compact = handlesFor({
      catalog: handles,
      type: "SET",
      subgraphRef: undefined,
      usedLabels: [],
      compact: true,
      configured: ["timeout"],
    }).map((h) => h.label)

    expect(compact).toEqual(["next", "timeout"])
    expect(
      handlesFor({
        catalog: handles,
        type: "SET",
        subgraphRef: undefined,
        usedLabels: [],
        compact: true,
      }).map((h) => h.label),
    ).toEqual(["next"])
  })
})

describe("help text without engine references", () => {
  it("drops section numbers and codes", () => {
    expect(plainHelp("Where a value comes from (graph-format §4).")).toBe(
      "Where a value comes from.",
    )
    expect(plainHelp("Required (V009). The same key")).toBe("Required. The same key")
  })

  it("section help has no § or codes", () => {
    for (const text of Object.values(SECTION_HELP)) {
      expect(text).not.toMatch(/§|\b[VB]\d{3}\b/)
    }
  })
})

describe("response modes", () => {
  it("has plain names", () => {
    expect(MODE_LABELS.TEMPLATE).toBe("Fixed wording")
    expect(MODE_LABELS.LLM_PHRASED).toBe("AI-phrased (with fixed fallback)")
  })

  it("switching to AI-phrased copies the text into an empty fallback, never over one", () => {
    const text = { en: { default: "Hello" } }
    const switched = withMode({ mode: "TEMPLATE", text, fallback: null }, "LLM_PHRASED")

    expect(switched).toMatchObject({ mode: "LLM_PHRASED", fallback: text })
    const kept = withMode(
      { mode: "TEMPLATE", text, fallback: { en: { default: "Hi" } } },
      "LLM_PHRASED",
    )

    expect(kept.fallback).toEqual({ en: { default: "Hi" } })
  })
})

describe("graph templates", () => {
  const builtinTools = new Set([
    "engine.counter.get",
    "engine.counter.increment",
    "engine.counter.reset",
    "engine.contact.link_customer",
  ])

  it("has the six templates, the longest one first", () => {
    expect(TEMPLATES.map((t) => t.title)).toEqual([
      "Report a problem and raise a ticket",
      "Yes/no question → two replies",
      "Ask for information → look up → reply",
      "Look up → decide by rules → act → confirm",
      "Collect feedback (rating 1–5)",
      "Hand to a person",
    ])
  })

  for (const template of TEMPLATES) {
    for (const kind of ["ROOT", "SUBGRAPH"] as const) {
      it(`${template.id} as ${kind}: complete, generic, built-in tools only`, () => {
        const doc = buildFromTemplate({ template, graphId: "new_graph", kind })

        expect(asObject(doc.graph)).toMatchObject({ id: "new_graph", kind, version: 1 })
        const nodes = asObject(doc.nodes)

        expect(Object.keys(nodes)).toContain(textAt(doc.entry, "entry"))
        expect(asObject(nodes.done).type).toBe("COMPLETE")
        const responses = asObject(doc.responses)

        for (const [id, raw] of Object.entries(nodes)) {
          const node = asObject(raw)

          for (const value of Object.values(asObject(node.edges))) {
            const targets = Array.isArray(value) ? value.map((row) => asObject(row).to) : [value]

            for (const target of targets)
              expect(Object.keys(nodes), `${id} → ${JSON.stringify(target)}`).toContain(target)
          }

          for (const key of [
            "prompt",
            "message",
            "summary",
            "customer_message",
            "choice_labels",
          ] as const) {
            if (typeof node[key] === "string")
              expect(responses, `${id}.${key}`).toHaveProperty(node[key])
          }

          if (typeof node.tool === "string") expect(builtinTools).toContain(node.tool)

          for (const call of Object.values(asObject(node.calls)))
            expect(builtinTools).toContain(asObject(call).tool)
        }

        if (kind === "ROOT") expect(doc.intents).toHaveLength(1)
        else expect(asObject(doc.interface).outcomes).toEqual(outcomesOf(doc))

        for (const text of strings(doc)) expect(BUSINESS.exec(text), text).toBeNull()
      })
    }
  }
})
