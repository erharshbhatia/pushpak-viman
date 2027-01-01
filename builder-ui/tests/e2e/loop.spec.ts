/**
 * The "try → test → go live" loop in plain words, end to end, on a small restart
 * workflow (find the customer, look up, restart, wait for the update, finish):
 *
 * 1. Try it: a test chat of the draft with a described customer (never a key or fixture id).
 * 2. Simulate the update the chat waits for, without typing a key; the chat ends with "Finished".
 * 3. Save as test: one click; the Tests tab opens with the new test.
 * 4. Run it: PASSED.
 * 5. Break the workflow: the report says in a sentence what went wrong, with the conversation.
 * 6. Go live with the checklist, a change note and a confirmation (nothing is pre-ticked).
 * 7. Undo go-live: the version live before is live again.
 *
 * Needs the throwaway backend with a check worker, RE_BUILDER__PREVIEW_WORLDS (the
 * workflow starts from its menu button, so neither the chat nor the test asks an AI).
 */
import { expect, test, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { objectAt, objectsAt, readJsonBody, textAt } from "../unit/support/json"
import { API, checkToEnd, graphs, retire } from "./support/backend"
import { customerOptionLabel, objectIn, previewIdsAt } from "./support/builder-readers"
import { optionTexts, pickOption } from "./support/select"
import { call, callDraft, draftOf, type Draft, type Json } from "./support/throwaway"

const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }
const STAMP = Date.now().toString(36)
// One graph across runs: each run adds a version and retires it again, so only one version of
// it is ever live and no two live workflows claim the same opening words.
const GRAPH = "e2e_loop_restart"
const INTENT = "E2E_LOOP_RESTART"
const FIXTURE = "healthy"
const OPENING = "run the loop test restart"
const MENU_LABEL = "Loop test restart"
const START = `re1c:intent:${INTENT}`

const T = (text: string) => ({ mode: "TEMPLATE", text: { en: { default: text } } })

function spec(version: number, description: string): Json {
  return {
    graph: {
      id: GRAPH,
      version,
      kind: "ROOT",
      title: "Restart a stuck instance (loop test)",
      description,
      connectors: ["gpucloud"],
    },
    intents: [
      {
        id: INTENT,
        description: "Customer wants the loop test's own restart of a stuck training node",
        examples: {
          en: [
            "run the loop test restart",
            "loop test: restart my training node",
            "loop test restart please",
            "start the loop test restart",
          ],
        },
        // In the menu, so the chat and the tests start it with a tap: no AI reads the phrase.
        buttons: ["menu.loop_restart"],
        menu_label: { en: MENU_LABEL },
      },
    ],
    params: { update_wait: "2h" },
    context: {
      account: { type: "gpucloud.Account", source: "ENTERPRISE" },
      instances: { type: "list<gpucloud.Instance>", source: "ENTERPRISE" },
      operation: { type: "gpucloud.InstanceOperation", source: "ENTERPRISE" },
      latest: { type: "gpucloud.InstanceOperationEvent", source: "ENTERPRISE" },
    },
    entry: "find_customer",
    defaults: { prompt_ttl: "24h", on_prompt_expired: "done_failed" },
    nodes: {
      find_customer: {
        type: "SUBGRAPH",
        graph: "find_account@1",
        input: { purpose: "'RESTART'" },
        save_as: "ctx",
        edges: { FOUND: "load_instances", NOT_FOUND: "done_failed" },
      },
      load_instances: {
        type: "FETCH",
        calls: {
          instances: {
            tool: "instances.list",
            input: { account_id: "ctx.account.account_id" },
            save_as: "ctx.instances",
          },
        },
        edges: { next: "restart", error: "done_failed" },
      },
      restart: {
        type: "ACT",
        tool: "instances.restart",
        input: {
          account_id: "ctx.account.account_id",
          instance_id: "ctx.instances[0].instance_id",
          reason: "'Restart asked for in chat'",
        },
        idempotency_key: "ctx.account.account_id + ':RESTART:' + traversal.id",
        correlate: { source: "instance_operation", key: "result.operation_id" },
        save_as: "ctx.operation",
        edges: { confirmed: "tell_started", failed: "done_failed", unknown: "done_failed" },
      },
      tell_started: { type: "RESPOND", message: "started", edges: { next: "wait_update" } },
      wait_update: {
        type: "WAIT_EVENT",
        source: "instance_operation",
        key: "ctx.operation.operation_id",
        timeout: "params.update_wait",
        save_as: "ctx.latest",
        edges: { next: "route_update", timeout: "done_failed" },
      },
      route_update: {
        type: "BRANCH",
        switch: "ctx.latest.status",
        edges: { SUCCEEDED: "tell_back", default: "tell_failed" },
      },
      tell_failed: { type: "RESPOND", message: "failed", edges: { next: "done_failed" } },
      tell_back: { type: "RESPOND", message: "back", edges: { next: "done_restarted" } },
      done_restarted: { type: "COMPLETE", outcome: "RESTARTED" },
      done_failed: { type: "COMPLETE", outcome: "NOT_RESTARTED" },
    },
    responses: {
      started: T("The restart has begun. Operation number {{ ctx.operation.operation_id }}."),
      failed: T("Operation {{ ctx.operation.operation_id }} did not finish."),
      back: T("Good news: operation {{ ctx.operation.operation_id }} is done."),
    },
  }
}

/** The scenario the first version goes live with (written here; the loop's own test is recorded). */
const SEED_TEST: Json = {
  id: "seed",
  title: "Restart sent",
  fixture: FIXTURE,
  contact: { channel: "WEB", mobile: "5550100001" },
  script: [
    { user: { button: START } },
    { user: { button: "yes" } },
    { expect: { status: "WAITING_EVENT" } },
  ],
}

async function save(draft: Draft, patch: Partial<Draft>): Promise<Draft> {
  const body = { spec: draft.spec, layout: draft.layout, scenarios: draft.scenarios, ...patch }

  return callDraft("PUT", `/drafts/${GRAPH}`, body, { "If-Match": `"${draft.revision}"` })
}

async function endAllPreviews(): Promise<void> {
  for (const previewId of previewIdsAt(await call("GET", "/previews")))
    await fetch(`${API}/previews/${previewId}`, { method: "DELETE", headers: WRITE })
}

/**
 * A live first version (made once), and a fresh draft from the live version with no tests (the
 * loop records its own). Returns the live version and the version the draft will become.
 */
async function setUp(): Promise<{ live: number; next: number }> {
  if (!(await graphs()).some((g) => g.graph_id === GRAPH)) {
    const created = await callDraft("POST", "/drafts", {
      graph_id: GRAPH,
      kind: "ROOT",
      from_version: null,
    })
    const first = await save(created, { spec: spec(1, "first version"), scenarios: [SEED_TEST] })

    expect((await checkToEnd(GRAPH)).status).toBe("PASSED")
    await call("POST", `/drafts/${GRAPH}/publish`, { revision: first.revision, activate: true })
  }

  await fetch(`${API}/drafts/${GRAPH}`, { method: "DELETE", headers: WRITE })
  const live = defined(
    defined(
      (await graphs()).find((g) => g.graph_id === GRAPH),
      `graph ${GRAPH}`,
    ).active,
    `active version of ${GRAPH}`,
  )
  const draft = await callDraft("POST", "/drafts", {
    graph_id: GRAPH,
    kind: "ROOT",
    from_version: live,
  })
  // Publishing numbers the version after the newest stored one.
  const next =
    Math.max(
      ...defined(
        (await graphs()).find((g) => g.graph_id === GRAPH),
        `graph ${GRAPH}`,
      ).versions.map((v) => v.version),
    ) + 1

  await save(draft, { spec: spec(next, `run ${STAMP}`), scenarios: [] })

  return { live, next }
}

async function customerOption(): Promise<string> {
  return customerOptionLabel(await call("GET", "/previews/options"), FIXTURE)
}

async function runTests(page: Page, status: "PASSED" | "FAILED"): Promise<void> {
  await page.getByTestId("run-tests").click()
  await expect(page.getByTestId("check-run")).toHaveAttribute("data-status", status, {
    timeout: 150_000,
  })
}

test.beforeEach(endAllPreviews)
test.afterEach(endAllPreviews)

test("try → save as test → run → break → go live → undo, all in plain words", async ({ page }) => {
  test.setTimeout(600_000)
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))
  const { live, next } = await setUp()
  const label = await customerOption()

  // 1. Try it with a described customer: no key, no fixture id on the screen.
  await page.goto(`/chat?target=draft&graph=${GRAPH}`)
  const picker = page.getByLabel("Test customer")

  await pickOption(picker, { label })
  // Customers are names and situations, never fixture ids (a one-word id such as "healthy" is
  // also a plain word, so it must only not stand alone).
  const customers = await optionTexts(picker)
  const options = objectAt(await call("GET", "/previews/options"), "options")
  const ids = objectsAt(options.fixtures, "options.fixtures").map((f) => textAt(f.id, "fixture.id"))

  for (const id of ids) {
    expect(customers).not.toContain(id)

    if (id.includes("_")) expect(customers.join(" | ")).not.toContain(id)
  }

  expect(customers.filter((text) => /^\d{10}/.test(text))).toEqual([])
  expect((await optionTexts(page.getByLabel("Customer opens with"))).join(" | ")).toContain(OPENING)
  await page.getByRole("button", { name: "Start the test chat" }).click()
  await expect(page.getByTestId("preview-bar")).toContainText("Test chat")
  await expect(page.getByTestId("preview-customer")).toContainText(label)
  await expect(page.getByTestId("chat-out").last()).toContainText("Are you writing about", {
    timeout: 60_000,
  })
  await expect(page.getByTestId("chat-status")).toContainText("Waiting for the customer")
  await page.getByTestId("chat-out").last().getByRole("button", { name: "Yes" }).click()
  await expect(page.getByTestId("chat-messages")).toContainText("Operation number")

  // 2. The controls follow the wait: simulate the update without a key.
  await expect(page.getByTestId("chat-status")).toContainText("Waiting for a system update (")
  const simulate = page.getByTestId("simulate-waiting")

  await expect(simulate).toContainText("Send a system update (")
  await expect(page.getByLabel("Event key")).toHaveCount(0)
  await expect(simulate.getByRole("button", { name: "Failed", exact: true })).toBeVisible()
  await simulate.getByRole("button", { name: "Finished", exact: true }).click()
  await expect(page.getByTestId("chat-end")).toContainText("Finished: Restarted")
  // Engine internals stay folded away.
  await expect(page.getByTestId("preview-bar")).not.toContainText("@draft")
  await expect(page.getByTestId("chat-place")).not.toContainText(/[0-9a-f]{8}-[0-9a-f]{4}/)

  // 3. Save as test: one click and a name, with what it will check; the chat stays, and the link
  //    opens the test.
  await page.getByTestId("save-as-test").click()
  await expect(page.getByLabel("Test name")).toHaveValue("Restarted")
  await expect(page.getByTestId("save-as-test-plan")).toContainText("it ends ‘Restarted’")
  await page.getByRole("button", { name: "Save test" }).click()
  await page.getByTestId("save-as-test-saved").getByRole("link", { name: "Open it" }).click()
  await expect(page).toHaveURL(new RegExp(`/graphs/${GRAPH}/draft/scenarios\\?test=restarted$`))
  await expect(page.getByTestId("new-test")).toContainText("Restarted")
  const saved = (await draftOf(GRAPH)).scenarios

  expect(saved).toHaveLength(1)
  expect(saved[0]).toMatchObject({
    id: "restarted",
    fixture: FIXTURE,
    script: [
      { user: { button: START } },
      { user: { button: "yes" } },
      { event: { source: "instance_operation", status: "SUCCEEDED" } },
    ],
    assert: { outcome: "RESTARTED", tool_calls: { "instances.restart": 1 } },
  })

  // 4. Run it: it passes.
  await runTests(page, "PASSED")
  await expect(page.getByTestId("check-summary")).toContainText("1 test · all passed")

  // 5. Break the routing: the report says what went wrong, with the conversation.
  let draft = await draftOf(GRAPH)
  const broken = structuredClone<Json>(draft.spec)

  // The two endings are swapped (every node stays reachable, so it still validates).
  objectIn(broken, "nodes", "tell_back").edges = { next: "done_failed" }
  objectIn(broken, "nodes", "tell_failed").edges = { next: "done_restarted" }
  draft = await save(draft, { spec: broken })
  await page.reload()
  await runTests(page, "FAILED")
  const result = page.getByTestId("scenario-result")

  await expect(result).toContainText("The result did not match the test")
  await expect(
    result.getByRole("row", { name: "Outcome Restarted Not restarted", exact: true }),
  ).toBeVisible()
  const happened = result.locator("details").filter({ hasText: "What happened" })

  await happened.locator(":scope > summary").click()
  await expect(happened).toContainText("Customer taps")
  // The engine's own failure line stays in the folded raw detail.
  await expect(result).not.toContainText("expected RESTARTED", { useInnerText: true })

  // Fix it again and pass.
  const fixed = structuredClone<Json>(draft.spec)

  objectIn(fixed, "nodes", "tell_back").edges = { next: "done_restarted" }
  objectIn(fixed, "nodes", "tell_failed").edges = { next: "done_failed" }
  await save(draft, { spec: fixed })
  await page.reload()
  await runTests(page, "PASSED")

  // 6. Go live: a plain checklist, a note, a confirmation; no environment, nothing pre-ticked.
  await page.getByRole("link", { name: "Go live", exact: true }).click()
  const gate = page.getByTestId("publish-gate")

  await expect(gate.getByTestId("gate-tests")).toContainText("Works in tests: 1 test pass")
  await expect(gate.getByTestId("gate-problems")).toContainText("No problems found")
  await expect(page.getByLabel("target environment")).toHaveCount(0)
  await expect(page.getByRole("checkbox")).toHaveCount(0)
  await expect(page.getByTestId("go-live")).toBeDisabled()
  await page.getByLabel("What changed").fill("Second version from the loop test")
  await page.getByTestId("go-live").click()
  await expect(page.getByTestId("go-live-confirm")).toContainText(OPENING)
  await page.getByTestId("go-live-confirm-yes").click()
  await expect(page).toHaveURL(new RegExp(`/graphs/${GRAPH}$`))
  await expect(page.getByTestId("publish-result")).toContainText(`is live (version ${next})`)
  await expect(page.getByTestId(`version-row-${next}`)).toContainText("Live")
  await expect(page.getByTestId(`version-row-${next}`)).toContainText(
    "Second version from the loop test",
  )
  // The engine stores the note with the version (no browser fallback).
  const stored = objectAt(
    await readJsonBody(await fetch(`${API}/graphs/${GRAPH}/versions/${next}`)),
    "version",
  )

  expect(stored.note).toBe("Second version from the loop test")
  await expect(page.getByTestId("draft-status")).toHaveCount(0)
  expect((await graphs()).find((g) => g.graph_id === GRAPH)?.active).toBe(next)

  // 7. Undo go-live, confirmed: the version live before is live again.
  await page.getByTestId(`version-row-${next}`).getByTestId("undo-go-live").click()
  await expect(page.getByTestId("activate-confirm")).toContainText(
    `make version ${live} live again`,
  )
  await page.getByTestId("activate-confirm-yes").click()
  await expect(page.getByTestId("activate-result")).toContainText(
    `Version ${live} is live (it was version ${next})`,
  )
  await expect(page.getByTestId(`version-row-${live}`)).toContainText("Live")
  expect((await graphs()).find((g) => g.graph_id === GRAPH)?.active).toBe(live)

  // 8. Take offline, confirmed: nothing is live; making the version live brings it back.
  await page.getByTestId(`version-row-${live}`).getByTestId("take-offline").click()
  await expect(page.getByTestId("offline-dialog")).toContainText(
    "Customers will no longer be offered this workflow",
  )
  await page.getByTestId("offline-confirm-yes").click()
  await expect(page.getByTestId("offline-result")).toContainText("is offline")
  await expect(page.getByTestId("offline-note")).toBeVisible()
  expect((await graphs()).find((g) => g.graph_id === GRAPH)?.active).toBeNull()
  await page
    .getByTestId(`version-row-${live}`)
    .getByRole("button", { name: /Go back to version|Make live/ })
    .click()
  await page.getByTestId("activate-confirm-yes").click()
  await expect(page.getByTestId(`version-row-${live}`)).toHaveAttribute("data-group", "live")
  expect((await graphs()).find((g) => g.graph_id === GRAPH)?.active).toBe(live)
  // Leave one live version behind: the next run goes live and undoes again.
  await retire(GRAPH, next)
  expect(errors).toEqual([])
})
