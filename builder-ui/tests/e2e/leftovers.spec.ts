/**
 * The last engine words and codes, against the throwaway backend
 * (scripts/dev-backend.sh with RE_BUILDER__PREVIEW_WORLDS; E2E_ENGINE_API names it):
 *
 * 1. The test editor: a test made by hand runs where
 *    customers are; channel and number sit under Advanced with payload fields and JSON; test
 *    data and system updates are this workflow's; time passing is picked from a list; system
 *    actions are picked by title; a test is deleted from its row, after a question, at once.
 * 2. Guide card summaries in plain words.
 * 3. No test channel on Live or in a copy's channels; no intent id on hover;
 * answer buttons read as their words in Settings, never "a calculated value".
 */
import { expect, test, type Locator, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { objectAt, objectsAt, readJsonBody } from "../unit/support/json"
import { API, discardDraft, freshDraft, getDraft, saveDraft } from "./support/backend"
import { optionTexts, pickOption, selectedValue } from "./support/select"
import { openAdvanced } from "./support/settingsNav"

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

/** Adds a script entry and returns it, by position (it stays that entry when more are added). */
async function addEntry(card: Locator, kind: string): Promise<Locator> {
  const at = await card.getByTestId("script-entry").count()

  await pickOption(card.getByLabel("entry kind"), kind)
  await card.getByRole("button", { name: "Add entry" }).click()

  return card.getByTestId("script-entry").nth(at)
}

test.afterAll(async () => {
  await discardDraft("restart_instance")
  await discardDraft("emergency")
  await discardDraft("collect_feedback")
})

test("the test editor speaks plainly and deletes from the row", async ({ page }) => {
  test.setTimeout(150_000)
  const errors = collectErrors(page)
  const draft = await freshDraft("restart_instance")
  const kept = draft.scenarios.slice(0, 2)

  await saveDraft("restart_instance", draft, { scenarios: kept })
  const options = objectAt(
    await readJsonBody(await fetch(`${API}/previews/options`)),
    "preview options",
  )

  await page.goto("/graphs/restart_instance/draft/scenarios")
  await page.getByRole("button", { name: "Add a test", exact: true }).click()
  const card = page.getByTestId("scenario-card").last()
  const advanced = card.getByTestId("scenario-advanced")

  // Channel and number are folded under Advanced, and so are payload fields and JSON.
  await expect(card.getByLabel("contact channel")).toBeHidden()
  const event = await addEntry(card, "event")

  await expect(event.getByRole("group", { name: "Payload" })).toHaveCount(0)
  await expect(card.getByRole("button", { name: "Advanced: JSON" })).toHaveCount(0)
  // Only this workflow's system updates.
  const sources = await optionTexts(event.getByLabel("event source"))

  expect(sources.length).toBeGreaterThan(0)
  expect(sources.join(" | ")).not.toMatch(/maintenance/i)
  // Test data made for this workflow, not every situation the test systems know.
  const fixtures = (await optionTexts(card.getByLabel("fixture"))).length

  expect(fixtures - 1).toBeLessThan(objectsAt(options.fixtures, "options.fixtures").length)
  // Time passes: picked from a list, "Other…" for anything else.
  const wait = await addEntry(card, "advance")

  await expect(wait.getByLabel("advance by")).toHaveAttribute("aria-haspopup", "listbox")
  await expect(wait.getByLabel("advance by")).toHaveText("1 hour")
  await pickOption(wait.getByLabel("advance by"), "1d")
  // System actions by title, never the operation id.
  await card.getByRole("button", { name: "+ action" }).click()
  const action = card.getByLabel("tool operation 1", { exact: true })

  await expect(action).toHaveAttribute("aria-haspopup", "listbox")
  await expect(action).not.toContainText(".")
  await advanced.locator(":scope > summary").click()
  await expect(selectedValue(card.getByLabel("contact channel"))).toHaveValue("WEB")
  await expect(card.getByLabel("contact channel")).toHaveText("Website chat")
  await expect(event.getByRole("group", { name: "Payload" })).toBeVisible()
  await expect(card.getByRole("button", { name: "Advanced: JSON" }).first()).toBeVisible()
  await page.screenshot({ path: "test-results/leftovers-test-editor.png", fullPage: true })
  await page.getByTestId("scenarios-save").click()
  await expect(page.getByTestId("scenarios-status")).toContainText("3 tests")
  const saved = defined(
    (await getDraft("restart_instance")).scenarios.at(-1),
    "last draft restart_instance scenario",
  )

  expect(saved.contact).toMatchObject({ channel: "WEB" })
  expect(objectsAt(saved.script, "script").find((e) => "advance" in e)).toEqual({ advance: "1d" })

  // Delete from the one-line row: a question first, then saved at once.
  await page.reload()
  const row = page.getByTestId("scenario-slot").last()

  // Delete is in the row's menu ("⋯").
  await row.getByTestId("scenario-more").click()
  // The menu opens in a portal, outside the row.
  await page.getByTestId("scenario-row-delete").click()
  const confirm = page.getByTestId("delete-test-confirm")

  await expect(confirm).toContainText("Delete ‘New test’? It is removed from the saved tests now.")
  await page.screenshot({ path: "test-results/leftovers-delete-test.png" })
  await confirm.getByTestId("delete-test-yes").click()
  await expect(page.getByTestId("test-deleted")).toContainText("Deleted ‘New test’.")
  await expect(page.getByTestId("scenarios-status")).toContainText("2 tests")
  expect((await getDraft("restart_instance")).scenarios).toHaveLength(2)
  expect(errors).toEqual([])
})

test("Guide card summaries are in plain words", async ({ page }) => {
  await page.goto("/help")
  const index = page.getByTestId("help-index")

  await expect(index).toContainText("Change something in a system")
  const cards = await index
    .locator("section", { has: page.getByRole("heading", { name: "Cards" }) })
    .innerText()

  expect(cards).not.toMatch(
    /ACT protocol|\bsink\b|\bREAD\b|\bctx\b|Traverse|SLA|idempotent|subgraph|edge label/,
  )
  await page.screenshot({ path: "test-results/leftovers-guide.png", fullPage: true })
})

test("no test channel, no intent id, answer buttons in words", async ({ page }) => {
  const errors = collectErrors(page)

  await page.goto("/live")
  await expect(page.getByTestId("live-roots")).toBeVisible()
  const live = await page.locator("body").innerText()

  expect(live).not.toMatch(/\bCLI\b|Test console/)
  expect((await optionTexts(page.getByLabel("Channel"))).join(" | ")).not.toMatch(/CLI/)

  // Emergency lists the test console among its channels, as its copies do.
  await freshDraft("emergency")
  await page.goto("/graphs/emergency/draft/settings")
  await expect(page.getByTestId("channels")).toContainText("On all your channels.")
  await expect(page.getByTestId("channels")).not.toContainText("Only the ticked channels")
  await expect(page.getByTestId("intent-card").first()).not.toHaveAttribute("title", /.*/)

  // The score buttons of collect_feedback read as their words, with a pointer to the card.
  await freshDraft("collect_feedback")
  await page.goto("/graphs/collect_feedback/draft/settings")
  await openAdvanced(page, "Responses")
  const responses = page.getByTestId("advanced-responses")

  await expect(responses).toContainText(
    "Buttons: 1 - Badly · 2 · 3 · 4 · 5 - Very well. Change them on the card.",
  )
  await expect(responses).not.toContainText("a calculated value")
  expect(errors).toEqual([])
})
