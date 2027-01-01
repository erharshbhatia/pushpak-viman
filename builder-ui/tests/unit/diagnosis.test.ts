import { describe, expect, it } from "vitest"

import {
  BLAME_LABELS,
  CATEGORY_LABELS,
  FIX_LABELS,
  ENTRY_LABELS,
  blameLabel,
  categoryLabel,
  fixLabel,
  entryLabel,
  readDiagnosis,
  readDiagnosisSummary,
  deriveDiagnosis,
  routeTimeline,
  summarizeDiagnoses,
  summarizeReport,
  filterDiagnoses,
  copyDiagnosisDetails,
  applyExpectation,
} from "@/features/check-run/model/diagnosis/diagnosis"
import { readReport } from "@/features/check-run/model/report"
import { suggestionRow } from "@/pages/draft/model/tests/suggestions"
import type { Diagnosis } from "@/shared/api/builder/diagnosis"
import type { Suggestion } from "@/shared/api/builder/dto"
import type { components } from "@/shared/api/builder/schema"
import { isBuilderSchema } from "@/shared/api/builder/schema-wire"
import { defined } from "@/shared/lib/defined"

type BuilderSchemas = components["schemas"]

const isWireDiagnosis = isBuilderSchema("Diagnosis")

/** `d` as the engine sends it; fails the test if the mock is not a valid API answer. */
function wireDiagnosis(d: Diagnosis): BuilderSchemas["Diagnosis"] {
  const problems: string[] = []

  if (!isWireDiagnosis(d, problems)) throw new Error(`not a wire diagnosis: ${problems.join("; ")}`)

  return d
}

const diagnosis = (patch: Partial<Diagnosis> = {}): Diagnosis => ({
  outcome: "FAILED",
  category: "EXPECTATION_MISMATCH",
  blame: "TEST",
  headline: "The ending did not match",
  why: "The test expected a restart, but the customer cancelled.",
  step: null,
  route: null,
  evidence: { checks: [], transcript_tail: [], tool: null, tool_error: null, detail: null },
  fixes: [
    {
      action: "EDIT_TEST",
      title: "Edit test",
      detail: "Check the ending.",
      target: {},
    },
  ],
  ...patch,
})

describe("diagnosis contract and plain words", () => {
  it("labels every contract category, blame, fix action and script kind without leaking codes", () => {
    expect(Object.keys(CATEGORY_LABELS)).toHaveLength(18)
    expect(Object.values(BLAME_LABELS)).toEqual([
      "Workflow needs a change",
      "Test needs a change",
      "Test data",
      "Setup",
      "Engine bug",
    ])
    expect(Object.keys(FIX_LABELS)).toHaveLength(8)

    for (const [table, label] of [
      [BLAME_LABELS, blameLabel],
      [CATEGORY_LABELS, categoryLabel],
      [FIX_LABELS, fixLabel],
      [ENTRY_LABELS, entryLabel],
    ] as const) {
      for (const [code, words] of Object.entries(table)) {
        expect(label(code)).toBe(words)
        expect(words).not.toBe(code)
        expect(words).not.toMatch(/\bstep\b/i)
      }

      expect(label("FUTURE_CODE")).not.toContain("FUTURE_CODE")
      expect(label("__proto__")).not.toBeUndefined()
    }

    expect(entryLabel(null)).toBe("Test action")
  })

  it("reads the complete engine contract, preserving ordered fixes and structured evidence", () => {
    const full = diagnosis({
      step: {
        index: 2,
        entry_kind: "expect",
        node: "compute/finish",
        node_label: "Finish restart",
        expected_edge: "yes",
        taken_edge: "no",
        location: { file: "tests.yaml", line: 14 },
      },
      route: { planned: ["ask->restart:yes"], taken: ["ask->end:no"], diverged_at: 0 },
      evidence: {
        checks: [{ check: "outcome", expected: "RESTARTED", actual: "CANCELLED" }],
        transcript_tail: ["Customer presses No"],
        tool: "instances.restart",
        tool_error: "REFUSED",
        detail: "A write was refused.",
      },
      fixes: [
        {
          action: "UPDATE_EXPECTATION",
          title: "Use cancelled",
          detail: "Keep this ending if intended.",
          target: { check: "outcome", suggested_value: "CANCELLED" },
        },
        {
          action: "EDIT_WORKFLOW",
          title: "Edit workflow",
          detail: "Otherwise change the ending.",
          target: { node: "finish", edge: "no", fixture: "customer", setting: "model" },
        },
      ],
    })

    expect(readDiagnosis(full)).toEqual(full)
  })

  it("tolerates missing, malformed and future fields and always supplies a usable fix", () => {
    for (const raw of [null, undefined, 4, false, "", [], {}, { headline: 4 }])
      expect(readDiagnosis(raw)).toBeNull()

    const cyclic: Record<string, unknown> = {}

    cyclic.self = cyclic
    const result = defined(
      readDiagnosis({
        headline: "Look here",
        category: "FUTURE_CATEGORY",
        outcome: {},
        blame: "FUTURE",
        step: { index: -1, node: 2, location: 3 },
        route: { planned: [1, "a->b"], taken: null, diverged_at: "2" },
        evidence: {
          checks: [null, {}, { check: "ctx.x", expected: cyclic, actual: 1 }],
          transcript_tail: [1, "reply"],
        },
        fixes: [null, { action: "FUTURE_ACTION" }],
      }),
      "diagnosis",
    )

    expect(result).toMatchObject({
      outcome: "ERROR",
      category: "FUTURE_CATEGORY",
      blame: "ENGINE",
      step: { index: null, node: null, location: null },
      route: { planned: ["a->b"], taken: [], diverged_at: null },
      evidence: {
        checks: [{ check: "ctx.x", expected: null, actual: 1 }],
        transcript_tail: ["reply"],
      },
    })
    expect(result.fixes[0].action).toBe("REPORT_BUG")
    expect(categoryLabel(result.category)).toBe("Something needs attention")
    expect(
      readDiagnosis({ category: "NO_OUTCOME", blame: "WORKFLOW", fixes: [] })?.fixes[0].action,
    ).toBe("EDIT_WORKFLOW")
    expect(
      readDiagnosis({ headline: "Problem", fixes: [{ action: "RERUN" }] })?.fixes[0],
    ).toMatchObject({
      title: "Run again",
      target: {},
    })
  })
})

describe("legacy diagnosis derivation", () => {
  it.each([true, 42, null, { approved: true, amount: 3 }])(
    "keeps typed suggested JSON %j, ignoring display-only actual text",
    (value) => {
      const parsed = defined(
        readDiagnosis({
          headline: "A check did not match",
          fixes: [
            {
              action: "UPDATE_EXPECTATION",
              target: { check: "ctx.value", entry_index: 0, suggested_value: value },
            },
          ],
          evidence: {
            checks: [{ check: "ctx.value", expected: "old", actual: "True (display only)" }],
          },
        }),
        "diagnosis",
      )

      expect(parsed.fixes[0].target).toHaveProperty("suggested_value", value)
      // null is a real suggestion here, so only a missing value fails.
      const suggestedValue = parsed.fixes[0].target.suggested_value

      if (suggestedValue === undefined) throw new Error("Missing suggested value of the first fix")

      const updated = applyExpectation({
        scenario: { script: [{ expect: { ctx: { value: "old" } } }] },
        entryIndex: 0,
        check: defined(parsed.fixes[0].target.check, "check of the first fix"),
        suggestedValue,
      })

      expect(updated).toEqual({ script: [{ expect: { ctx: { value } } }] })
    },
  )
  it("treats null engine fix targets as absent and labels invalid saved data", () => {
    const result = defined(
      readDiagnosis({
        category: "INVALID_TEST_DATA",
        blame: "TEST_DATA",
        headline: "The saved accounts must be a list.",
        fixes: [
          {
            action: "EDIT_TEST_DATA",
            title: "Correct accounts",
            detail: "Set accounts to a list.",
            target: {
              node: null,
              edge: null,
              entry_index: null,
              check: null,
              fixture: "bad",
              setting: null,
              suggested_value: null,
            },
          },
        ],
      }),
      "diagnosis",
    )

    expect(categoryLabel(result.category)).toBe("The saved test data is not valid")
    expect(result.fixes[0].target).toEqual({ fixture: "bad" })
    expect(result.fixes[0].action).toBe("EDIT_TEST_DATA")
  })
  it("prefers engine diagnoses and leaves passing or ordinary suggestions alone", () => {
    const engine = diagnosis({ category: "ACTION_REFUSED", blame: "WORKFLOW" })

    expect(deriveDiagnosis({ status: "ERROR", diagnosis: engine })).toEqual(engine)
    expect(deriveDiagnosis({ status: "PASSED", failure: "old" })).toBeNull()
    expect(
      deriveDiagnosis({ status: "NEW", needs_model: false }, { kind: "suggestion" }),
    ).toBeNull()
    expect(deriveDiagnosis(null)).toBeNull()
  })

  it("derives checks, failure location and transcript evidence from a legacy mismatch", () => {
    const d = defined(
      deriveDiagnosis({
        status: "FAILED",
        failures: ["script[2]: cursor: expected restart, got end"],
        failure: "The conversation ended early.",
        failure_entry: 2,
        failure_node: "compute/end",
        transcript: [{ entry: 2, kind: "expect", text: "Check the current card" }],
      }),
      "diagnosis",
    )

    expect(d).toMatchObject({
      outcome: "FAILED",
      category: "EXPECTATION_MISMATCH",
      blame: "TEST",
      why: "The recorded result differs from the value this test checks.",
      step: { index: 2, node: "compute/end", entry_kind: "expect" },
      evidence: {
        checks: [{ check: "cursor", expected: "restart", actual: "end" }],
        transcript_tail: ["Check the current card"],
      },
    })
    expect(d.fixes.map((f) => f.action)).toEqual(["EDIT_TEST"])
    expect(d.fixes[0].target).toEqual({ node: "compute/end", entry_index: 2, check: "cursor" })
    expect(
      deriveDiagnosis({
        status: "FAILED",
        failures: ["script[0]: outcome: expected RESTARTED, got none"],
      })?.step?.index,
    ).toBe(0)
  })

  it.each([
    ["UNDRIVABLE_PATH", "NO_DRIVER", "TEST"],
    ["SCENARIO_ERROR", "HARNESS_ERROR", "ENGINE"],
    ["UNHANDLED_TOOL_ERROR", "UNHANDLED_TOOL_ERROR", "WORKFLOW"],
    ["WAIT_NEVER_ENDS", "WAIT_NEVER_ENDS", "WORKFLOW"],
    ["LOOP_LIMIT", "LOOP_LIMIT", "WORKFLOW"],
    ["DUPLICATE_WRITE", "DUPLICATE_WRITE", "WORKFLOW"],
    ["NO_OUTCOME", "NO_OUTCOME", "WORKFLOW"],
    ["UNEXPECTED_END", "UNEXPECTED_END", "WORKFLOW"],
  ])("maps legacy finding %s", (kind, category, blame) => {
    expect(deriveDiagnosis({ kind, node: "ask", message: "A recorded finding." })).toMatchObject({
      category,
      blame,
      outcome: "FINDING",
      step: { node: "ask" },
    })
  })

  it.each([
    ["route diverged", "ROUTE_DIVERGED", "WORKFLOW"],
    ["route stopped early", "ROUTE_STOPPED", "WORKFLOW"],
    ["action was refused", "ACTION_REFUSED", "WORKFLOW"],
    ["no fixture can satisfy this", "DATA_UNSATISFIABLE", "TEST_DATA"],
    ["data changed during the run", "DATA_CHANGES_MID_RUN", "TEST_DATA"],
    ["contradictory conditions", "CONTRADICTORY_CONDITIONS", "WORKFLOW"],
    ["stale test", "STALE_TEST", "TEST"],
    ["unhandled tool error", "UNHANDLED_TOOL_ERROR", "WORKFLOW"],
    ["wait never ends", "WAIT_NEVER_ENDS", "WORKFLOW"],
    ["loop limit", "LOOP_LIMIT", "WORKFLOW"],
    ["duplicate write", "DUPLICATE_WRITE", "WORKFLOW"],
    ["no outcome", "NO_OUTCOME", "WORKFLOW"],
    ["unexpected end", "UNEXPECTED_END", "WORKFLOW"],
    ["invalid saved fixture data", "INVALID_TEST_DATA", "TEST_DATA"],
  ])("maps legacy reason %s", (reason, category, blame) => {
    expect(deriveDiagnosis({ status: "UNDRIVABLE", reason }, { kind: "suggestion" })).toMatchObject(
      {
        category,
        blame,
      },
    )
  })

  it("handles error, blocked-model, skipped and report-only errors without inventing observations", () => {
    expect(deriveDiagnosis({ error: "Worker failed" })).toMatchObject({
      category: "HARNESS_ERROR",
      outcome: "ERROR",
      why: "Worker failed",
    })
    expect(deriveDiagnosis({ status: "ERROR" }, { error: "Worker failed" })).toMatchObject({
      category: "HARNESS_ERROR",
      outcome: "ERROR",
      blame: "ENGINE",
      why: "Worker failed",
    })
    expect(deriveDiagnosis({ status: "ERROR", model_blocked: true })).toMatchObject({
      category: "HARNESS_ERROR",
      blame: "ENVIRONMENT",
    })
    expect(deriveDiagnosis({ status: "FAILED", model_blocked: true })).toMatchObject({
      category: "NEEDS_MODEL",
      outcome: "SKIPPED",
      blame: "ENVIRONMENT",
    })
    expect(
      deriveDiagnosis({ status: "NEW", needs_model: true }, { kind: "suggestion" })?.category,
    ).toBe("NEEDS_MODEL")
    expect(deriveDiagnosis({ status: "SKIPPED" })?.outcome).toBe("SKIPPED")
    expect(deriveDiagnosis({ status: "DEFERRED" })?.outcome).toBe("SKIPPED")
    expect(deriveDiagnosis({ status: "FAILED" })?.fixes).toHaveLength(1)
    expect(
      deriveDiagnosis(
        { status: "UNDRIVABLE", scenario: { generated: { edges: ["a->b"] } } },
        { kind: "suggestion" },
      )?.route?.planned,
    ).toEqual(["a->b"])
  })
})

describe("route timeline", () => {
  it("shows a common prefix, the first divergence, missed plan, off-plan route and reconvergence", () => {
    const a = "a->b:next",
      b = "b->c:yes",
      c = "c->end",
      x = "b->x:no",
      y = "x->end"
    const timeline = routeTimeline({
      route: null,
      planned: [a, b, c, "end->done"],
      taken: [a, x, y, "end->done"],
    })

    expect(timeline.divergedAt).toBe(1)
    expect(timeline.items.map((item) => [item.edge, item.state])).toEqual([
      [a, "ok"],
      [b, "diverged"],
      [x, "taken-off-plan"],
      [c, "planned-not-taken"],
      [y, "taken-off-plan"],
      ["end->done", "ok"],
    ])
    expect(timeline.items[1]).toMatchObject({ from: "b", to: "c", label: "Yes" })
  })
  it("handles matching, empty, stopped and unplanned routes, and tolerates malformed ids", () => {
    expect(routeTimeline({})).toEqual({ items: [], divergedAt: null })
    expect(routeTimeline({ route: null, planned: ["a->b"], taken: ["a->b"] }).divergedAt).toBeNull()
    expect(
      routeTimeline({ route: null, planned: ["a->b", "b->c"], taken: ["a->b"] }).items[1]?.state,
    ).toBe("planned-not-taken")
    expect(routeTimeline({ route: null, planned: [], taken: ["a->b"] }).items[0]?.state).toBe(
      "taken-off-plan",
    )
    expect(routeTimeline({ route: null, planned: undefined, taken: ["bad"] }).items[0]).toEqual({
      edge: "bad",
      from: "",
      to: "",
      label: "bad",
      state: "ok",
    })
    expect(
      routeTimeline({ route: { planned: ["a->b"], taken: ["a->c"], diverged_at: 0 } }).divergedAt,
    ).toBe(0)
  })
})

describe("diagnosis summaries and integration", () => {
  it("counts both report scenarios and findings, filters by blame/category and uses plain plurals", () => {
    const values = [
      diagnosis({ blame: "WORKFLOW" }),
      diagnosis({ blame: "WORKFLOW" }),
      diagnosis({ blame: "WORKFLOW" }),
      diagnosis({ blame: "TEST_DATA" }),
      diagnosis({ blame: "TEST_DATA" }),
      diagnosis({ blame: "ENVIRONMENT" }),
    ]

    expect(summarizeDiagnoses(values)).toMatchObject({
      total: 6,
      by_blame: { WORKFLOW: 3, TEST_DATA: 2, ENVIRONMENT: 1 },
      by_category: { EXPECTATION_MISMATCH: 6 },
      sentence: "3 need workflow changes, 2 need test data, 1 needs setup",
    })
    expect(
      filterDiagnoses([...values, null], { blame: "WORKFLOW", category: "EXPECTATION_MISMATCH" }),
    ).toHaveLength(3)
    expect(filterDiagnoses(values, { category: "NO_OUTCOME" })).toEqual([])
    expect(summarizeDiagnoses([]).sentence).toBe("No problems need attention.")
    expect(summarizeDiagnoses([diagnosis({ category: "__proto__" })]).by_category).toHaveProperty(
      "__proto__",
      1,
    )
  })
  it("prefers valid engine summary counts, including zero; malformed or missing summaries fall back locally", () => {
    const raw = {
      scenarios: [{ status: "FAILED", failure: "Old failure" }],
      findings: [{ kind: "NO_OUTCOME", message: "No ending" }],
    }
    const local = defined(readReport(raw), "report")

    expect(summarizeReport(local).total).toBe(2)
    const summary = {
      by_blame: { WORKFLOW: 3, ENVIRONMENT: 1 },
      by_category: { NO_OUTCOME: 4 },
      total: 4,
    }
    const modern = defined(readReport({ ...raw, diagnosis_summary: summary }), "report")

    expect(modern.diagnosisSummary).toEqual(summary)
    expect(summarizeReport(modern)).toMatchObject({
      ...summary,
      sentence: "3 need workflow changes, 1 needs setup",
    })
    expect(
      summarizeReport(
        readReport({ ...raw, diagnosis_summary: { by_blame: {}, by_category: {}, total: 0 } }),
      ).total,
    ).toBe(0)

    for (const bad of [
      null,
      [],
      {},
      { by_blame: [], by_category: {}, total: 0 },
      { by_blame: { TEST: -1 }, by_category: {}, total: 1 },
    ]) {
      expect(readDiagnosisSummary(bad)).toBeNull()
      expect(summarizeReport(readReport({ ...raw, diagnosis_summary: bad })).total).toBe(2)
    }

    expect(
      summarizeDiagnoses([], { total: 1, by_blame: { FUTURE: 1 }, by_category: { FUTURE: 1 } })
        .sentence,
    ).toBe("1 needs attention")
  })
  it("carries engine/derived diagnoses through reports, findings, coverage and suggestion rows", () => {
    const engine = diagnosis()
    const report = defined(
      readReport({
        scenarios: [
          { status: "FAILED", diagnosis: engine },
          { status: "PASSED" },
          { status: "ERROR", failure: "Worker failed" },
        ],
        findings: [{ kind: "NO_OUTCOME", message: "No ending", diagnosis: engine }],
        coverage: { total_edges: 3, covered_edges: 1, diagnosis: engine },
      }),
      "report",
    )

    expect(report.scenarios.map((s) => s.diagnosis?.category ?? null)).toEqual([
      "EXPECTATION_MISMATCH",
      null,
      "HARNESS_ERROR",
    ])
    expect(report.findings?.[0]?.items[0]?.diagnosis).toEqual(engine)
    expect(report.coverage?.diagnosis).toEqual(engine)
    const suggestion: Suggestion = {
      id: "s",
      graph_id: "g",
      draft_revision: 1,
      criterion: "EDGES",
      path_id: "p",
      scenario: {},
      status: "UNDRIVABLE",
      reason: "No route driver",
      fixture_ref: null,
      needs_model: false,
    }

    expect(suggestionRow({ suggestion }).diagnosis?.category).toBe("NO_DRIVER")
    expect(
      suggestionRow({ suggestion: { ...suggestion, diagnosis: wireDiagnosis(engine) } }).diagnosis,
    ).toEqual(engine)
  })
  it("copies plain headline, why, card/entry, checks, source location and engineering detail", () => {
    const text = copyDiagnosisDetails(
      diagnosis({
        step: {
          index: 0,
          entry_kind: "expect",
          node: "ask",
          node_label: null,
          expected_edge: null,
          taken_edge: null,
          location: { file: "tests.yaml", line: 3 },
        },
        evidence: {
          checks: [{ check: "status", expected: "RUNNING", actual: "FAILED" }],
          transcript_tail: ["Customer presses No"],
          tool: null,
          tool_error: null,
          detail: "Connection closed",
        },
      }),
    )

    expect(text).toContain("Entry 1: Check\nCard: Ask\ntests.yaml:3")
    expect(text).toContain('Run status: expected "RUNNING", got "FAILED"')
    expect(text).toContain("Connection closed\nCustomer presses No")
    expect(copyDiagnosisDetails(diagnosis())).toBe(
      "The ending did not match\nThe test expected a restart, but the customer cancelled.",
    )
  })
})
