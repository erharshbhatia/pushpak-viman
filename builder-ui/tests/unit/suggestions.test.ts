import { describe, expect, it } from "vitest"

import { suggestionPath } from "@/entities/flow/model/suggestion-path"
import {
  DRIVER_WORDS,
  generateRequest,
  groupSuggestions,
  pathStepWords,
  suggestionRow,
} from "@/pages/draft/model/tests/suggestions"
import { editedSuggestion } from "@/pages/draft/model/tests/suggestions"
import type { CoveragePath, EdgeDriver, PathStep, Suggestion } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"

const isEdgeDriver = (key: string): key is EdgeDriver => Object.hasOwn(DRIVER_WORDS, key)
const step = (driver: EdgeDriver): PathStep => ({
  edge: { source: "ask", target: "wait", label: "yes", id: "ask->wait:yes" },
  driver,
  tool: null,
  button: "yes",
  source: null,
  duration: null,
  constraints: [],
})
const suggestion = (patch: Partial<Suggestion> = {}): Suggestion => ({
  id: "s1",
  graph_id: "restart_instance",
  draft_revision: 2,
  path_id: "p1",
  criterion: "EDGES",
  scenario: { id: "G1", script: [] },
  fixture_ref: null,
  status: "NEW",
  reason: null,
  needs_model: false,
  ...patch,
})
const path: CoveragePath = {
  id: "p1",
  steps: [step("BUTTON"), step("BUTTON")],
  outcome: "RESTARTED",
  nodes: ["ask", "wait"],
  criterion: "EDGES",
  intent: null,
}

describe("suggested test rows", () => {
  it("adds edited suggestions with unique ids and generated metadata without changing other fields", () => {
    const s = suggestion({
      criterion: "SIMPLE_PATHS",
      scenario: { generated: { path_id: "p1", criterion: "SIMPLE_PATHS" } },
    })
    const edited = {
      id: "G1",
      title: "Changed",
      fixture: { base: "standard", patch: { balance: 1 } },
    }
    const result = editedSuggestion({
      suggestion: s,
      scenario: edited,
      existing: [{ id: "G1" }, { id: "G2" }],
    })

    expect(result).toEqual({
      ...edited,
      id: "G3",
      generated: { path_id: "p1", criterion: "SIMPLE_PATHS" },
    })
    expect(editedSuggestion({ suggestion: suggestion(), scenario: {}, existing: [] }).id).toBe("G1")
    expect(
      editedSuggestion({ suggestion: suggestion(), scenario: { id: 2 }, existing: [] }).id,
    ).toBe("G1")
    expect(
      editedSuggestion({ suggestion: suggestion(), scenario: { id: "custom" }, existing: [] }).id,
    ).toBe("custom")
    expect(edited.id).toBe("G1")
  })
  it("uses a supplied title and deduplicates plain driver chips", () => {
    expect(
      suggestionRow({
        suggestion: suggestion({ scenario: { title: "  Restarts the node  " } }),
        paths: [path],
      }),
    ).toMatchObject({
      title: "Restarts the node",
      drivers: ["Button press"],
      badge: null,
      reason: null,
    })
    expect(suggestionRow({ suggestion: suggestion(), paths: [path] }).title).toBe(
      "presses Yes, then presses Yes",
    )
  })

  it("describes each driver without exposing its enum", () => {
    for (const driver of Object.keys(DRIVER_WORDS).filter(isEdgeDriver)) {
      expect(pathStepWords(step(driver))).not.toBe("")
      expect(DRIVER_WORDS[driver]).not.toBe(driver)
    }

    expect(pathStepWords({ ...step("EVENT"), source: "maintenance" })).toBe("Maintenance update")
    expect(
      pathStepWords({
        ...step("TOOL_ERROR"),
        edge: { ...step("TOOL_ERROR").edge, label: "error:DECLINED" },
      }),
    ).toBe("a system fails with DECLINED")
    expect(pathStepWords(step("TIMER"))).toBe("timer runs out")
    expect(pathStepWords(step("PROMPT_EXPIRY"))).toBe("does not reply in time")
  })

  it("prioritizes unreachable, data and model badges and keeps the reason", () => {
    const s = suggestion()

    s.fixture_ref = "generated-1"
    s.needs_model = true
    expect(suggestionRow({ suggestion: s }).badge).toBe("needs data")
    expect(
      suggestionRow({
        suggestion: { ...s, status: "UNDRIVABLE", reason: "No event can reach this wait." },
      }),
    ).toMatchObject({
      badge: "can't be reached",
      reason: "No event can reach this wait.",
    })
    s.fixture_ref = null
    expect(suggestionRow({ suggestion: s }).badge).toBe("needs model")
    s.needs_model = false
    expect(suggestionRow({ suggestion: s }).badge).toBeNull()
    expect(
      suggestionRow({
        suggestion: s,
        paths: [
          {
            ...path,
            steps: [
              {
                ...step("GUARD"),
                constraints: [
                  {
                    path: "ctx.x",
                    operator: "eq",
                    value: 1,
                    writer_node: null,
                    tool: null,
                    field: null,
                  },
                ],
              },
            ],
          },
        ],
      }).badge,
    ).toBe("needs data")
  })

  it("groups in status order and sorts titles without changing input", () => {
    const items = [
      suggestion({ id: "b", scenario: { title: "Zulu" } }),
      suggestion({ status: "DISMISSED" }),
      suggestion({ id: "a", scenario: { title: "Alpha" } }),
    ]

    expect(
      groupSuggestions({ suggestions: items }).map((g) => [g.status, g.rows.map((row) => row.id)]),
    ).toEqual([
      ["NEW", ["a", "b"]],
      ["DISMISSED", ["s1"]],
    ])
    expect(items[0]?.scenario.title).toBe("Zulu")
    expect(groupSuggestions({ suggestions: items })[0]?.heading).toBe("Not added yet")
    expect(groupSuggestions({ suggestions: [] })).toEqual([])
  })

  it("handles an empty path and applies form defaults without losing false values", () => {
    const s = suggestion()

    expect(suggestionRow({ suggestion: s, paths: [{ ...path, steps: [] }] }).title).toBe(
      "Restarted",
    )
    expect(suggestionRow({ suggestion: s }).title).toBe("p1")
    expect(suggestionPath(s).steps).toEqual([])
    expect(suggestionPath(s, [path])).toBe(path)
    s.scenario.generated = { edges: ["ask->wait:yes", 1, "bad"] }
    expect(suggestionPath(s).steps.map((taken) => taken.edge.id)).toEqual(["ask->wait:yes"])
    expect(generateRequest()).toEqual({
      criterion: "EDGES",
      k: 1,
      max_paths: 50,
      use_model: false,
    })
    expect(
      generateRequest({ criterion: "SIMPLE_PATHS", k: 0, max_paths: 1000, use_model: true }),
    ).toEqual({
      criterion: "SIMPLE_PATHS",
      k: 0,
      max_paths: 1000,
      use_model: true,
    })
  })

  it("distinguishes repeated engine titles at the first differing path action", () => {
    const routes: CoveragePath[] = ["yes", "no"].map((button, index) =>
      Object.assign({}, path, {
        id: `p${index + 1}`,
        intent: "RESTART_INSTANCE",
        outcome: "EXPIRED",
        nodes: ["lookup", "confirm_pay", "wait", "done_expired"],
        steps: [
          {
            ...step("TOOL_RESULT"),
            tool: "crm.find_accounts",
            edge: {
              id: "lookup->confirm_pay:next",
              source: "lookup",
              target: "confirm_pay",
              label: "next",
            },
          },
          {
            ...step("BUTTON"),
            button,
            edge: {
              id: `confirm_pay->wait:${button}`,
              source: "confirm_pay",
              target: "wait",
              label: button,
            },
          },
          {
            ...step("TIMER"),
            edge: {
              id: "wait->done_expired:timeout",
              source: "wait",
              target: "done_expired",
              label: "timeout",
            },
          },
        ],
      }),
    )
    const items = routes.map((p) =>
      suggestion({ id: p.id, path_id: p.id, scenario: { title: "Reach done expired" } }),
    )
    const rows = groupSuggestions({ suggestions: items, paths: routes }).flatMap((g) => g.rows)

    expect(rows.map((row) => row.title).toSorted()).toEqual([
      "Reach done expired — presses No at Confirm pay",
      "Reach done expired — presses Yes at Confirm pay",
    ])
    expect(items.map((item) => item.scenario.title)).toEqual([
      "Reach done expired",
      "Reach done expired",
    ])
  })

  it("uses stable route numbers when paths are missing or have indistinguishable details", () => {
    const items = ["s3", "s1", "s2"].map((id) =>
      suggestion({ id, scenario: { title: "Reach done expired" } }),
    )
    const titles = (paths: CoveragePath[]) =>
      groupSuggestions({ suggestions: items, paths }).flatMap((g) => g.rows.map((row) => row.title))
    const expected = [1, 2, 3].map((index) => `Reach done expired — route ${index}/3`)

    expect(titles([])).toEqual(expected)
    expect(titles([path])).toEqual(expected)
    expect(
      groupSuggestions({ suggestions: [defined(items[0], "first item")], paths: [path] })[0]
        ?.rows[0]?.title,
    ).toBe("Reach done expired")
  })
})
