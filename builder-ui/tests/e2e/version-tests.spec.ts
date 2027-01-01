/**
 * A published version's Tests page: reached from the version's canvas and the workflow page,
 * every test listed and read in plain words, Run all tests with results in the list, and
 * Add a test / Edit this test opening the draft's Tests tab (starting the draft from the
 * version when there is none). Needs the throwaway backend (scripts/dev-backend.sh) and a
 * worker for the run.
 */
import { expect, test, type Page } from "@playwright/test"

import { discardDraft, freshDraft, saveDraft } from "./support/backend"
import { pickOption } from "./support/select"

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

test.describe.configure({ mode: "serial" })

test("the version canvas and the workflow page link to the version's tests", async ({ page }) => {
  const errors = collectErrors(page)

  await page.goto("/graphs/emergency/v/1")
  await page.getByTestId("version-see-tests").click()
  await expect(page).toHaveURL(/\/graphs\/emergency\/v\/1\/tests$/)
  await expect(page.getByTestId("version-tests-page")).toBeVisible()

  await page.goto("/graphs/emergency")
  await pickOption(page.getByTestId("work-target"), "1")
  await expect(page.getByTestId("work-see-tests")).toHaveAttribute(
    "href",
    "/graphs/emergency/v/1/tests",
  )
  expect(errors).toEqual([])
})

test("lists every test, reads one in plain words, and runs them all", async ({ page }) => {
  test.setTimeout(180_000)
  const errors = collectErrors(page)

  await page.goto("/graphs/emergency/v/1/tests")
  await expect(page.getByRole("heading", { name: "Tests of version 1" })).toBeVisible()
  await expect(page.getByText("Read-only", { exact: true })).toBeVisible()
  await expect(page.getByTestId("version-test-row")).toHaveCount(3)
  // The overview runs them; each test's mark fills in from that run.
  await expect(page.getByTestId("version-tests-overview-panel")).toBeVisible()
  await page.getByTestId("version-run-tests").click()
  await expect(page).toHaveURL(/[?&]check=/)
  await expect(page.getByTestId("version-run-tests")).toHaveText("Run the tests again", {
    timeout: 150_000,
  })
  await expect(page.getByTestId("version-test-result").filter({ hasText: "Not run" })).toHaveCount(
    0,
  )

  // Reached without the run in the URL (a link, the breadcrumb), the last run still shows.
  await page.goto("/graphs/emergency/v/1/tests")
  await expect(page.getByTestId("version-test-result").filter({ hasText: "Not run" })).toHaveCount(
    0,
  )

  // A test, read-only: no form fields, its steps numbered, its checks, its JSON.
  const row = page.getByTestId("version-test-row").first()
  const id = await row.getAttribute("data-scenario-id")

  await row.click()
  await expect(page).toHaveURL(new RegExp(`[?&]test=${id ?? ""}`))
  const detail = page.getByTestId("version-test-detail")

  await expect(detail).toHaveAttribute("data-detail-id", id ?? "")
  await expect(detail.getByTestId("version-test-position")).toHaveText("Test 1 of 3")
  await expect(detail.getByRole("textbox")).toHaveCount(0)
  await expect(
    detail.getByTestId("version-test-script").getByRole("listitem").first(),
  ).toContainText("Customer")
  await detail.getByText("As JSON", { exact: true }).click()
  await expect(detail.locator("pre")).toContainText(`"id": "${id ?? ""}"`)

  // Search narrows the list.
  await page.getByLabel("Find a test").fill("no test is called this")
  await expect(page.getByTestId("version-test-row")).toHaveCount(0)
  await expect(page.getByText("No test matches")).toBeVisible()
  expect(errors).toEqual([])
})

test("Add a test starts the draft from the version; Edit this test opens it on the test", async ({
  page,
}) => {
  const errors = collectErrors(page)

  await discardDraft("emergency")
  await page.goto("/graphs/emergency/v/1/tests")
  await expect(page.getByTestId("version-add-test")).toBeEnabled()
  await page.getByTestId("version-add-test").click()
  await expect(page).toHaveURL(/\/graphs\/emergency\/draft\/scenarios$/)
  await expect(page.getByTestId("scenario-slot")).toHaveCount(3)

  // With the draft there, Edit this test goes straight to it, on that test.
  await page.goto("/graphs/emergency/v/1/tests")
  const row = page.getByTestId("version-test-row").last()
  const id = await row.getAttribute("data-scenario-id")

  await row.click()
  await page.getByTestId("version-edit-test").click()
  await expect(page).toHaveURL(new RegExp(`/graphs/emergency/draft/scenarios\\?test=${id ?? ""}$`))
  await expect(page.locator(`[data-scenario-id="${id ?? ""}"]`).first()).toBeVisible()
  await discardDraft("emergency")
  expect(errors).toEqual([])
})

test("with changes that lack the test, Edit says so and opens the changes", async ({ page }) => {
  const errors = collectErrors(page)
  const draft = await freshDraft("emergency")

  await saveDraft("emergency", draft, { scenarios: draft.scenarios.slice(0, 1) })
  await page.goto("/graphs/emergency/v/1/tests")
  // The first test is still in the changes: Edit opens it there.
  const rows = page.getByTestId("version-test-row")

  await rows.first().click()
  await expect(page.getByTestId("version-edit-test")).toHaveText("Edit this test")
  await expect(page.getByTestId("version-test-not-in-draft")).toHaveCount(0)
  // The last is not: the button says where it goes and the page says why.
  await rows.last().click()
  await expect(page.getByTestId("version-test-not-in-draft")).toContainText(
    "This test is not in your changes",
  )
  await page.getByTestId("version-edit-test").click()
  await expect(page).toHaveURL(/\/graphs\/emergency\/draft\/scenarios\?test=/)
  await expect(page.getByTestId("scenario-slot")).toHaveCount(1)
  await discardDraft("emergency")
  expect(errors).toEqual([])
})

test("a draft deleted since the page loaded: Edit starts one from this version", async ({
  page,
}) => {
  const errors = collectErrors(page)

  await freshDraft("emergency")
  await page.goto("/graphs/emergency/v/1/tests")
  await page.getByTestId("version-test-row").last().click()
  await expect(page.getByTestId("version-edit-test")).toBeEnabled()
  // Deleted elsewhere; this page still thinks it is there.
  await discardDraft("emergency")
  await page.getByTestId("version-edit-test").click()
  await expect(page).toHaveURL(/\/graphs\/emergency\/draft\/scenarios\?test=/)
  // Started from version 1 with all of its tests, not the empty "no draft" page.
  await expect(page.getByText("3 tests · not run since your last change")).toBeVisible()
  await expect(page.getByTestId("no-draft")).toHaveCount(0)
  await discardDraft("emergency")
  expect(errors).toEqual([])
})
