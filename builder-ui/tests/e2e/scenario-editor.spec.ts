/**
 * The scenario editor without JSON.
 * 1. On restart_instance, build a scenario from the forms only: the fixture from the dropdown (the
 *    mobile follows), "menu" then a tap on the topic, a tap on yes from the buttons of
 *    find_account/confirm_account, a saved-value check and a visit count; validate, save, run
 *    the check (no model needed: buttons bind without one) and read the PASSED report.
 * 2. The no-worker hint: the check poll is mocked to stay PENDING for 25 s; the hint, the
 *    elapsed time and Cancel (which stops polling) show.
 * 3. A subgraph draft explains where its scenarios run, and offers the buttons of its nodes
 *    through the root that pins it.
 * Needs scripts/dev-backend.sh with RE_BUILDER__SCENARIO_CHECKER, RE_BUILDER__PREVIEW_WORLDS
 * and a check worker.
 */
import { expect, test, type Locator } from "@playwright/test"

import { discardDraft, freshDraft, getDraft, saveDraft } from "./support/backend"
import { optionTexts, pickOption, selectedValue } from "./support/select"

test.afterAll(async () => {
  await discardDraft("restart_instance")
  await discardDraft("emergency")
  await discardDraft("collect_feedback")
})

async function addEntry(card: Locator, kind: string): Promise<Locator> {
  await pickOption(card.getByLabel("entry kind"), kind)
  await card.getByRole("button", { name: "Add entry" }).click()

  return card.getByTestId("script-entry").last()
}

test("build a scenario with taps, saved values and visit counts, no JSON; check it", async ({
  page,
}) => {
  test.setTimeout(150_000)
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))
  // Only the new scenario: the stored ones need a model key the throwaway backend lacks.
  const draft = await freshDraft("restart_instance")

  await saveDraft("restart_instance", draft, { scenarios: [] })

  await page.goto("/graphs/restart_instance/draft/scenarios")
  await page.getByRole("button", { name: "Add a test", exact: true }).click()
  const card = page.getByTestId("scenario-card").first()

  // The id is made from the name; a developer can still set it.
  await card.getByTestId("scenario-advanced").locator(":scope > summary").click()
  await card.getByLabel("scenario id").fill("E2E1")
  await card.getByLabel("scenario title").fill("Menu, topic tap, confirm the account by button")

  // Fixture from the preview options; the mobile follows it.
  await pickOption(card.getByLabel("fixture"), "healthy")
  await expect(selectedValue(card.getByLabel("contact mobile"))).toHaveValue("5550100001")
  // A test made by hand starts where customers are, not in the test console.
  await expect(selectedValue(card.getByLabel("contact channel"))).toHaveValue("WEB")
  expect(await optionTexts(card.getByLabel("contact channel"))).not.toContain("Test console")

  // A new test opens with the workflow's first example phrase, never a failing seed.
  const entries = card.getByTestId("script-entry")

  await expect(entries).toHaveCount(1)
  await expect(entries.nth(0).getByLabel("user says")).toHaveValue("restart my instance")
  await entries.nth(0).getByLabel("user says").fill("menu")
  const topic = await addEntry(card, "user")

  await topic.getByLabel("customer taps").check()
  await expect(topic.getByTestId("tap-position")).toContainText("in the menu")
  await topic.getByLabel("user taps").fill("RESTART_INSTANCE")

  const atConfirm = await addEntry(card, "expect")

  // The step by name, from a list (no frame paths to type).
  await pickOption(atConfirm.getByLabel("expect cursor"), "find_account/confirm_account")
  await expect(atConfirm.getByTestId("unknown-cursor")).toHaveCount(0)

  // The buttons of the node the cursor names: a dropdown of yes / no.
  const yes = await addEntry(card, "user")

  await yes.getByLabel("customer taps").check()
  const buttons = yes.getByLabel("user taps")

  await expect(buttons).toHaveAttribute("aria-haspopup", "listbox")
  expect(await optionTexts(buttons)).toEqual(["Yes", "No"])
  await pickOption(buttons, "no")
  await pickOption(buttons, "yes")
  await expect(yes.getByTestId("tap-position")).toContainText("(inside")

  const atRestart = await addEntry(card, "expect")

  await pickOption(atRestart.getByLabel("expect status"), "")
  await pickOption(atRestart.getByLabel("expect cursor"), "confirm_restart")
  await atRestart.getByLabel("expect says").fill("Average GPU use\nRestart it now")
  await atRestart.getByRole("button", { name: "+ saved value" }).click()
  await atRestart.getByLabel("saved value 1", { exact: true }).fill("account.account_id")
  await atRestart.getByLabel("account.account_id value").fill("AK-1001")

  // Expert checks are folded until one is set.
  await card.getByTestId("assert-advanced").locator(":scope > summary").click()
  await card.getByRole("button", { name: "+ visit count" }).click()
  await card.getByLabel("visit count node 1", { exact: true }).fill("find_account/confirm_account")
  await card.getByLabel("visits of find_account/confirm_account").fill("2")

  // Nothing needed JSON.
  await expect(card.getByTestId("entry-json")).toHaveCount(0)
  await expect(card.getByTestId("assert-json")).toHaveCount(0)
  await expect(page.getByLabel("entry JSON")).toHaveCount(0)

  await page.getByRole("button", { name: "Check for mistakes" }).click()
  await expect(page.getByTestId("scenarios-validation")).toHaveAttribute("data-valid", "true")
  await page.getByTestId("scenarios-save").click()
  await expect(page.getByTestId("scenarios-status")).toContainText("1 test ·")
  expect((await getDraft("restart_instance")).scenarios).toEqual([
    {
      id: "E2E1",
      title: "Menu, topic tap, confirm the account by button",
      fixture: "healthy",
      contact: { channel: "WEB", mobile: "5550100001" },
      script: [
        { user: "menu" },
        { user: { button: "RESTART_INSTANCE" } },
        { expect: { cursor: "find_account/confirm_account" } },
        { user: { button: "yes" } },
        {
          expect: {
            cursor: "confirm_restart",
            says: ["Average GPU use", "Restart it now"],
            ctx: { "account.account_id": "AK-1001" },
          },
        },
      ],
      assert: { visit_count: { "find_account/confirm_account": 2 } },
    },
  ])

  await page.getByTestId("run-tests").click()
  const run = page.getByTestId("check-run")

  await expect(run).toHaveAttribute("data-status", /PASSED|FAILED|ERROR/, { timeout: 90_000 })
  await expect(run.getByTestId("check-details")).toContainText("of revision 3")
  const result = page.getByTestId("scenario-result")

  await expect(result).toHaveCount(1)
  await expect(result).toContainText("Menu, topic tap, confirm the account by button")
  await expect(result).toHaveAttribute("data-status", "PASSED")
  await expect(run).toHaveAttribute("data-status", "PASSED")
  expect(errors).toEqual([])
})

test("a check nobody picks up: hint after 20 s, elapsed time, Cancel stops polling", async ({
  page,
}) => {
  const draft = await freshDraft("emergency")
  const requested = new Date(Date.now() - 25_000).toISOString()
  const pending = {
    check_id: "01999999-0000-7000-8000-000000000018",
    graph_id: "emergency",
    draft_revision: draft.revision,
    candidate_checksum: "x",
    status: "PENDING",
    kind: "GATE",
    suggestion_ids: [],
    scenario_ids: [],
    requested_at: requested,
    requested_by: "builder-ui-e2e",
    started_at: null,
    finished_at: null,
    attempts: 0,
    report: null,
  }
  let polls = 0

  await page.route("**/v1/builder/drafts/emergency/checks", (route) =>
    route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify(pending) }),
  )
  await page.route(`**/v1/builder/checks/${pending.check_id}`, (route) => {
    polls++

    return route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(pending),
    })
  })

  await page.goto("/graphs/emergency/draft/scenarios")
  await page.getByTestId("run-tests").click()
  await expect(page.getByTestId("no-worker-hint")).toContainText("nothing is running them yet")
  await expect(page.getByTestId("no-worker-hint")).toContainText("the check worker")
  await expect(page.getByTestId("check-waiting")).toContainText(/queued · 2\d s/)
  await expect.poll(() => polls).toBeGreaterThan(1)

  await page.getByRole("button", { name: "Cancel" }).click()
  await expect(page.getByTestId("check-stopped")).toBeVisible()
  await expect(page.getByTestId("no-worker-hint")).toHaveCount(0)
  const stoppedAt = polls

  await page.waitForTimeout(4000)
  expect(polls).toBe(stoppedAt)

  await page.getByRole("button", { name: "Check again" }).click()
  await expect.poll(() => polls).toBeGreaterThan(stoppedAt)
  await expect(page.getByTestId("no-worker-hint")).toBeVisible()
})

test("a subgraph draft says where its scenarios run and offers its buttons through the root", async ({
  page,
}) => {
  await freshDraft("collect_feedback")
  await page.goto("/graphs/collect_feedback/draft/scenarios")
  await expect(page.getByTestId("subgraph-scenarios-note")).toContainText("This is a reusable part")
  await expect(page.getByTestId("subgraph-scenarios-note")).toContainText(
    "sets its inputs directly",
  )
  // A Select can only be opened in a card that is open.
  await page.getByTestId("scenario-edit").first().click()
  const card = page.getByTestId("scenario-card").first()
  // C1 taps "4" at collect_feedback/ask_score, reached through usage_and_cost.
  const tap = card.getByTestId("script-entry").filter({ has: page.getByTestId("tap-position") })
  const score = tap.filter({ hasText: "Ask score (inside Collect feedback)" }).first()

  await expect(selectedValue(score.getByLabel("user taps"))).toHaveValue("4")
  expect(await optionTexts(score.getByLabel("user taps"))).toEqual([
    "1",
    "2",
    "3",
    "4",
    "5",
    "Skip (extra option)",
  ])
  await expect(card.getByTestId("entry-json")).toHaveCount(0)
  await expect(card.getByTestId("assert-json")).toHaveCount(0)
})

test("without preview worlds on engine-api, fixture, mobile and event fields take free text", async ({
  page,
}) => {
  await freshDraft("restart_instance")
  const unconfigured = {
    configured: false,
    model_configured: false,
    channels: [],
    fixtures: [],
    customers: [],
    event_sources: [],
    limits: { ttl_s: 0, max_sessions: 0, max_turns: 0 },
  }

  await page.route("**/v1/builder/previews/options", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(unconfigured),
    }),
  )
  await page.goto("/graphs/restart_instance/draft/scenarios")
  await expect(page.getByTestId("no-preview-options")).toBeVisible()
  // Saved tests show as one line: open the first.
  await page.getByTestId("scenario-slot").first().getByTestId("scenario-edit").click()
  const card = page.getByTestId("scenario-card").first()

  await expect(card.getByLabel("fixture")).toHaveJSProperty("tagName", "INPUT")
  await expect(card.getByLabel("fixture")).toHaveValue("healthy")
  await expect(card.getByLabel("contact mobile")).toHaveJSProperty("tagName", "INPUT")
  const event = card.getByTestId("entry-event").first()

  await expect(event.getByLabel("event source")).toHaveJSProperty("tagName", "INPUT")
  await expect(event.getByLabel("event source")).toHaveValue("instance_operation")
  await expect(event.getByLabel("event status")).toHaveValue("SUCCEEDED")
  // Channels still come from the draft's requires.channels, named in words; the test console
  // only for a test that already runs there. Channel and number sit
  // under Advanced.
  await card.getByTestId("scenario-advanced").locator(":scope > summary").click()
  expect(await optionTexts(card.getByLabel("contact channel"))).toEqual([
    "Test console",
    "Website chat",
    "WhatsApp",
  ])
})
