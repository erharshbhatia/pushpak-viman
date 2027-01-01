/**
 * Edit a response template (with its live check) and a policy decision-table row in
 * the Settings tab, save, reload, and see both kept; every other part of the document is
 * saved back unchanged. Needs the throwaway backend (scripts/dev-backend.sh).
 */
import { expect, test } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { objectAt, objectsAt } from "../unit/support/json"
import { discardDraft, freshDraft, getDraft } from "./support/backend"
import { objectIn } from "./support/builder-readers"
import { openAdvanced } from "./support/settingsNav"

const GRAPH = "restart_instance"

test.beforeEach(async () => {
  await freshDraft(GRAPH)
})
test.afterAll(() => discardDraft(GRAPH))

test("edit a response template and a policy row, save, reload", async ({ page }) => {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))
  const before = await getDraft(GRAPH)

  await page.goto(`/graphs/${GRAPH}/draft/settings`)
  await expect(page.getByTestId("settings-status")).toHaveAttribute("data-revision", "1")

  // General: schema-driven field (title) is shown.
  await expect(page.getByLabel("workflow name", { exact: true })).toHaveValue("Restart an instance")

  // Responses: the live check flags an unknown filter, then passes once fixed.
  await openAdvanced(page, "Responses")
  // Developers switch a message to its template text (authors see words and chips).
  await page.getByTestId("template-responses.expired.text.en.default-source").click()
  const template = page.getByLabel("template responses.expired.text.en.default")

  await template.fill("Closed {{ ctx.finished_at | bogus }}")
  const check = page
    .getByTestId("template-responses.expired.text.en.default")
    .getByTestId("template-check")

  await expect(check).toContainText("There is no filter ‘bogus’.")
  // Filter completion: after `| u` the catalog suggests `upper`.
  await template.fill("We closed this request. {{ params.max_rechecks | u")
  await page
    .getByRole("list", { name: "suggestions" })
    .getByRole("button", { name: /upper/ })
    .click()
  await expect(template).toHaveValue("We closed this request. {{ params.max_rechecks | upper")
  await template.fill(
    "We closed this request; nothing was restarted. Rechecks allowed: {{ params.max_rechecks }}.",
  )
  await expect(check).toContainText("valid")

  // Policies: change the blocked output of the last rule and move it up one row.
  await openAdvanced(page, "Policies")
  const table = page.getByTestId("policy-table-cooldown")

  await expect(table.getByTestId("policy-row")).toHaveCount(3)
  // The last rule (when: true) is the pinned "Otherwise" row; its bool output is a checkbox.
  await expect(table.getByTestId("policy-row").nth(2).getByTestId("policy-otherwise")).toBeVisible()
  await table.getByLabel("rule C3_FREE blocked", { exact: true }).check()
  await table.getByTestId("policy-row").nth(1).getByLabel("move up").click()
  await expect(table.getByTestId("policy-row").nth(0).getByLabel("rule id")).toHaveValue(
    "C2_RESTED",
  )

  await expect(page.getByTestId("settings-status")).toHaveText("Unsaved changes")
  await page.getByTestId("settings-save").click()
  await expect(page.getByTestId("settings-status")).toHaveAttribute("data-revision", "2")

  await page.reload()
  await openAdvanced(page, "Policies")
  const reloaded = page.getByTestId("policy-table-cooldown")

  await expect(reloaded.getByTestId("policy-row").nth(0).getByLabel("rule id")).toHaveValue(
    "C2_RESTED",
  )
  await expect(reloaded.getByLabel("rule C3_FREE blocked", { exact: true })).toBeChecked()
  await openAdvanced(page, "Responses")
  await page.getByTestId("template-responses.expired.text.en.default-source").click()
  await expect(page.getByLabel("template responses.expired.text.en.default")).toHaveValue(
    "We closed this request; nothing was restarted. Rechecks allowed: {{ params.max_rechecks }}.",
  )

  // Stored: only the two edits changed; nodes, layout and the rest are as they were.
  const after = await getDraft(GRAPH)

  expect(after.revision).toBe(2)
  const rules = objectsAt(
    objectIn(after.spec, "policies", "cooldown").rules,
    "policies.cooldown.rules",
  )

  expect(rules.map((r) => r.id)).toEqual(["C2_RESTED", "C1_RESTING", "C3_FREE"])
  expect(objectAt(defined(rules[2], "third rule").then, "rules[2].then").blocked).toBe(true)
  expect(after.spec.nodes).toEqual(before.spec.nodes)
  expect(after.spec.context).toEqual(before.spec.context)
  expect(after.layout).toEqual(before.layout)
  expect(after.scenarios).toEqual(before.scenarios)
  expect(errors).toEqual([])
})
