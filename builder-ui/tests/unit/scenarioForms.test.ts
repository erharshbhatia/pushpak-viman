/**
 * The scenario editor without JSON.
 * - Every stored scenario (the engine's demo graphs' tests.yaml, from the same graphs the
 *   fixtures were exported from) fits the forms: no scenario, entry or assert falls back to JSON.
 * - The forms read and write the stored values unchanged (created records, event payloads).
 * - Positions: frame paths through pinned subgraphs, cursor lookup, the buttons a node offers;
 *   every stored button tap is offered at its position when the node's buttons are known, and
 *   every stored cursor names a node.
 * - The check-worker hint.
 */
import { readdirSync, readFileSync, existsSync } from "node:fs"

import { describe, expect, it } from "vitest"
import YAML from "yaml"

import {
  ENTRY_KINDS,
  newEntry,
  newScenario,
  scenarioId,
  typedText,
} from "@/entities/scenario/model/scenario"
import {
  formatWait,
  looksUnpicked,
  NO_WORKER_AFTER_S,
  waitedSeconds,
} from "@/features/check-run/model/report"
import {
  assertFits,
  buttonId,
  entryFits,
  eventPayload,
  jsonFallbacks,
  linesToList,
  put,
  listToLines,
  userMode,
  valueFromText,
  withCreated,
  withEventPayload,
  withSaid,
} from "@/pages/draft/model/tests/forms"
import { renameKey } from "@/pages/draft/model/tests/forms"
import {
  buttonsOf,
  contextSlots,
  cursorBefore,
  enumValues,
  frameNodes,
  intentButtons,
  kindOfType,
  menuRequestedBefore,
  missingPins,
  parsePin,
  policyRules,
  resolveCursor,
  scenarioIndexes,
  tapChoices,
  toolOperations,
  type SpecLookup,
} from "@/pages/draft/model/tests/positions"
import { defined } from "@/shared/lib/defined"
import { asObject, canonical, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { engineGraphsDir, graphFixture, graphFixtures } from "./fixtures"
import { listAt, objectAt, objectsAt } from "./support/json"

/** The stored scenarios, per graph id. */
function storedScenarios(): Map<string, JsonObject[]> {
  const out = new Map<string, JsonObject[]>()

  for (const id of readdirSync(engineGraphsDir).toSorted()) {
    const file = `${engineGraphsDir}${id}/tests.yaml`

    if (!existsSync(file)) continue

    const doc = objectAt(YAML.parse(readFileSync(file, "utf8")), file)

    out.set(id, objectsAt(doc.scenarios, `${file} scenarios`))
  }

  return out
}

const stored = storedScenarios()

/** A scenario's script entries (none when it has no script). */
const scriptOf = (s: JsonObject): JsonValue[] =>
  s.script === undefined ? [] : listAt(s.script, "scenario script")
const fixtures = graphFixtures()
const lookup: SpecLookup = (pin) =>
  fixtures.find((g) => g.graph_id === pin.graphId && g.version === pin.version)?.spec
const roots = fixtures.filter((g) => g.kind === "ROOT")

/** As the editor builds it: the draft's tree, the roots that enter it, the other roots. */
function indexesFor(graphId: string) {
  const spec = graphFixture(graphId).spec
  const substitute: SpecLookup = (pin) => (pin.graphId === graphId ? spec : lookup(pin))

  return scenarioIndexes({
    spec,
    roots: roots.filter((r) => r.graph_id !== graphId).map((r) => r.spec),
    lookup: substitute,
  })
}

describe("stored scenarios fit the forms (no JSON)", () => {
  it("finds the stored scenarios", () => {
    expect(stored.size).toBeGreaterThanOrEqual(10)
    expect([...stored.values()].flat().length).toBeGreaterThanOrEqual(30)
  })

  for (const [graphId, scenarios] of stored)
    it(`${graphId}: every scenario, entry and assert is editable without JSON`, () => {
      for (const scenario of scenarios)
        expect(jsonFallbacks(scenario), `${graphId} ${scenarioId(scenario, 0)}`).toEqual([])
    })

  it("covers every entry kind, expect key and assert key the stored scenarios use", () => {
    const all = [...stored.values()].flat()
    const entries = all.flatMap(scriptOf)
    const kinds = new Set(entries.map((e) => Object.keys(asObject(e))[0] ?? ""))

    expect([...kinds].toSorted()).toEqual(["advance", "contact", "event", "expect", "user"])
    expect(entries.every(entryFits)).toBe(true)
    expect(all.every((s) => assertFits(s.assert))).toBe(true)
    const taps = entries.filter((e) => userMode(asObject(e)) === "taps")

    expect(taps.length).toBeGreaterThan(100)
  })

  it("new entries and scenarios fit the forms", () => {
    for (const kind of ENTRY_KINDS) expect(entryFits(newEntry(kind)), kind).toBe(true)

    expect(jsonFallbacks(newScenario({ existing: [] }))).toEqual([])
  })

  it("opens JSON only for what the forms cannot hold", () => {
    expect(entryFits({ expect: { ctx: { operation: { status: "SUCCEEDED" } } } })).toBe(false)
    expect(entryFits({ expect: { cursor: "a", bogus: 1 } })).toBe(false)
    expect(entryFits({ user: { button: "yes", extra: 1 } })).toBe(false)
    expect(assertFits({ visit_count: { a: -1 } })).toBe(false)
    expect(assertFits({ unknown: 1 })).toBe(false)
    expect(entryFits({ fault: { tool: "t", kind: "timeout", times: 0 } })).toBe(false)
    expect(jsonFallbacks({ id: "S", title: "t", fixture: 3, script: [] })).toEqual(["scenario"])
    expect(jsonFallbacks({ id: "S", title: "t", contact: "CLI", script: [] })).toEqual(["scenario"])
    expect(
      jsonFallbacks({ id: "S", title: "t", script: [{ bogus: 1 }], assert: { x: 1 } }),
    ).toEqual(["assert", "script[0]"])
  })
})

describe("forms keep stored values as they are", () => {
  it("reads and writes the records a test expects to be created", () => {
    for (const scenario of [...stored.values()].flat()) {
      const assert = asObject(scenario.assert)

      expect(canonical(withCreated({ assert, created: asObject(assert.created) }))).toBe(
        canonical(assert),
      )
    }

    expect(
      withCreated({ assert: { created: { tickets: 1 } }, created: { tickets: 2, operations: 1 } }),
    ).toEqual({ created: { tickets: 2, operations: 1 } })
    expect(withCreated({ assert: {}, created: { tickets: 1 } })).toEqual({
      created: { tickets: 1 },
    })
    expect(withCreated({ assert: { created: { tickets: 1 }, outcome: "X" }, created: {} })).toEqual(
      { outcome: "X" },
    )
  })

  it("reads and writes event payloads inline or under payload", () => {
    const inline = { source: "instance_operation", key: "$k", status: "SUCCEEDED", amount: 10 }

    expect(eventPayload(inline)).toEqual({ amount: 10 })
    expect(withEventPayload({ event: inline, payload: { amount: 12 } })).toEqual({
      ...inline,
      amount: 12,
    })
    const nested = { source: "s", key: "k", payload: { a: "x" } }

    expect(withEventPayload({ event: nested, payload: { a: "y" } })).toEqual({
      source: "s",
      key: "k",
      payload: { a: "y" },
    })
    expect(withEventPayload({ event: nested, payload: {} })).toEqual({ source: "s", key: "k" })

    for (const entry of [...stored.values()].flat().flatMap(scriptOf)) {
      const event = asObject(asObject(entry).event)

      if (Object.keys(event).length)
        expect(withEventPayload({ event, payload: eventPayload(event) })).toEqual(event)
    }
  })

  it("renames map keys in place and refuses a name that is taken", () => {
    expect(
      Object.keys(
        defined(
          renameKey({ object: { a: 1, b: 2, c: 3 }, key: "b", next: "x" }),
          "object with b renamed",
        ),
      ),
    ).toEqual(["a", "x", "c"])
    expect(renameKey({ object: { a: 1, b: 2 }, key: "a", next: "b" })).toBeNull()
    expect(renameKey({ object: { a: 1 }, key: "a", next: "constructor" })).toEqual({
      constructor: 1,
    })
    expect(put({ object: { a: 1, b: 2 }, key: "a", value: undefined })).toEqual({ b: 2 })
  })

  it("keeps phrases with commas whole (one per line)", () => {
    expect(linesToList("7,400\n\n Restart finished \n")).toEqual(["7,400", "Restart finished"])
    expect(listToLines(["GPU hours: 7,400.00", "x"])).toBe("GPU hours: 7,400.00\nx")
  })

  it("types saved values", () => {
    expect(valueFromText("3", "number")).toBe(3)
    expect(valueFromText("3a", "number")).toBe("3a")
    expect(valueFromText("true", "bool")).toBe(true)
    expect(valueFromText("H100", "text")).toBe("H100")
    expect(kindOfType("int")).toBe("number")
    expect(kindOfType("decimal")).toBe("number")
    expect(kindOfType("bool")).toBe("bool")
    expect(kindOfType("enum[H100, A100]")).toBe("text")
    expect(enumValues("enum[H100, A100]")).toEqual(["H100", "A100"])
    expect(buttonId({ user: { button: 5 } })).toBe("5")
  })
})

describe("positions in the graph", () => {
  it("lists frame paths through pinned subgraphs", () => {
    const paths = frameNodes({ spec: graphFixture("diagnose_gpu_issue").spec, lookup }).map(
      (n) => n.path,
    )

    expect(paths).toContain("ask_busy")
    expect(paths).toContain("find_account/confirm_account")
    expect(paths).toContain("check_slowdown/ask_job")
    expect(paths).toContain("check_slowdown/resolution_check/ask_solved")
    expect(new Set(paths).size).toBe(paths.length)
    expect(missingPins(graphFixture("diagnose_gpu_issue").spec, lookup)).toEqual([])
    expect(missingPins(graphFixture("restart_instance").spec, () => undefined)).toEqual([
      "collect_feedback@1",
      "find_account@1",
      "open_ticket@1",
    ])
    expect(parsePin("find_account@1")).toEqual({ graphId: "find_account", version: 1 })
    expect(parsePin("find_account")).toBeNull()
  })

  it("offers the buttons of CONFIRM, CHOOSE and the intent menu", () => {
    const restart = graphFixture("restart_instance").spec
    const nodes = asObject(restart.nodes)

    expect(buttonsOf(asObject(nodes.confirm_restart))?.options.map((b) => b.id)).toEqual([
      "yes",
      "no",
    ])
    expect(buttonsOf(asObject(nodes.ask_cause))).toMatchObject({ open: false })
    expect(buttonsOf(asObject(nodes.ask_cause))?.options.map((b) => b.id)).toContain("SLOW")
    expect(buttonsOf(asObject(nodes.choose_instance))?.open).toBe(true) // choices from data
    expect(buttonsOf(asObject(nodes.load_health))).toBeNull()
    const score = asObject(asObject(graphFixture("collect_feedback").spec.nodes).ask_score)

    expect(buttonsOf(score)?.options.map((b) => b.id)).toEqual(["1", "2", "3", "4", "5", "skip"])
    expect(intentButtons(restart).map((b) => b.id)).toEqual(["RESTART_INSTANCE"])
  })

  it("finds the position of a script entry from the last expect", () => {
    const script: JsonValue[] = [
      { user: "hi" },
      { expect: { cursor: "find_account/confirm_account" } },
      { expect: { root: "other", cursor: "elsewhere" } },
      { user: { button: "yes" } },
    ]

    expect(cursorBefore(script, 0)).toBeNull()
    expect(cursorBefore(script, 3)).toBe("find_account/confirm_account")
    const { indexes } = indexesFor("restart_instance")
    const at = tapChoices({ script, index: 3, indexes, menu: [] })

    expect(at.at?.path).toBe("find_account/confirm_account")
    expect(at.buttons.map((b) => b.id)).toEqual(["yes", "no"])
    expect(at.open).toBe(false)
    const start = tapChoices({
      script,
      index: 0,
      indexes,
      menu: intentButtons(graphFixture("restart_instance").spec),
    })

    expect(start.buttons.map((b) => b.id)).toEqual(["RESTART_INSTANCE"])
    expect(resolveCursor("confirm_account", indexes)?.path).toBe("find_account/confirm_account")
    // A second tap after an input: the cursor may have moved, so the list stays open.
    const again = [...script, { user: { button: "yes" } }]

    expect(tapChoices({ script: again, index: 4, indexes, menu: [] }).open).toBe(true)
    // After "menu" the topic menu is on offer, whatever the last cursor was.
    const menu = [...script, { user: " Menu " }, { user: { button: "RESTART_INSTANCE" } }]

    expect(menuRequestedBefore(menu, 5)).toBe(true)
    expect(menuRequestedBefore(menu, 3)).toBe(false)
    expect(
      tapChoices({
        script: menu,
        index: 5,
        indexes,
        menu: intentButtons(graphFixture("restart_instance").spec),
      }),
    ).toMatchObject({
      menu: true,
      open: true,
      buttons: [{ id: "RESTART_INSTANCE" }],
    })
  })

  it("a subgraph scenario runs through the roots that pin it", () => {
    const { hosts } = indexesFor("collect_feedback")

    expect(hosts.length).toBeGreaterThan(0)
    expect(hosts.flat().map((n) => n.path)).toContain("collect_feedback/ask_score")
  })

  for (const [graphId, scenarios] of stored)
    it(`${graphId}: every stored cursor names a node and every tap is offered there`, () => {
      const { indexes } = indexesFor(graphId)
      const menu = intentButtons(graphFixture(graphId).spec)

      for (const scenario of scenarios) {
        const script = scriptOf(scenario)

        script.forEach((entry, i) => {
          const where = `${graphId} ${scenarioId(scenario, 0)} script[${i}]`
          const cursor = asObject(asObject(entry).expect).cursor

          if (typeof cursor === "string")
            expect(resolveCursor(cursor, indexes), where).not.toBeNull()

          if (userMode(asObject(entry)) !== "taps") return

          const choices = tapChoices({ script, index: i, indexes, menu })

          if (!choices.open)
            expect(
              choices.buttons.map((b) => b.id),
              where,
            ).toContain(buttonId(asObject(entry)))
        })
      }
    })

  it("collects slots, tools and policies for the pickers", () => {
    const { indexes } = indexesFor("restart_instance")
    const tools = toolOperations(defined(indexes[0], "first index"))

    expect(tools).toContain("instances.restart")
    expect(tools).toContain("engine.counter.get")
    expect(tools).toContain("feedback.submit")
    expect(contextSlots([graphFixture("restart_instance").spec]).get("cause")).toMatch(/^enum\[/)
    expect(policyRules([graphFixture("restart_instance").spec]).get("cooldown")).toContain(
      "C1_RESTING",
    )
  })
})

describe("check worker hint", () => {
  const requested = "2026-10-03T10:00:00Z"
  const at = (s: number) => Date.parse(requested) + s * 1000

  it("says no checker is picking it up after 20 s PENDING", () => {
    expect(NO_WORKER_AFTER_S).toBe(20)
    expect(looksUnpicked({ status: "PENDING", requested_at: requested }, at(19))).toBe(false)
    expect(looksUnpicked({ status: "PENDING", requested_at: requested }, at(20))).toBe(true)
    expect(looksUnpicked({ status: "RUNNING", requested_at: requested }, at(600))).toBe(false)
    expect(waitedSeconds({ requested_at: "nonsense" }, at(5))).toBe(0)
  })

  it("formats the wait", () => {
    expect(formatWait(7)).toBe("7 s")
    expect(formatWait(75)).toBe("1 min 15 s")
    expect(formatWait(3725)).toBe("1 h 2 min")
  })
})

describe("typed words whose reading the test gives", () => {
  const model = { act: "NEW_INTENT", intent: "RESTART_INSTANCE" }
  const entry = { user: { text: "restart it", model } }

  it("edits the words and keeps the reading", () => {
    expect(userMode(entry)).toBe("says")
    expect(typedText(entry.user)).toBe("restart it")
    expect(withSaid(entry, "restart it now")).toEqual({ user: { text: "restart it now", model } })
    expect(withSaid({ user: "a" }, "b")).toEqual({ user: "b" })
  })

  it("leaves a shape it does not know to JSON", () => {
    expect(userMode({ user: { text: "restart it", model, extra: 1 } })).toBeNull()
  })
})
