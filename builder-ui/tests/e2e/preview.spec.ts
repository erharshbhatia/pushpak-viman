/**
 * Preview sessions in the builder: chat with any version or the draft
 * in its own world on mock systems, without activating anything.
 *
 * 1. An inactive version (emergency, published here without activation) from its version page:
 *    the preview starts at once; "menu" and a menu tap (Layer 1, no model) reach it; the trace
 *    names the version and the traversal drawer's visit opens its node focused on the canvas; the
 *    active pointer never moves.
 * 2. The draft from the chat page: start intent, button taps, the changed text, a mock restart
 *    event, a clock move, the traversal drawer (mock tool calls), then a save elsewhere: the stale
 *    banner and a restart on the new revision; the trace's link opens the asking node inside the
 *    subgraph the draft pins.
 * 3. The draft editor's chat action previews the saved revision ("Save and chat" saves edits first).
 * 4. A subgraph version through the harness root, with typed inputs.
 *
 * Needs the throwaway backend (scripts/dev-backend.sh) with RE_BUILDER__PREVIEW_WORLDS=
 * simulator.preview:create, RE_BUILDER__SCENARIO_CHECKER and GOOGLE_API_KEY (a preview needs the
 * binding agent configured; these turns are buttons and shortcuts, so no model call is made).
 * Every test ends the previews it leaves open (the engine allows 4 at once).
 */
import { expect, test, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { numberAt, objectAt, readJsonBody } from "../unit/support/json"
import {
  API,
  checkToEnd,
  discardDraft,
  EMERGENCY_TEST,
  freshDraft,
  getDraft,
  graphs,
  retire,
  saveDraft,
} from "./support/backend"
import { graphTitle, previewIdsAt } from "./support/builder-readers"
import { optionTexts, pickOption } from "./support/select"

const GRAPH = "restart_instance"
const SUBGRAPH = "find_account"
/** The graph published here as an inactive version. */
const INACTIVE = "emergency"
const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }

async function endAllPreviews(): Promise<void> {
  const response = await fetch(`${API}/previews`)

  if (!response.ok) throw new Error(`list previews: HTTP ${response.status}`)

  for (const previewId of previewIdsAt(await readJsonBody(response)))
    await fetch(`${API}/previews/${previewId}`, {
      method: "DELETE",
      headers: { "X-Builder-Client": "e2e" },
    })
}

/**
 * Publish the next version of `emergency` without activating it. Its one test needs no model,
 * so the check passes without Gemini (as in publish.spec).
 */
async function publishInactive(): Promise<number> {
  const created = await freshDraft(INACTIVE)
  const header = {
    ...objectAt(created.spec.graph, "spec.graph"),
    description: `e2e preview ${Date.now()}`,
  }
  const draft = await saveDraft(INACTIVE, created, {
    spec: { ...created.spec, graph: header },
    scenarios: [EMERGENCY_TEST],
  })

  expect((await checkToEnd(INACTIVE)).status).toBe("PASSED")
  const response = await fetch(`${API}/drafts/${INACTIVE}/publish`, {
    method: "POST",
    headers: WRITE,
    body: JSON.stringify({ revision: draft.revision, activate: false }),
  })

  if (!response.ok) throw new Error(`publish: HTTP ${response.status} ${await response.text()}`)

  return numberAt(objectAt(await readJsonBody(response), "published").version, "published.version")
}

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

/** Tap a choice of the newest reply that offers it. */
async function tap(page: Page, label: string | RegExp): Promise<void> {
  await page.getByTestId("chat-out").getByRole("button", { name: label }).last().click()
}

test.beforeEach(endAllPreviews)
test.afterEach(endAllPreviews)
test.afterAll(async () => {
  await discardDraft(GRAPH)
  await discardDraft(INACTIVE)
})

test("an inactive version: Chat with this, a menu tap, a visit opens its node focused; nothing activated", async ({
  page,
}) => {
  test.setTimeout(150_000)
  const errors = collectErrors(page)
  const version = await publishInactive()
  const before = defined(
    (await graphs()).find((g) => g.graph_id === INACTIVE),
    `graph ${INACTIVE}`,
  )

  expect(before.active).not.toBe(version)
  const title = await graphTitle(INACTIVE)

  await page.goto(`/graphs/${INACTIVE}/v/${version}`)
  await page
    .getByTestId("version-facts")
    .getByRole("link", { name: "Try this version in a test chat" })
    .click()
  await expect(page).toHaveURL(
    new RegExp(`target=version&graph=${INACTIVE}&version=${version}&preview=`),
  )
  await expect(page.getByTestId("preview-bar")).toContainText("nothing reaches real customers")
  await expect(page.getByTestId("preview-installed-as")).toHaveText(`${INACTIVE}@${version}`)
  await expect(page.getByTestId("chat-out").first()).toBeVisible()

  // The chat starts with this graph's menu choice, tapped (Layer 1 only: no model).
  await expect(page.getByTestId("chat-messages")).toContainText(
    new RegExp(`Starts ‘${title.replace("-", "[- ]")}’ from the menu`),
  )

  // The trace names the exact version; the traversal drawer's visits open a node, focused.
  await expect(page.getByTestId("chat-out").last()).toContainText("Which hall and rack")
  await expect(page.getByTestId("trace-graph-link").first()).toHaveAttribute(
    "href",
    new RegExp(`/graphs/${INACTIVE}/v/${version}`),
  )
  await page.getByTestId("trace-open-traversal").first().click()
  const steps = page.getByTestId("traversal-drawer").getByTestId("traversal-steps")

  await steps.locator('[data-node="ask_place"]').first().click()
  await expect(page).toHaveURL(new RegExp(`/graphs/${INACTIVE}/v/${version}\\?focus=ask_place$`))
  await expect(page.getByTestId("node-panel")).toContainText("ask_place")

  const after = defined(
    (await graphs()).find((g) => g.graph_id === INACTIVE),
    `graph ${INACTIVE}`,
  )

  expect(after.active).toBe(before.active)
  // Retired, it stays chatable, with a notice.
  await retire(INACTIVE, version)
  await page.goto(`/chat?target=version&graph=${INACTIVE}&version=${version}`)
  await expect(page.getByTestId("preview-retired")).toContainText("is retired")
  await page.getByRole("button", { name: "Start the test chat" }).click()
  await expect(page.getByTestId("preview-bar").getByTestId("preview-retired")).toBeVisible()
  expect(errors).toEqual([])
})

test("the draft: start intent and taps, mock event, clock, traversal, stale banner and restart", async ({
  page,
}) => {
  test.setTimeout(150_000)
  const errors = collectErrors(page)
  const marker = `What made you ask for a restart (draft ${Date.now().toString(36)})?`
  const created = await freshDraft(GRAPH)
  const responses = objectAt(created.spec.responses, "spec.responses")
  const spec = {
    ...created.spec,
    responses: {
      ...responses,
      ask_cause: {
        ...objectAt(responses.ask_cause, "responses.ask_cause"),
        text: { en: { default: marker } },
      },
    },
  }
  const saved = await saveDraft(GRAPH, created, { spec })
  const activeBefore = defined(
    (await graphs()).find((g) => g.graph_id === GRAPH),
    `graph ${GRAPH}`,
  ).active

  await page.goto(`/chat?target=draft&graph=${GRAPH}`)
  await expect(page.getByTestId("preview-revision")).toContainText("Uses your latest saved changes")
  await expect(page.getByTestId("preview-revision")).toHaveAttribute(
    "title",
    `revision ${saved.revision}`,
  )
  await pickOption(page.getByLabel("Customer opens with"), "RESTART_INSTANCE")
  await page.getByRole("button", { name: "Start the test chat" }).click()
  await expect(page.getByTestId("preview-bar")).toContainText(
    `the draft of ${GRAPH} (revision ${saved.revision})`,
  )
  await expect(page.getByTestId("chat-out").last()).toContainText("Are you writing about")

  await tap(page, "Yes")
  await expect(page.getByTestId("chat-out").last()).toContainText("Restart it now?")
  await tap(page, "Yes")
  await expect(page.getByTestId("chat-out").last()).toContainText(marker)
  await tap(page, "It is slow")
  await expect(page.getByTestId("chat-messages")).toContainText("has begun")
  await expect(page.getByTestId("preview-turns-left")).not.toHaveText("200")

  // The trace links to the draft revision.
  await expect(page.getByTestId("trace-details").first()).toContainText(
    `${GRAPH}@draft:${saved.revision}`,
  )

  // The chat waits for the restart: the update is one plain button, no key; then a clock jump.
  await expect(page.getByTestId("chat-status")).toContainText("Waiting for a system update (")
  await page
    .getByTestId("simulate-waiting")
    .getByRole("button", { name: "Finished", exact: true })
    .click()
  await expect(page.getByTestId("chat-messages")).toContainText("is back")
  const clock = (await page.getByTestId("preview-clock").textContent()) ?? ""

  await page.getByRole("button", { name: "1 hour" }).click()
  await expect(page.getByTestId("preview-control-done")).toContainText("1 hour passed")
  await expect(page.getByTestId("preview-clock")).not.toHaveText(clock)

  // The traversal drawer: visits and mock tool calls.
  await page.getByTestId("trace-open-traversal").first().click()
  const drawer = page.getByTestId("traversal-drawer")

  await expect(drawer.getByTestId("traversal-steps")).toBeVisible()
  await expect(drawer.getByTestId("traversal-systems")).toContainText("test system")

  // Saved elsewhere: the preview keeps its copy and offers a restart on the new revision.
  const latest = await saveDraft(GRAPH, saved, {})
  const stale = page.getByTestId("preview-stale")

  await expect(stale).toContainText("Your draft changed —")
  await expect(
    stale.getByRole("button", { name: "Replay this chat on the new version" }),
  ).toBeVisible()
  await stale.getByRole("button", { name: "Start over on the new version" }).click()
  await expect(page.getByTestId("preview-bar")).toContainText(`(revision ${latest.revision})`)
  await expect(page.getByTestId("preview-stale")).toHaveCount(0)
  await expect(page.getByTestId("chat-out").last()).toContainText("Are you writing about")

  // The asking node lives in the subgraph the draft pins: the link opens it there, focused.
  const asking = page
    .getByTestId("trace-graph-link")
    .and(page.locator('[data-node="confirm_account"]'))
    .last()

  await expect(asking).toContainText("Open ‘Confirm account’ (inside")
  await asking.click()
  await expect(page).toHaveURL(new RegExp(`/graphs/${SUBGRAPH}/v/1\\?focus=confirm_account$`))
  await expect(page.getByTestId("node-panel")).toContainText("confirm_account")

  expect(
    defined(
      (await graphs()).find((g) => g.graph_id === GRAPH),
      `graph ${GRAPH}`,
    ).active,
  ).toBe(activeBefore)
  expect(errors).toEqual([])
})

test("the draft editor’s chat action previews the saved revision (Save and chat when there are edits)", async ({
  page,
}) => {
  const errors = collectErrors(page)
  const draft = await freshDraft(GRAPH)

  await page.goto(`/graphs/${GRAPH}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText("step")
  // A draft without stored positions may be laid out on open, which leaves unsaved changes:
  // then the action saves first, and the preview runs the new revision.
  await page.getByTestId("draft-chat").click()
  await expect(page).toHaveURL(new RegExp(`/chat\\?target=draft&graph=${GRAPH}&preview=`))
  const saved = (await getDraft(GRAPH)).revision

  expect([draft.revision, draft.revision + 1]).toContain(saved)
  await expect(page.getByTestId("preview-bar")).toContainText(`(revision ${saved})`)
  await expect(page.getByTestId("chat-out").first()).toBeVisible()
  expect(errors).toEqual([])
})

test("a subgraph version through the harness root, with typed inputs", async ({ page }) => {
  const errors = collectErrors(page)

  await page.goto(`/chat?target=version&graph=${SUBGRAPH}&version=1`)
  const inputs = page.getByTestId("preview-inputs")

  await expect(inputs).toContainText("purpose")
  await expect(page.getByLabel("Via caller")).toContainText("the harness root")
  expect((await optionTexts(page.getByLabel("Via caller"))).join(" | ")).toContain(`${GRAPH}@1`)
  await page.getByLabel("Input purpose").fill("RESTART")
  await page.getByRole("button", { name: "Start the test chat" }).click()
  await expect(page.getByTestId("preview-bar")).toContainText("preview_harness@1")
  await expect(page.getByTestId("chat-out").last()).toContainText("Are you writing about")
  // The harness is world-only: the asking node links to the subgraph version itself.
  await expect(
    page.getByTestId("trace-graph-link").and(page.locator('[data-node="confirm_account"]')).first(),
  ).toHaveAttribute("href", `/graphs/${SUBGRAPH}/v/1?focus=confirm_account`)
  await tap(page, "Yes")
  await expect(page.getByTestId("chat-messages")).toContainText(
    `Preview: ${SUBGRAPH}@1 finished with outcome FOUND`,
  )

  // Leaving the page keeps the preview: the setup offers to resume it.
  await page.goto("/")
  await page.goto(`/chat?target=version&graph=${SUBGRAPH}&version=1`)
  const open = page.getByTestId("preview-open-item").and(page.locator(`[title="${SUBGRAPH}@1"]`))

  await expect(open).toHaveCount(1)
  await open.getByRole("button", { name: "Continue" }).click()
  await expect(page).toHaveURL(/preview=/)
  await expect(page.getByTestId("chat-messages")).toContainText("finished with outcome FOUND")
  expect(errors).toEqual([])
})
