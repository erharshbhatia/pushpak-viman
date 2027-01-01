/**
 * Generated tests of a restart draft, using real endpoints or a stateful API-shaped fake.
 * Accept writes the real draft using its ETag. Gate checks, validation and publishing
 * always go to the engine. Set E2E_REAL_TEST_GENERATION=1 to disable every route fake.
 */
import { mkdir } from "node:fs/promises"
import { join } from "node:path"

import { expect, test, type Page } from "@playwright/test"

import type { Coverage, CoveragePath, EdgeRef, Fixture, Suggestion } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"

import { listAt, numberAt, objectAt, readJsonBody, textAt } from "../unit/support/json"
import { API } from "./support/backend"
import { display } from "./support/canvasBar"
import {
  call,
  callDraft,
  discard,
  draftOf,
  otherDrafts,
  parseDraft,
  seed,
  version,
  type Draft,
  type Json,
} from "./support/throwaway"

const REAL = process.env.E2E_REAL_TEST_GENERATION === "1"
const GRAPH = REAL ? "restart_instance" : "e2e_test_generation"
const SHOTS = "test-results/shots/test-generation"
const CHECK = "19000000-0000-4000-8000-000000000001"
let before: Map<string, string>
const createdFixtures: { id: string; revision: number }[] = []
let original: Draft | null = null

function edge(from: string, label: string, to: string): EdgeRef {
  return { source: from, label, target: to, id: `${from}->${to}:${label}` }
}

async function screenshot(page: Page, name: string) {
  const style = await page.addStyleTag({
    content: `
      body:has(.scenarios-tab), body:has(.publish-page) { height: auto; }
      body:has(.scenarios-tab) .shell, body:has(.publish-page) .shell,
      body:has(.scenarios-tab) .editor, body:has(.publish-page) .editor { height: auto; }
      body:has(.scenarios-tab) .shell-main, body:has(.publish-page) .shell-main { overflow: visible; }
      .scenarios-tab, .publish-page { position: relative; overflow: visible; }
    `,
  })

  try {
    await page.screenshot({ path: join(SHOTS, name), fullPage: true })
  } finally {
    await style.evaluate((el) => el.parentNode?.removeChild(el))
  }
}

async function fakeTestGeneration(page: Page, initial: Draft, template: Json) {
  const edges = [
    edge("show_health", "next", "confirm_restart"),
    edge("confirm_restart", "yes", "ask_cause"),
    edge("ask_cause", "next", "check_status"),
    edge("confirm_restart", "no", "done_not_restarted"),
    edge("check_status", "next", "compare_status"),
  ]
  const paths: CoveragePath[] = edges.map((e, i) => ({
    id: `route-${i + 1}`,
    criterion: "EDGES",
    steps: [
      {
        edge: e,
        driver: e.source === "confirm_restart" ? "BUTTON" : "GUARD",
        button: e.source === "confirm_restart" ? e.label : null,
        source: null,
        duration: null,
        tool: null,
        constraints: [],
      },
    ],
    nodes: [e.source, e.target],
    intent: null,
    outcome: null,
  }))
  let draft = initial
  let suggestions: Suggestion[] = []
  let finished = false
  let requestedAt: string | null = null
  let selected: string[] = []
  const fixtures: Fixture[] = []
  const coverage = (): Coverage => ({
    total_edges: edges.length,
    covered_edges: finished ? 3 : 0,
    total_nodes: 8,
    covered_nodes: finished ? 4 : 0,
    uncovered_edges: (finished ? edges.slice(3) : edges).map((e) => e.id),
    uncovered_nodes: finished ? ["confirm_restart"] : ["show_health", "confirm_restart"],
  })
  const run = () => ({
    check_id: CHECK,
    graph_id: GRAPH,
    kind: "EXPLORE",
    suggestion_ids: selected,
    scenario_ids: [],
    draft_revision: draft.revision,
    candidate_checksum: "e2e-test-generation",
    status: finished ? "FAILED" : "PENDING",
    requested_at: requestedAt,
    requested_by: "builder-ui-e2e",
    attempts: finished ? 1 : 0,
    started_at: finished ? requestedAt : null,
    finished_at: finished ? new Date().toISOString() : null,
    report: finished
      ? {
          status: "FAILED",
          duration_s: 1.5,
          counts: { PASSED: 1, FAILED: 1 },
          coverage: {
            total_edges: edges.length,
            covered_edges: 3,
            total_nodes: 8,
            covered_nodes: 4,
            uncovered_edges: edges.slice(3).map((e) => e.id),
            uncovered_nodes: ["confirm_restart"],
          },
          findings: [
            {
              kind: "WAIT_NEVER_ENDS",
              node: "await_restart",
              path_id: "route-3",
              message: "The restart update did not arrive before the test ended.",
            },
            {
              kind: "NO_OUTCOME",
              node: "confirm_restart",
              path_id: "route-4",
              message: "This route did not reach an ending.",
            },
          ],
          scenarios: selected.map((id) => ({
            id,
            title: suggestions.find((s) => s.id === id)?.scenario.title ?? id,
            status: "FAILED",
            model_calls: 0,
            model_blocked: false,
            duration_s: 0.5,
            failures: ["The route did not finish."],
            edges_taken: edges.slice(0, 3).map((e) => e.id),
          })),
        }
      : null,
  })

  await page.route("**/v1/builder/**", async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname.replace("/v1/builder", "")
    const method = request.method()
    const reply = (json: unknown, status = 200, headers: Record<string, string> = {}) =>
      route.fulfill({ status, json, headers })
    const body = () => objectAt(request.postDataJSON(), "request body")

    if (path === `/drafts/${GRAPH}/paths`)
      return reply(paths, 200, { "X-Paths-Truncated": "false" })

    if (path === `/drafts/${GRAPH}/coverage`) return reply(coverage())

    if (path === `/drafts/${GRAPH}/suggestions:generate`) {
      expect(body()).toMatchObject({ criterion: "EDGES", k: 1, max_paths: 50, use_model: false })
      const titles = [
        "Shows the health before asking to restart",
        "Customer agrees to the restart",
        "Checks the status after the cause",
        "Customer decides not to restart",
      ]

      suggestions = titles.map((title, i) => ({
        id: `19000000-0000-4000-8000-${String(i + 2).padStart(12, "0")}`,
        graph_id: GRAPH,
        draft_revision: draft.revision,
        path_id: defined(paths[i], `path ${i}`).id,
        criterion: "EDGES",
        scenario: {
          ...template,
          id: `G${i + 1}`,
          title,
          generated: {
            path_id: defined(paths[i], `path ${i}`).id,
            criterion: "EDGES",
            edges: [defined(edges[i], `edge ${i}`).id],
          },
        },
        fixture_ref: null,
        status: "NEW",
        reason: null,
        needs_model: false,
      }))

      return reply(suggestions)
    }

    if (path === `/drafts/${GRAPH}/suggestions`) {
      return reply(suggestions)
    }

    const action = /^\/suggestions\/([^/]+):(accept|dismiss)$/.exec(path)

    if (action) {
      const suggestion = suggestions.find((s) => s.id === action[1])

      if (!suggestion) return reply({ code: "NOT_FOUND", message: "No such suggestion" }, 404)

      if (action[2] === "dismiss") {
        suggestion.status = "DISMISSED"

        return reply(suggestion)
      }

      const current = await draftOf(GRAPH)

      if (request.headers()["if-match"] !== `"${current.revision}"`)
        return reply({ code: "CONFLICT", detail: "The draft changed" }, 409)

      // The engine's whole answer goes back: the console checks every field of a draft.
      const answer = await call(
        "PUT",
        `/drafts/${GRAPH}`,
        {
          spec: current.spec,
          layout: current.layout,
          scenarios: [...current.scenarios, suggestion.scenario],
        },
        { "If-Match": `"${current.revision}"` },
      )

      draft = parseDraft(answer)
      suggestion.status = "ACCEPTED"

      return reply(answer, 200, { ETag: `"${draft.revision}"` })
    }

    if (path === `/drafts/${GRAPH}/checks` && method === "POST" && body().kind === "EXPLORE") {
      selected = listAt(body().suggestion_ids, "suggestion_ids").map((id) =>
        textAt(id, "suggestion id"),
      )
      expect(selected).toEqual(suggestions.filter((s) => s.status === "NEW").map((s) => s.id))
      requestedAt = new Date().toISOString()

      return reply(run(), 202)
    }

    if (path === `/checks/${CHECK}`) {
      finished = true

      return reply(run())
    }

    if (path === `/graphs/${GRAPH}/events` && requestedAt) {
      const response = await route.fetch()
      const events = objectAt(await readJsonBody(response), "events")

      listAt(events.items, "events.items").unshift({
        event_id: CHECK,
        graph_id: GRAPH,
        version: null,
        actor: "builder-ui-e2e",
        kind: "CHECK_REQUESTED",
        at: requestedAt,
        details: { check_id: CHECK, draft_revision: draft.revision, kind: "EXPLORE" },
      })

      return reply(events)
    }

    if (path === "/fixtures:describe")
      return reply(
        {
          code: "model_not_configured",
          title: "Service unavailable",
          detail: "No model is configured",
          status: 503,
        },
        503,
        {
          "Content-Type": "application/problem+json",
        },
      )

    if (path === "/fixtures") {
      if (method === "GET") return reply({ items: fixtures, next_cursor: null })

      const input = body()
      const fixture: Fixture = {
        base: null,
        data: {},
        covers: [],
        ...input,
        id: typeof input.id === "string" ? input.id : "e2e-customer",
        origin: "HAND",
        created_by: "local",
        revision: 1,
      }

      fixtures.push(fixture)

      return reply(fixture, 201, { ETag: `"${fixture.revision}"` })
    }

    const fixtureId = /^\/fixtures\/([^/]+)$/.exec(path)?.[1]

    if (fixtureId) {
      const fixture = fixtures.find((f) => f.id === fixtureId)

      if (!fixture) return reply({ code: "NOT_FOUND", message: "No such fixture" }, 404)

      if (method === "GET") return reply(fixture, 200, { ETag: `"${fixture.revision}"` })

      if (request.headers()["if-match"] !== `"${fixture.revision}"`)
        return reply({ code: "CONFLICT", detail: "Reload the customer" }, 409)

      if (method === "DELETE") {
        fixtures.splice(fixtures.indexOf(fixture), 1)

        return route.fulfill({ status: 204 })
      }

      Object.assign(fixture, body(), { revision: fixture.revision + 1 })

      return reply(fixture, 200, { ETag: `"${fixture.revision}"` })
    }

    return route.fallback()
  })
}

test.beforeAll(async () => {
  before = await otherDrafts(GRAPH)
  await mkdir(SHOTS, { recursive: true })
})
test.afterAll(async ({ request }) => {
  for (const fixture of createdFixtures) {
    const response = await request.delete(`${API}/fixtures/${encodeURIComponent(fixture.id)}`, {
      headers: { "X-Builder-Client": "builder-ui-e2e", "If-Match": `"${fixture.revision}"` },
    })

    expect(response.ok()).toBeTruthy()
  }

  if (REAL && original) {
    const current = await draftOf(GRAPH)

    await call(
      "PUT",
      `/drafts/${GRAPH}`,
      { spec: original.spec, layout: original.layout, scenarios: original.scenarios },
      { "If-Match": `"${current.revision}"` },
    )
  } else await discard(GRAPH)

  expect(await otherDrafts(GRAPH)).toEqual(before)
})

test("generate, keep two tests, explore, focus findings and manage test customers", async ({
  page,
}) => {
  test.setTimeout(150_000)
  await page.setViewportSize({ width: 1440, height: 900 })
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))
  const base = await version("restart_instance")
  let draft: Draft

  if (REAL) {
    const response = await fetch(`${API}/drafts/${GRAPH}`)

    expect([200, 404]).toContain(response.status)
    original = response.ok ? parseDraft(await readJsonBody(response)) : null
    const current =
      original ??
      (await callDraft("POST", "/drafts", { graph_id: GRAPH, kind: "ROOT", from_version: 1 }))
    // Suggestions retain accepted/dismissed status for a spec checksum. Isolate each run.
    const spec = {
      ...current.spec,
      graph: {
        ...objectAt(current.spec.graph, "spec.graph"),
        title: `Restart an instance (test ${Date.now()})`,
      },
    }

    draft = await callDraft(
      "PUT",
      `/drafts/${GRAPH}`,
      { spec, layout: current.layout, scenarios: [] },
      { "If-Match": `"${current.revision}"` },
    )
  } else draft = await seed(GRAPH, base.spec, { scenarios: [] })

  if (!REAL)
    await fakeTestGeneration(page, draft, defined(base.scenarios[0], "first base scenario"))

  await page.goto(`/graphs/${GRAPH}/draft/scenarios`)

  // Coverage, suggested tests and test customers open on demand (sections of the Tests tab).
  for (const name of [/^Coverage/, /^Suggested tests/, /^Test customers/])
    await page.getByRole("button", { name }).click()

  const coverage = page.getByRole("region", { name: "Coverage", exact: true })

  await expect(coverage.getByRole("progressbar")).toHaveAttribute("value", "0")
  const suggested = page.getByRole("region", { name: "Suggested tests", exact: true })

  if (!REAL) await expect(suggested).toContainText("No suggested tests yet.")

  await suggested.getByRole("button", { name: "Generate tests", exact: true }).click()
  const accept = suggested.getByRole("button", { name: "Accept", exact: true })

  if (REAL) await expect.poll(() => accept.count()).toBeGreaterThanOrEqual(3)
  else await expect(accept).toHaveCount(4)

  await expect(page.getByRole("heading", { name: /^Suggested tests/ })).toHaveCount(1)
  await expect(suggested.getByRole("heading", { name: "Not added yet", exact: true })).toBeVisible()
  await screenshot(page, "suggested-tests.png")
  await accept.first().click()
  await expect(page.getByTestId("scenario-slot")).toHaveCount(1)
  await accept.first().click()
  await expect(page.getByTestId("scenario-slot")).toHaveCount(2)
  const saved = await draftOf(GRAPH)

  expect(saved.revision).toBe(draft.revision + 2)
  expect(saved.scenarios).toHaveLength(2)
  expect(defined(saved.scenarios[0], "first saved scenario").generated).toBeTruthy()
  await expect(page.getByTestId("scenario-slot").first()).toContainText(/generated/i)
  await suggested.getByRole("button", { name: "Run suggested tests", exact: true }).click()
  const report = suggested.getByTestId("check-run")

  await expect(report).toHaveAttribute("data-status", /PASSED|FAILED|ERROR/)
  await expect(report).toContainText("Exploration run (doesn't affect publishing)")
  await expect
    .poll(async () => Number(await coverage.getByRole("progressbar").getAttribute("value")))
    .toBeGreaterThan(0)

  if (!REAL) {
    await expect(page.getByTestId("section-tests-coverage")).toContainText("3 of 5 ways covered")
    await expect(report.getByRole("heading", { name: /wait/i, level: 3 })).toBeVisible()
    await expect(report.getByRole("heading", { name: /ending/i, level: 3 })).toBeVisible()
  }

  const coverageLabel = defined(
    await coverage.getByRole("progressbar").getAttribute("aria-label"),
    "coverage progress label",
  )

  await screenshot(page, "findings.png")
  const focusLink = report.locator('a[href*="focus="]').first()

  await expect(focusLink).not.toContainText("_")
  const focus = defined(
    new URL(
      defined(await focusLink.getAttribute("href"), "focus link href"),
      page.url(),
    ).searchParams.get("focus"),
    "new URL(defined((await focusLink.getAttr search param focus",
  )

  await focusLink.click()
  await expect(page).toHaveURL(/focus=/)
  await expect(page.getByTestId("flow-side")).toHaveAttribute("data-step", focus)
  await page.goto(`/graphs/${GRAPH}/draft?focus=confirm_restart`)
  await expect(page.getByTestId("flow-side")).toHaveAttribute("data-step", "confirm_restart")
  await display(page, "Coverage", true)
  const uncovered = page.locator("path.line.coverage-uncovered.coverage-dashed.coverage-red")

  if (REAL) await expect(uncovered.first()).toBeAttached()
  else await expect(uncovered.first()).toBeInViewport()

  expect(await uncovered.first().evaluate((el) => getComputedStyle(el).strokeDasharray)).not.toBe(
    "none",
  )
  await expect(page.locator("path.line.coverage-covered.coverage-solid").first()).toBeAttached()
  await expect(page.getByRole("progressbar", { name: coverageLabel })).toBeVisible()
  await screenshot(page, "coverage-overlay.png")
  await display(page, "Coverage", false)
  await expect(uncovered).toHaveCount(0)

  await page.goto(`/graphs/${GRAPH}/draft/scenarios`)
  const customers = page.getByRole("region", { name: "Test customers", exact: true })

  await customers.getByLabel("What customer do you need?").fill("One instance that runs too hot")
  await customers.getByRole("button", { name: "Describe customer", exact: true }).click()
  await expect(customers.getByRole("alert")).toContainText(
    "Describing a customer needs the model; set GOOGLE_API_KEY on the engine",
  )
  await customers.getByRole("button", { name: "New test customer", exact: true }).click()
  const form = customers.getByRole("form", { name: "New test customer", exact: true })
  const fixtureId = `e2e_manual_${Date.now()}`

  await form.getByLabel("Customer id", { exact: true }).fill(fixtureId)
  await form
    .getByLabel("Customer data", { exact: true })
    .fill(JSON.stringify({ description: "Browser test customer" }))
  const created = page.waitForResponse(
    (response) => response.url().endsWith("/fixtures") && response.request().method() === "POST",
  )

  await form.getByRole("button", { name: "Save customer", exact: true }).click()
  const createdResponse = await created

  expect(createdResponse.status()).toBe(201)
  const createdFixture = objectAt(await readJsonBody(createdResponse), "fixture")
  const fixture = {
    id: textAt(createdFixture.id, "fixture.id"),
    revision: numberAt(createdFixture.revision, "fixture.revision"),
  }

  if (REAL) createdFixtures.push(fixture)

  await expect(form).toHaveCount(0)
  await expect(customers).toContainText(fixtureId)
  await screenshot(page, "test-customers.png")
  await page.reload()
  await expect(customers).toContainText(fixtureId)
  await expect(suggested.getByTestId("check-run")).toContainText(
    "Exploration run (doesn't affect publishing)",
  )
  await page.goto(`/graphs/${GRAPH}/draft/publish`)

  if (!REAL) {
    await expect(page.getByText(/60% of ways covered/)).toBeVisible()
    await expect(page.getByText(/2 open findings in the latest exploration run/)).toBeVisible()
  } else await expect(page.getByText(/For information only:/)).toBeVisible()

  await expect(page.getByTestId("gate-tests")).not.toContainText("passed")
  await screenshot(page, "publish-info.png")
  expect(errors).toEqual([])
})
