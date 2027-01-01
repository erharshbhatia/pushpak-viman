/** Scenario editing helpers, check report reading, finding the check of a revision. */
import { describe, expect, it } from "vitest"
import { parse, stringify } from "yaml"

import {
  entryKind,
  ENTRY_KINDS,
  move,
  newEntry,
  newScenario,
  scenarioIndexOf,
  advanceText,
  isGenerated,
} from "@/entities/scenario/model/scenario"
import { FINDING_HEADINGS } from "@/features/check-run/model/plain-report"
import { isCurrent, isTerminal, latestCheckId, readReport } from "@/features/check-run/model/report"
import { put } from "@/pages/draft/model/tests/forms"
import { scenarioFixtures } from "@/pages/draft/model/tests/world"
import type { GraphEvent } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import type { JsonObject, JsonValue } from "@/shared/lib/json"

import { checkRun } from "./support/dto-factories"
import { objectAt, objectsAt } from "./support/json"

describe("scenario model", () => {
  it("round-trips generated metadata and patched fixtures through edits and tests.yaml", () => {
    const scenario: JsonObject = {
      id: "G1",
      title: "Restarts",
      script: [{ user: "Restart my instance" }],
      fixture: { base: "two_instances", patch: { gpus: 50 } },
      generated: { path_id: "p1", criterion: "EDGES" },
    }
    const edited = put({ object: scenario, key: "title", value: "Restarts both instances" })
    const saved = objectsAt(objectAt(parse(stringify({ scenarios: [edited] }))).scenarios)

    expect(saved[0]).toEqual({ ...scenario, title: "Restarts both instances" })
    const stored = { ...scenario, fixture: { ref: "generated-1" } }

    expect(objectsAt(objectAt(parse(stringify({ scenarios: [stored] }))).scenarios)[0]).toEqual(
      stored,
    )
    expect(isGenerated(defined(saved[0], "first saved scenario"))).toBe(true)
    expect(scenarioFixtures({ fixtures: ["standard"] }, scenario)).toEqual([
      "standard",
      "two_instances",
    ])
    expect(scenarioFixtures({ fixtures: ["two_instances"] }, scenario)).toEqual(["two_instances"])
    expect(scenarioFixtures({ fixtures: [] }, { fixture: "standard" })).toEqual(["standard"])
    expect(scenarioFixtures({ fixtures: [] }, {})).toEqual([])
    const invalid: JsonValue[] = [
      {},
      { generated: {} },
      { generated: { path_id: "", criterion: "EDGES" } },
      { generated: { path_id: "p1", criterion: "OTHER" } },
    ]

    for (const value of invalid) expect(isGenerated(value)).toBe(false)
  })
  it("knows each script entry kind and rejects ambiguous entries", () => {
    expect(entryKind({ user: "hi" })).toBe("user")
    expect(entryKind({ advance: "16m" })).toBe("advance")
    expect(entryKind({ user: "hi", expect: {} })).toBeNull()
    expect(entryKind({ bogus: 1 })).toBeNull()
    expect(entryKind("text")).toBeNull()

    for (const kind of ENTRY_KINDS) expect(entryKind(newEntry(kind))).toBe(kind)
  })

  it("creates scenarios with fresh ids made from the name", () => {
    expect(newScenario({ existing: [{ id: "S1" }] }).id).toBe("new_test")
    expect(newScenario({ existing: [{ id: "new_test" }, { id: "new_test_2" }] }).id).toBe(
      "new_test_3",
    )
  })

  it("maps a diagnostic path to its scenario", () => {
    expect(scenarioIndexOf("scenarios[1].script[0]")).toBe(1)
    expect(scenarioIndexOf("scenarios[12].title")).toBe(12)
    expect(scenarioIndexOf("scenarios")).toBeNull()
  })

  it("moves entries and reads advance durations", () => {
    expect(move({ items: ["a", "b", "c"], index: 2, delta: 1 })).toEqual(["a", "b", "c"])
    expect(move({ items: ["a", "b", "c"], index: 1, delta: -1 })).toEqual(["b", "a", "c"])
    expect(advanceText({ advance: 90 })).toBe("90s")
    expect(advanceText({ advance: "2m" })).toBe("2m")
  })
})

describe("check report", () => {
  it("groups every finding kind in plain words and retains focus and test references", () => {
    const findings = Object.keys(FINDING_HEADINGS)
      .toReversed()
      .map((kind) => ({
        kind,
        node: "identify/ask",
        path_id: "p1",
        message: "The wait did not finish.",
      }))
    const report = defined(
      readReport({
        findings,
        coverage: { total_edges: 18, covered_edges: 14 },
        scenarios: [
          { edges_taken: ["a->b:yes"], transcript: [{ kind: "visits", edges: ["a->b:yes"] }] },
        ],
      }),
      "report",
    )

    expect(report.findings?.map((g) => g.kind)).toEqual(Object.keys(FINDING_HEADINGS))
    expect(report.findings).toHaveLength(8)

    for (const group of defined(report.findings, "report findings")) {
      expect(group.heading).not.toBe(group.kind)
      expect(group.items[0]).toMatchObject({
        node: "identify/ask",
        path_id: "p1",
        message: "The wait did not finish.",
      })
    }

    expect(report.coverage).toEqual({ total_edges: 18, covered_edges: 14, diagnosis: null })
    expect(report.scenarios[0]?.edgesTaken).toEqual(["a->b:yes"])
    expect(report.scenarios[0]?.transcript?.[0]?.edges).toEqual(["a->b:yes"])
  })

  it("keeps gate reports unchanged and tolerates empty or malformed explore fields", () => {
    expect(readReport({ status: "PASSED" })).not.toHaveProperty("findings")
    expect(readReport({ status: "PASSED" })).not.toHaveProperty("coverage")
    expect(readReport({ findings: [] })?.findings).toEqual([])
    expect(
      readReport({
        findings: [null, { kind: "OTHER", message: "x" }, { kind: "NO_OUTCOME" }],
        coverage: { total_edges: "18" },
      })?.findings,
    ).toEqual([])
    expect(readReport({ coverage: null })).not.toHaveProperty("coverage")
    expect(
      readReport({
        scenarios: [
          null,
          { edges_taken: [1, "a->b"], transcript: [{ kind: "visits", edges: [false, "a->b"] }] },
        ],
      })?.scenarios[1],
    ).toMatchObject({ edgesTaken: ["a->b"], transcript: [{ edges: ["a->b"] }] })
    const report = readReport({
      findings: [
        { kind: "NO_OUTCOME", message: "No ending." },
        { kind: "NO_OUTCOME", message: "Another test." },
      ],
    })

    expect(
      report?.findings?.[0]?.items.map(({ diagnosis, ...finding }) =>
        Object.assign(finding, { category: diagnosis?.category }),
      ),
    ).toEqual([
      {
        kind: "NO_OUTCOME",
        message: "No ending.",
        node: null,
        path_id: null,
        category: "NO_OUTCOME",
      },
      {
        kind: "NO_OUTCOME",
        message: "Another test.",
        node: null,
        path_id: null,
        category: "NO_OUTCOME",
      },
    ])
  })
  // As the engine stores it (CheckReport.to_json, application/builder/ports.py).
  const stored = {
    status: "ERROR",
    error: "a scenario could not run to a verdict (see its failures)",
    installed_as: "g@2",
    duration_s: 0.253,
    counts: { PASSED: 1, ERROR: 1, FAILED: 0, DEFERRED: 0 },
    scenarios: [
      {
        id: "E1",
        title: "one",
        status: "ERROR",
        failures: ["script[2]: no key"],
        model_calls: 0,
        model_blocked: true,
        duration_s: 0.1,
      },
      {
        id: "E2",
        title: "two",
        status: "PASSED",
        failures: [],
        model_calls: 0,
        model_blocked: false,
        duration_s: 0.03,
      },
    ],
    notes: ["GOOGLE_API_KEY is not set"],
  }

  it("reads the stored report", () => {
    const report = defined(readReport(stored), "report")

    expect(report.status).toBe("ERROR")
    expect(report.installedAs).toBe("g@2")
    expect(report.counts.PASSED).toBe(1)
    expect(report.scenarios[0]).toMatchObject({
      id: "E1",
      status: "ERROR",
      modelBlocked: true,
      failures: ["script[2]: no key"],
    })
    expect(report.notes).toEqual(["GOOGLE_API_KEY is not set"])
  })

  it("reads the check's transcript and first failure (entry, node path, node id)", () => {
    const report = defined(
      readReport({
        status: "FAILED",
        scenarios: [
          {
            id: "s1",
            title: "Raise",
            status: "FAILED",
            failures: ["script[1]: cursor: expected a, got b"],
            transcript: [
              { kind: "user", text: "Customer says “hi”", entry: 0, nodes: [] },
              {
                kind: "visits",
                text: "Went through 2 steps",
                entry: 0,
                nodes: ["ask", "find_account/confirm_account"],
              },
              { kind: "expect", text: "check", entry: 1, nodes: [] },
            ],
            failure: "Entry 2 (a check): the conversation should be at “a”, but it was at “b”.",
            failure_entry: 1,
            failure_node: "find_account/confirm_account",
            failure_node_id: "confirm_one",
          },
        ],
      }),
      "report",
    )
    const s = defined(report.scenarios[0], "first report scenario")

    expect(s.transcript?.map((l) => [l.kind, l.entryIndex])).toEqual([
      ["user", 0],
      ["visits", 0],
      ["expect", 1],
    ])
    expect(s.transcript?.[1]?.nodes).toEqual(["ask", "find_account/confirm_account"])
    expect(s).toMatchObject({
      failureEntry: 1,
      failureNode: "find_account/confirm_account",
      failureNodeId: "confirm_one",
    })
    expect(s.failure).toContain("Entry 2")
  })

  it("tolerates a missing report and missing keys", () => {
    expect(readReport(null)).toBeNull()
    expect(readReport({ status: "PASSED" })).toMatchObject({
      status: "PASSED",
      scenarios: [],
      error: null,
    })
  })

  it("treats PASSED, FAILED and ERROR as terminal", () => {
    expect(["PASSED", "FAILED", "ERROR"].every(isTerminal)).toBe(true)
    expect(isTerminal("PENDING")).toBe(false)
    expect(isTerminal("RUNNING")).toBe(false)
  })
})

const event = (at: string, details: Record<string, unknown>): GraphEvent => ({
  event_id: at,
  graph_id: "g",
  version: null,
  kind: "CHECK_REQUESTED",
  actor: "local",
  at,
  details,
})

describe("latest check of a revision", () => {
  const events = [
    event("2026-10-02T10:05:00Z", { check_id: "c3", draft_revision: 2 }),
    event("2026-10-02T10:03:00Z", { check_id: "c2", draft_revision: 2 }),
    event("2026-10-02T10:01:00Z", { check_id: "c1", draft_revision: 1 }),
    event("2026-10-01T10:00:00Z", { check_id: "old", draft_revision: 3 }),
  ]

  it("picks the newest request for the revision", () => {
    expect(latestCheckId({ events, revision: 2, draftCreatedAt: "2026-10-02T09:00:00Z" })).toBe(
      "c3",
    )
    expect(latestCheckId({ events, revision: 1, draftCreatedAt: "2026-10-02T09:00:00Z" })).toBe(
      "c1",
    )
  })

  it("ignores requests from an earlier draft generation", () => {
    expect(
      latestCheckId({ events, revision: 3, draftCreatedAt: "2026-10-02T09:00:00Z" }),
    ).toBeNull()
  })

  it("knows whether a run judged the current revision", () => {
    expect(isCurrent(undefined, 1)).toBe(false)
    expect(isCurrent(checkRun({ draft_revision: 2 }), 2)).toBe(true)
  })
})
