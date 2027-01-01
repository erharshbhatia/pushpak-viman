/**
 * In the Scenarios tab, validate (an invalid scenario is flagged at its card), edit
 * and save, run a check, follow it to the end, and read the per-scenario report. The
 * throwaway backend runs the simulator checker in an engine-worker without GOOGLE_API_KEY,
 * so emergency's E1 (needs a model) ends ERROR and `EMERGENCY_TEST` (a menu button and a timer)
 * passes. Needs scripts/dev-backend.sh with RE_BUILDER__SCENARIO_CHECKER and a worker.
 */
import { expect, test } from "@playwright/test"

import { discardDraft, EMERGENCY_TEST, freshDraft, getDraft, saveDraft } from "./support/backend"

const GRAPH = "emergency"

test.beforeEach(async () => {
  const draft = await freshDraft(GRAPH)

  await saveDraft(GRAPH, draft, { scenarios: [...draft.scenarios.slice(0, 1), EMERGENCY_TEST] })
})
test.afterAll(() => discardDraft(GRAPH))

test("validate, run a check, see the report", async ({ page }) => {
  test.setTimeout(120_000)
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  await page.goto(`/graphs/${GRAPH}/draft/scenarios`)
  await expect(page.getByTestId("scenario-card")).toHaveCount(2)
  await expect(page.getByTestId("no-check")).toBeVisible()

  // An invalid scenario: validation names it at its card.
  await page.getByRole("button", { name: "Add a test", exact: true }).click()
  const added = page.getByTestId("scenario-card").nth(2)

  await added.getByLabel("scenario title").fill("")
  await page.getByRole("button", { name: "Check for mistakes" }).click()
  await expect(page.getByTestId("scenarios-validation")).toHaveAttribute("data-valid", "false")
  await expect(added.getByTestId("scenario-diagnostics")).toContainText("This cannot be empty.")
  await added.getByLabel("Delete test 3").click()
  await page.getByTestId("delete-test-yes").click()

  // Tests run on the saved draft: edit the second's title; "Save and run tests" saves first.
  const title = "No answer to the place question: a ticket after 2 minutes"

  // Saved tests show as one line: open the second.
  await page.getByTestId("scenario-slot").nth(1).getByTestId("scenario-edit").click()
  const second = page.getByTestId("scenario-card").nth(1)

  await second.getByLabel("scenario title").fill(title)
  await expect(page.getByTestId("run-tests")).toHaveText("Save and run tests")
  await page.getByRole("button", { name: "Check for mistakes" }).click()
  await expect(page.getByTestId("scenarios-validation")).toHaveAttribute("data-valid", "true")

  await page.getByTestId("run-tests").click()
  const run = page.getByTestId("check-run")

  await expect(run).toHaveAttribute("data-status", /PASSED|FAILED|ERROR/, { timeout: 90_000 })
  await expect(run.getByTestId("check-details")).toContainText("of revision 3")
  await expect(page.getByTestId("scenarios-status")).toContainText("2 tests ·")
  const results = page.getByTestId("scenario-result")

  await expect(results).toHaveCount(2)
  await expect(results.filter({ hasText: title })).toHaveAttribute("data-status", "PASSED")

  // After a reload the run of this revision is found again (from the history).
  await page.reload()
  await expect(page.getByTestId("check-run").getByTestId("check-details")).toContainText(
    "of revision 3",
  )
  expect((await getDraft(GRAPH)).scenarios).toHaveLength(2)
  expect(errors).toEqual([])
})
