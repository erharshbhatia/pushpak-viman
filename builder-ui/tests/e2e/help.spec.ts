/**
 * The in-app help: the Guide page (header link, table of contents, search, deep
 * links), and the "?" of a Settings panel field and of a node editor (type, field, edge)
 * opening the matching entry in the help drawer, then "Open in Guide" landing on the same
 * anchor in a new tab. Needs the throwaway backend (scripts/dev-backend.sh).
 */
import { expect, test, type Page } from "@playwright/test"

import { discardDraft, freshDraft } from "./support/backend"
import { focusNode } from "./support/canvasHook"
import { openAdvanced } from "./support/settingsNav"

const GRAPH = "restart_instance"

test.afterAll(() => discardDraft(GRAPH))

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

/** "Open in Guide" from the drawer: a new tab on `/help/<topic>#<anchor>` with that entry marked. */
async function openInGuide(page: Page, topic: string, anchor: string): Promise<Page> {
  const [guide] = await Promise.all([
    page.context().waitForEvent("page"),
    page.getByTestId("help-open-guide").click(),
  ])

  await guide.waitForLoadState()
  expect(new URL(guide.url()).pathname).toBe(`/help/${topic}`)
  expect(decodeURIComponent(new URL(guide.url()).hash)).toBe(`#${anchor}`)
  const target = guide.getByTestId("help-target")

  await expect(target).toBeVisible()
  await expect(target).toHaveAttribute("id", anchor)
  await expect(target).toBeInViewport()

  return guide
}

test("the Guide: header link, contents, search, deep link", async ({ page }) => {
  const errors = collectErrors(page)

  await page.goto("/")
  await page.getByTestId("shell-guide").click()
  await expect(page).toHaveURL(/\/help$/)
  await expect(page.getByTestId("help-index")).toBeVisible()
  // Resting on the sidebar rail opens it over the page for a look; move off it before reading on.
  await page.mouse.move(800, 500)
  await expect(page.locator('[data-slot="sidebar"]')).toHaveAttribute("data-state", "collapsed")

  // The contents list every card of the catalog by its name; one opens its
  // topic with live edge labels.
  const contents = page.getByRole("complementary", { name: "Guide contents" })

  await contents.getByRole("link", { name: "Wait for an event", exact: true }).click()
  await expect(page).toHaveURL(/\/help\/node-wait-event$/)
  await expect(page.getByTestId("help-live-edges")).toContainText("timeout")
  await expect(page.getByTestId("help-live-edges")).toContainText("turn")

  // Search finds an entry by its words and opens it at its anchor.
  await page.getByLabel("Search the guide").fill("freshness stale")
  const hits = page.getByTestId("help-hit")

  await expect(hits.first()).toBeVisible()
  await page
    .getByTestId("help-results")
    .getByRole("link", { name: "Freshness and UNKNOWN" })
    .click()
  await expect(page).toHaveURL(/\/help\/concepts#freshness$/)
  await expect(page.getByTestId("help-target")).toHaveAttribute("id", "freshness")

  // A validation code, and the live catalogs (functions, filters) render.
  await page.goto("/help/validation#V010")
  await expect(page.getByTestId("help-target")).toContainText("UNKNOWN is handled")
  await page.goto("/help/cel#functions")
  await expect(page.getByTestId("help-functions")).toContainText("pct_change")
  await page.goto("/help/templates#filters")
  await expect(page.getByTestId("help-filters")).toContainText("mask")
  expect(errors).toEqual([])
})

test('a "?" in Settings and in a node editor opens the right entry', async ({ page }) => {
  const errors = collectErrors(page)

  await freshDraft(GRAPH)

  // Settings → Context → "?" on the Source column.
  await page.goto(`/graphs/${GRAPH}/draft/settings`)
  await openAdvanced(page, "Context")
  await page.getByTestId("help-context-source").click()
  const drawer = page.getByTestId("help-drawer")

  await expect(drawer).toBeVisible()
  const title = page.getByTestId("help-drawer-title")

  await expect(title).toHaveAttribute("data-topic", "section-context")
  await expect(title).toHaveAttribute("data-anchor", "source")
  // Field text from the engine schema (FactSource's description) next to the guide's.
  await expect(drawer.getByTestId("help-schema")).toContainText("ENTERPRISE")
  const guide = await openInGuide(page, "section-context", "source")

  await guide.close()
  // The panel's own "?" opens the section topic; Esc closes the drawer.
  await page.getByTestId("advanced-context").getByTestId("help-panel").click()
  await expect(title).toHaveAttribute("data-topic", "section-context")
  await expect(title).toHaveAttribute("data-anchor", "")
  await expect(title).toBeFocused()
  await page.keyboard.press("Escape")
  await expect(drawer).toBeHidden()
  await expect(page.getByTestId("advanced-context").getByTestId("help-panel")).toBeFocused()

  // Canvas → the ACT node: the type's "?", a field's "?", an edge's "?".
  await page.getByRole("link", { name: "Canvas", exact: true }).click()
  await expect(page.getByTestId("canvas-status")).toContainText("61 steps")
  await focusNode(page, "send_restart")
  await expect(page.getByTestId("node-panel")).toHaveAttribute("data-node-id", "send_restart")
  await page.getByTestId("help-node-type").click()
  await expect(title).toHaveAttribute("data-topic", "node-act")
  await page.getByTestId("help-field-idempotency_key").click()
  await expect(title).toHaveAttribute("data-anchor", "idempotency_key")
  await expect(drawer).toContainText("never writes twice")
  await page.getByTestId("help-edge-confirmed").click()
  await expect(title).toHaveAttribute("data-anchor", "edge.confirmed")
  // A common field (under More options) goes to the node anatomy topic.
  await page.getByTestId("more-options").evaluate((d) => {
    if (!(d instanceof HTMLDetailsElement)) throw new Error("more options is not a details")

    d.open = true
  })
  await page.getByTestId("help-field-timeout").click()
  await expect(title).toHaveAttribute("data-topic", "nodes")
  await page.getByTestId("help-field-idempotency_key").click()
  const nodeGuide = await openInGuide(page, "node-act", "idempotency_key")

  await expect(nodeGuide.getByTestId("help-target").getByTestId("help-schema")).toBeVisible()
  await nodeGuide.close()

  // The draft was not left: the editor is still open with nothing to save.
  await page.getByRole("button", { name: "Close help" }).click()
  await expect(page.getByTestId("node-panel")).toHaveAttribute("data-node-id", "send_restart")
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  expect(errors).toEqual([])
})
