/**
 * Failed tests explained: each diagnosis says whose problem it is and offers fixes that change
 * the workflow, the test or the test customer. The reports, suggestions and customers are served
 * here (checked against the API's schema); saves go to the engine, on a throwaway copy of
 * restart_instance.
 */
import { mkdir } from "node:fs/promises"
import { join } from "node:path"

import { expect, test, type Page } from "@playwright/test"

import type { Diagnosis, Fix } from "@/shared/api/builder/diagnosis"
import type { Suggestion } from "@/shared/api/builder/dto"
import type { components } from "@/shared/api/builder/schema"
import { isBuilderSchema } from "@/shared/api/builder/schema-wire"
import { defined } from "@/shared/lib/defined"

import { objectAt, readJsonBody, textAt } from "../unit/support/json"
import { selectedValue } from "./support/select"
import {
  call,
  discard,
  draftOf,
  otherDrafts,
  parseDraft,
  seed,
  version,
  type Draft,
  type Json,
} from "./support/throwaway"

const GRAPH = "e2e_diagnosis"
const CHECK = "19000000-0000-4000-8000-000000000901"
const SID = "19000000-0000-4000-8000-000000000902"
const SHOTS = "test-results/shots/test-diagnosis"
const planned = ["show_health->confirm_restart:next", "confirm_restart->ask_cause:yes"]
const fix = (
  action: Fix["action"],
  title: string,
  detail: string,
  target: Fix["target"] = {},
): Fix => ({
  action,
  title,
  detail,
  target,
})

type BuilderSchemas = components["schemas"]

const isWireDiagnosis = isBuilderSchema("Diagnosis")

/** `d` as the engine sends it; fails the test if the mock is not a valid API answer. */
function wireDiagnosis(d: Diagnosis): BuilderSchemas["Diagnosis"] {
  const problems: string[] = []

  if (!isWireDiagnosis(d, problems)) throw new Error(`not a wire diagnosis: ${problems.join("; ")}`)

  return d
}

function diagnosis(
  category: Diagnosis["category"],
  blame: Diagnosis["blame"],
  headline: string,
  fixes: Fix[],
): Diagnosis {
  return {
    category,
    blame,
    headline,
    outcome: "FAILED",
    why: "The recorded conversation does not satisfy this test.",
    step: {
      index: 0,
      entry_kind: "expect",
      node: "confirm_restart",
      node_label: "Confirm restart",
      expected_edge: null,
      taken_edge: null,
      location: null,
    },
    route: null,
    evidence: {
      checks: [],
      transcript_tail: ["Customer presses No", "Bot: Restart cancelled"],
      tool: null,
      tool_error: null,
      detail: "Recorded by the test runner.",
    },
    fixes: [defined(fixes[0], "first fix"), ...fixes.slice(1)],
  }
}

async function fakeDiagnoses(page: Page, initial: Draft) {
  let draft = initial
  // The database's own clock: the check must not be from before the draft, which a container's
  // clock running ahead of this machine's would make it.
  const stored = objectAt(await call("GET", `/drafts/${GRAPH}`), "draft")
  const at = textAt(stored.created_at, "draft.created_at")
  const saves: Json[] = []
  const checks: Json[] = []
  const dismissed: string[] = []
  const mismatch = diagnosis(
    "EXPECTATION_MISMATCH",
    "TEST",
    "Expected Confirm restart; the conversation was at Show health.",
    [
      fix(
        "UPDATE_EXPECTATION",
        "Use the recorded card",
        "Use Show health only if this is the intended stopping point.",
        { entry_index: 0, check: "cursor", suggested_value: "show_health" },
      ),
      fix("EDIT_TEST", "Edit this check", "Change the expected card at entry 1.", {
        entry_index: 0,
      }),
      fix("UPDATE_EXPECTATION", "Remove the reply requirement", "No reply was sent.", {
        check: "says",
        entry_index: 0,
        remove_check: true,
      }),
    ],
  )

  mismatch.evidence.checks = [
    { check: "cursor", expected: "confirm_restart", actual: "show_health" },
    { check: "SAYS", expected: "Restart ready", actual: "replies none" },
  ]
  mismatch.why = "The test checks the restart question before the conversation has reached it."
  const diverged = diagnosis(
    "ROUTE_DIVERGED",
    "WORKFLOW",
    "The customer chose No instead of continuing to the restart.",
    [
      fix(
        "EDIT_WORKFLOW",
        "Check the restart choice",
        "Check the Yes and No exits on Confirm restart.",
        {
          node: "confirm_restart",
        },
      ),
      fix("EDIT_TEST", "Edit the restart route", "Choose the intended button at entry 1.", {
        entry_index: 0,
      }),
    ],
  )

  diverged.route = {
    planned,
    taken: [defined(planned[0], "first planned edge"), "confirm_restart->done_not_restarted:no"],
    diverged_at: 1,
  }
  diverged.why =
    "The recorded No button took the cancellation exit; this test planned the Yes exit."
  const model = diagnosis(
    "NEEDS_MODEL",
    "ENVIRONMENT",
    "The restart decision needs a configured model.",
    [
      fix(
        "CONFIGURE",
        "Configure the model",
        "Ask the engine administrator to configure the model before running this decision.",
        { setting: "GOOGLE_API_KEY" },
      ),
    ],
  )
  const harness = diagnosis(
    "HARNESS_ERROR",
    "ENGINE",
    "The test worker stopped before recording the result.",
    [
      fix(
        "REPORT_BUG",
        "Report the worker failure",
        "Include the worker connection failure and this test in the report.",
      ),
      fix("RERUN", "Try the worker again", "Run the tests after restarting the worker."),
    ],
  )

  harness.outcome = "ERROR"
  harness.why = "The worker lost its database connection before it could finish the check."
  model.why = "This decision uses the model, but the test runner has no model credentials."
  const data = diagnosis(
    "DATA_UNSATISFIABLE",
    "TEST_DATA",
    "This route needs an instance hotter than 90 degrees.",
    [
      fix(
        "CREATE_TEST_DATA",
        "Create the required customer",
        "Create an instance with a temperature above 90.",
        {
          fixture: "healthy",
          suggested_value: "diagnosis_customer",
        },
      ),
    ],
  )

  data.outcome = "UNDRIVABLE"
  data.why = "The selected customer's instance is at 50 degrees, below the guard threshold of 90."
  data.step = { ...defined(data.step, "diagnosis step"), index: null, entry_kind: null }
  data.route = { planned, taken: [], diverged_at: 0 }
  const contradiction = diagnosis(
    "CONTRADICTORY_CONDITIONS",
    "WORKFLOW",
    "The same instance cannot be both running and stopped.",
    [
      fix(
        "EDIT_WORKFLOW",
        "Correct the status conditions",
        "Remove the running and stopped contradiction from Confirm restart.",
        { node: "confirm_restart" },
      ),
    ],
  )

  contradiction.outcome = "UNDRIVABLE"
  contradiction.why = "Two guards require opposite states for the same instance on this route."
  contradiction.step = {
    ...defined(contradiction.step, "contradiction step"),
    index: null,
    entry_kind: null,
  }
  contradiction.route = { planned, taken: [], diverged_at: 1 }
  const finding = diagnosis(
    "WAIT_NEVER_ENDS",
    "WORKFLOW",
    "Restart updates have no timeout route.",
    [
      fix("EDIT_TEST_DATA", "Edit restart customer", "Set the restart callback status to failed.", {
        fixture: "diagnosis_existing",
      }),
      fix("RERUN", "Try this route again", "Run the original generated route."),
    ],
  )

  finding.outcome = "FINDING"
  finding.why = "The restart wait handles callbacks but has no exit when a callback never arrives."
  finding.step = {
    ...defined(finding.step, "finding step"),
    index: null,
    entry_kind: null,
    node: "await_restart",
    node_label: "Wait for restart updates",
  }
  const changing = diagnosis(
    "DATA_CHANGES_MID_RUN",
    "TEST_DATA",
    "Load instances needs different data mid-run.",
    [
      fix(
        "CREATE_TEST_DATA",
        "Split the test",
        "Split at Load instances and give each test a separate customer.",
        {
          node: "load_instances",
        },
      ),
      fix(
        "EDIT_TEST_DATA",
        "Change the test data mid-run",
        "Mid-run fixture swaps are not supported yet.",
        {
          node: "load_instances",
        },
      ),
    ],
  )

  changing.outcome = "UNDRIVABLE"
  changing.why =
    "At the earlier read, Load instances finds exactly 1 record; at the later read, Load instances finds no records. One fixed fixture cannot meet both."
  changing.step = {
    ...defined(changing.step, "changing step"),
    index: null,
    entry_kind: null,
    node: "load_instances",
    node_label: "Load instances",
  }
  changing.route = {
    planned: [
      "load_instances->how_many:next",
      "how_many->use_only_one:next",
      "clear_for_next->load_instances:next",
      "load_instances->how_many:next",
    ],
    taken: [],
    diverged_at: null,
  }
  const scenarios = [mismatch, diverged, model, harness].map((d, i) => ({
    id: `diagnosis_${i}`,
    title: [
      "Checks the current card",
      "Checks the restart route",
      "Checks the model",
      "Checks the worker",
    ][i],
    status: d.outcome === "ERROR" ? "ERROR" : "FAILED",
    diagnosis: d,
  }))
  const suggestions = [data, contradiction, model, changing].map((d, i): Suggestion => ({
    id: i === 0 ? SID : `${SID.slice(0, -1)}${i + 3}`,
    graph_id: GRAPH,
    draft_revision: initial.revision,
    path_id: `diagnosis-path-${i}`,
    criterion: "EDGES",
    status: "UNDRIVABLE",
    needs_model: i === 2,
    reason: d.headline,
    fixture_ref: null,
    scenario: {
      id: `suggested_${i}`,
      title: `Restart route ${i + 1}`,
      fixture: "healthy",
      script: [],
      generated: { path_id: `diagnosis-path-${i}`, edges: planned },
    },
    diagnosis: wireDiagnosis(d),
  }))

  // This saved generated test can be rerun through its original suggestion.
  suggestions.push({
    ...defined(suggestions[0], "first suggestion"),
    id: `${SID.slice(0, -1)}9`,
    path_id: "generated-route",
    status: "ACCEPTED",
    diagnosis: undefined,
    scenario: objectAt(initial.scenarios[1], "initial.scenarios[1]"),
  })
  const run = () => ({
    check_id: CHECK,
    graph_id: GRAPH,
    kind: checks.at(-1)?.kind ?? "GATE",
    draft_revision: draft.revision,
    candidate_checksum: "diagnosis-e2e",
    scenario_ids: [],
    suggestion_ids: [],
    status: "FAILED",
    requested_at: at,
    requested_by: "e2e",
    attempts: 1,
    started_at: at,
    finished_at: at,
    report: {
      scenarios,
      counts: { FAILED: 3, ERROR: 1 },
      findings: [
        {
          kind: "WAIT_NEVER_ENDS",
          node: "await_restart",
          path_id: "diagnosis-path-0",
          message: finding.headline,
          diagnosis: finding,
        },
      ],
      diagnosis_summary: {
        by_blame: { TEST: 1, WORKFLOW: 2, ENVIRONMENT: 1, ENGINE: 1 },
        by_category: {
          EXPECTATION_MISMATCH: 1,
          ROUTE_DIVERGED: 1,
          NEEDS_MODEL: 1,
          HARNESS_ERROR: 1,
          WAIT_NEVER_ENDS: 1,
        },
        total: 5,
      },
    },
  })

  await page.route("**/v1/builder/**", async (route) => {
    const req = route.request()
    const path = new URL(req.url()).pathname.replace("/v1/builder", "")
    const reply = (json: unknown, headers = {}) => route.fulfill({ json, headers })

    if (
      (path === "/fixtures" && req.method() === "POST") ||
      (path === "/fixtures/diagnosis_existing" && req.method() === "PUT")
    )
      return route.fulfill({
        status: 422,
        json: {
          status: 422,
          title: "Invalid customer",
          code: "INVALID",
          detail: "Correct the customer data.",
          diagnostics: [
            {
              code: "BAD_REQUEST",
              severity: "error",
              yaml_path: "body.id",
              message: "Use a short identifier",
            },
            {
              code: "FIXTURE_BASE",
              severity: "error",
              yaml_path: "body.base",
              message: "Choose an existing base customer",
            },
            {
              code: "FIXTURE_DATA",
              severity: "error",
              field: "accounts",
              yaml_path: "accounts",
              message: "Must be a list",
              value: {},
            },
          ],
        },
      })

    if (path === `/drafts/${GRAPH}` && req.method() === "PUT") {
      saves.push(objectAt(req.postDataJSON(), "saved draft"))
      const response = await route.fetch()

      draft = parseDraft(await readJsonBody(response))

      return route.fulfill({ response })
    }

    if (path === `/graphs/${GRAPH}/events`)
      return reply({
        items: [
          {
            event_id: CHECK,
            version: null,
            graph_id: GRAPH,
            kind: "CHECK_REQUESTED",
            at,
            actor: "e2e",
            details: { check_id: CHECK, kind: "GATE", draft_revision: draft.revision },
          },
        ],
        next_cursor: null,
      })

    if (path === `/checks/${CHECK}`) return reply(run())

    if (path === `/drafts/${GRAPH}/checks` && req.method() === "POST") {
      checks.push(objectAt(req.postDataJSON(), "check request"))

      return reply(run())
    }

    if (path === `/drafts/${GRAPH}/suggestions`) return reply(suggestions)

    if (path === `/drafts/${GRAPH}/paths`) return reply([], { "X-Paths-Truncated": "false" })

    if (path === "/fixtures" && !new URL(req.url()).searchParams.has("cursor"))
      return reply({ items: [], next_cursor: "more-customers" })

    if (path === "/fixtures")
      return reply({
        items: [
          {
            id: "diagnosis_existing",
            base: null,
            data: { status: "pending" },
            covers: [GRAPH],
            origin: "HAND",
            created_by: "e2e",
            revision: 1,
          },
        ],
        next_cursor: null,
      })

    if (path === "/fixtures/diagnosis_existing")
      return reply(
        {
          id: "diagnosis_existing",
          base: null,
          data: { status: "pending" },
          covers: [GRAPH],
          origin: "HAND",
          created_by: "e2e",
          revision: 1,
        },
        { ETag: '"1"' },
      )

    const id = /^\/suggestions\/([^/]+):dismiss$/.exec(path)?.[1]

    if (id) {
      dismissed.push(id)
      const dismissedRow = defined(
        suggestions.find((s) => s.id === id),
        `suggestion ${id}`,
      )

      dismissedRow.status = "DISMISSED"

      return reply(dismissedRow)
    }

    return route.fallback()
  })

  return { saves, checks, dismissed }
}

let before: Map<string, string>

test.beforeAll(async () => {
  before = await otherDrafts(GRAPH)
  await mkdir(SHOTS, { recursive: true })
})
test.afterAll(async () => {
  await discard(GRAPH)
  expect(await otherDrafts(GRAPH)).toEqual(before)
})

test("diagnoses explain failures and their fixes change the workflow, test or customer", async ({
  page,
  context,
}) => {
  test.setTimeout(300_000)
  const errors: string[] = []

  page.on("pageerror", (e) => errors.push(e.message))
  const base = await version("restart_instance")

  const initial = await seed(GRAPH, base.spec, {
    scenarios: Array.from({ length: 4 }, (_, i) => ({
      id: `diagnosis_${i}`,
      title: `Diagnosis test ${i}`,
      fixture: "healthy",
      script: [{ expect: { cursor: "confirm_restart", says: ["Restart ready"] } }],
      ...(i === 1
        ? { generated: { path_id: "generated-route", criterion: "EDGES", edges: planned } }
        : {}),
    })),
  })
  const state = await fakeDiagnoses(page, initial)

  await context.grantPermissions(["clipboard-read", "clipboard-write"])
  // The Tests tab's lower sections are closed until opened, and remembered: left open here.
  await page.addInitScript(() => {
    const open = { "tests-results": true, "tests-suggested": true, "tests-customers": true }

    window.localStorage.setItem("builder.tests.sections", JSON.stringify(open))
  })
  const open = () => page.goto(`/graphs/${GRAPH}/draft/scenarios`)
  const report = page.locator(".scenarios-page .check-run").first()
  const card = (category: string) => report.locator(`[data-category="${category}"]`)

  await open()
  await expect(report.getByRole("status").first()).toHaveText(
    "2 need workflow changes, 1 needs test changes, 1 needs setup, 1 needs an engine fix",
  )
  const evidence = card("EXPECTATION_MISMATCH").getByRole("table")

  await expect(evidence.getByRole("rowheader", { name: "Current card", exact: true })).toBeVisible()
  await expect(evidence.getByRole("rowheader", { name: "Reply contains", exact: true })).toHaveCSS(
    "text-transform",
    "none",
  )
  await expect(evidence.getByRole("cell", { name: "No reply", exact: true })).toBeVisible()
  await card("HARNESS_ERROR").screenshot({ path: join(SHOTS, "harness-error.png") })
  const data = page.locator('.suggestion-list [data-category="DATA_UNSATISFIABLE"]')
  const changing = page.locator('.suggestion-list [data-category="DATA_CHANGES_MID_RUN"]')

  await expect(
    changing.getByRole("heading", { name: "The route needs different data on a later read" }),
  ).toBeVisible()
  await expect(changing).toContainText(
    "At the earlier read, Load instances finds exactly 1 record; at the later read, Load instances finds no records.",
  )
  await expect(changing.getByRole("heading", { name: "Planned route" })).toBeVisible()
  await changing.getByRole("button", { name: "Edit test", exact: true }).click()
  await expect(page.locator('[aria-label="Edit suggested test"]')).toBeVisible()
  await open()
  await changing.getByRole("button", { name: "Create test data", exact: true }).click()
  await expect(page.getByRole("form", { name: "New test customer", exact: true })).toBeVisible()
  await expect(page.getByRole("form", { name: "New test customer", exact: true })).toContainText(
    "Split at Load instances",
  )
  await open()
  await report.getByRole("button", { name: "Test needs a change (1)", exact: true }).click()
  await expect(card("EXPECTATION_MISMATCH")).toBeVisible()
  await expect(card("ROUTE_DIVERGED")).toHaveCount(0)
  await report.getByRole("button", { name: "All results", exact: true }).click()
  await report
    .getByRole("button", { name: "The conversation took a different way (1)", exact: true })
    .click()
  await expect(card("EXPECTATION_MISMATCH")).toHaveCount(0)
  await report.getByRole("button", { name: "All results", exact: true }).click()
  await card("EXPECTATION_MISMATCH")
    .getByRole("button", { name: "Copy details", exact: true })
    .click()
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toContain("Expected Confirm restart")
  await card("HARNESS_ERROR").getByRole("button", { name: "Copy bug report" }).click()
  await expect
    .poll(() => page.evaluate(() => navigator.clipboard.readText()))
    .toContain("Engine problem")
  await expect(card("NEEDS_MODEL")).toContainText("Google api key")
  await card("ROUTE_DIVERGED").getByRole("link", { name: "Edit workflow on canvas" }).click()
  await expect(page).toHaveURL(/focus=confirm_restart/)
  await expect(page).toHaveURL(/diagnosisRoute=/)
  await expect(page.locator(".diagnosis-planned").first()).toBeAttached()
  await expect(page.locator(".diagnosis-taken").first()).toBeAttached()
  await expect(page.getByTestId("flow-side")).toHaveAttribute("data-step", "confirm_restart")
  await expect
    .poll(() =>
      page
        .locator(".diagnosis-planned")
        .evaluateAll((els) =>
          els.some(
            (el) =>
              el.getBoundingClientRect().width > 0 &&
              getComputedStyle(el).stroke === "rgb(124, 58, 237)",
          ),
        ),
    )
    .toBe(true)
  await page.getByRole("button", { name: "Clear diagnosis route" }).click()
  await expect(page).not.toHaveURL(/diagnosisRoute=/)
  await expect(page.locator(".diagnosis-planned, .diagnosis-taken")).toHaveCount(0)
  await open()
  await card("EXPECTATION_MISMATCH").getByRole("button", { name: "Edit test at entry 1" }).click()
  await expect(page.locator('[data-diagnosis-entry="0"].diagnosis-entry')).toBeFocused()
  await expect(
    selectedValue(page.locator(".diagnosis-entry").getByLabel("expect cursor")),
  ).toHaveValue("confirm_restart")
  await open()
  await card("EXPECTATION_MISMATCH").getByRole("button", { name: "Use the actual result" }).click()
  await expect(
    page.getByRole("status").filter({ hasText: "Expectation saved" }).first(),
  ).toBeVisible()
  expect(state.saves.at(-1)?.scenarios).toMatchObject([
    { script: [{ expect: { cursor: "show_health", says: ["Restart ready"] } }] },
    {},
    {},
    {},
  ])
  expect(defined((await draftOf(GRAPH)).scenarios[0], "first draft scenario").script).toEqual([
    { expect: { cursor: "show_health", says: ["Restart ready"] } },
  ])
  await open()
  await card("EXPECTATION_MISMATCH")
    .getByRole("button", { name: "Remove this check", exact: true })
    .click()
  const removed = page
    .getByRole("status")
    .filter({ hasText: "Check removed. Run the test again to check it." })
    .first()

  await expect(removed).toBeInViewport()
  await expect(removed).toBeFocused()
  await expect(removed.getByRole("button", { name: "Re-run this test" })).toBeInViewport()
  expect(defined((await draftOf(GRAPH)).scenarios[0], "first draft scenario").script).toEqual([
    { expect: { cursor: "show_health" } },
  ])
  await open()
  await data.getByRole("button", { name: "Create test data", exact: true }).click()
  const customer = page.getByRole("form", { name: "New test customer", exact: true })

  await expect(customer.getByLabel("Customer id", { exact: true })).toHaveValue(
    "diagnosis_customer",
  )
  await expect(selectedValue(customer.getByLabel("Start from"))).toHaveValue("healthy")
  await expect(customer.getByLabel("Covers (one per line)")).toHaveValue(GRAPH)
  await expect(customer).toContainText("a temperature above 90")
  await customer.getByRole("button", { name: "Save customer", exact: true }).click()
  await expect(customer.locator("#fixture-data-errors")).toHaveText("accounts: Must be a list")
  await expect(customer.getByLabel("Customer id", { exact: true })).toHaveAttribute(
    "aria-invalid",
    "true",
  )
  await expect(customer.locator("#fixture-id-errors")).toHaveText("id: Use a short identifier")
  await expect(customer.locator("#fixture-base-errors")).toHaveText(
    "base: Choose an existing base customer",
  )
  await expect(customer.getByLabel("Start from")).toHaveAttribute("aria-invalid", "true")
  await expect(customer).not.toContainText("reload after a conflict")
  await expect(customer.getByLabel("Customer data")).toHaveAttribute("aria-invalid", "true")
  await open()
  await card("WAIT_NEVER_ENDS").getByRole("button", { name: "Edit test data", exact: true }).click()
  await expect(
    page
      .getByRole("form", { name: "Edit test customer" })
      .getByLabel("Customer id", { exact: true }),
  ).toHaveValue("diagnosis_existing")
  const editingCustomer = page.getByRole("form", { name: "Edit test customer" })

  await editingCustomer.getByRole("button", { name: "Save customer", exact: true }).click()
  await expect(editingCustomer.locator("#fixture-data-errors")).toHaveText(
    "accounts: Must be a list",
  )
  await expect(editingCustomer.locator("#fixture-id-errors")).toHaveText(
    "id: Use a short identifier",
  )
  await expect(editingCustomer.locator("#fixture-base-errors")).toHaveText(
    "base: Choose an existing base customer",
  )
  await expect(editingCustomer).not.toContainText("reload after a conflict")
  await open()
  const contradiction = page.locator('.suggestion-list [data-category="CONTRADICTORY_CONDITIONS"]')

  await contradiction.getByRole("button", { name: "Ignore this route" }).click()
  await expect.poll(() => state.dismissed.length).toBe(1)
  await expect(contradiction.getByRole("button", { name: "Ignore this route" })).toHaveCount(0)
  await expect(page.getByRole("heading", { name: "Dismissed tests", exact: true })).toBeVisible()
  await card("EXPECTATION_MISMATCH").getByRole("button", { name: "Re-run this test" }).click()
  await expect
    .poll(() => state.checks.at(-1))
    .toEqual({ kind: "GATE", scenario_ids: ["diagnosis_0"] })
  await card("ROUTE_DIVERGED").getByRole("button", { name: "Re-run this test" }).click()
  await expect
    .poll(() => state.checks.at(-1))
    .toEqual({ kind: "GATE", scenario_ids: ["diagnosis_1"] })
  await card("WAIT_NEVER_ENDS").getByRole("button", { name: "Re-run this test" }).click()
  await expect.poll(() => state.checks.at(-1)).toEqual({ kind: "EXPLORE", suggestion_ids: [SID] })
  await page.getByRole("button", { name: "Run tests", exact: true }).click()
  await expect.poll(() => state.checks.at(-1)).toEqual({})

  expect(errors).toEqual([])
})
