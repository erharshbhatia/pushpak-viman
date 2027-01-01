/**
 * Browse: library filter → graph detail (versions, checksum, usage, lifecycle actions, audit
 * trail, drafts) → YAML export (view and download) → a root version's read-only canvas →
 * the subgraph it pins → a node's read-only spec; starting a draft from the detail page. Needs the throwaway
 * backend (scripts/dev-backend.sh).
 */
import { readFileSync } from "node:fs"

import { expect, test, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { graphs } from "./support/backend"
import { pickOption } from "./support/select"

const api = `${process.env.E2E_ENGINE_API ?? "http://127.0.0.1:18110"}/v1/builder`

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

test("library filters, and the detail page shows versions, usage, events and the export", async ({
  page,
}) => {
  const errors = collectErrors(page)

  await page.goto("/")
  // Every stored graph (12 imported, plus any later e2e runs added, e.g. loop.spec's).
  await expect(page.getByTestId("graph-row")).toHaveCount((await graphs()).length)

  await page
    .getByRole("group", { name: "Kind" })
    .getByRole("button", { name: "Reusable parts" })
    .click()
  await expect(page.getByTestId("group-ROOT")).toHaveCount(0)
  const subgraphs = await page.getByTestId("graph-row").count()

  expect(subgraphs).toBeGreaterThan(0)
  expect(subgraphs).toBeLessThan(12)
  await page.getByLabel("Search graphs").fill("support ticket")
  await expect(page.getByTestId("graph-row")).toHaveCount(1)
  await page.getByRole("link", { name: "Open a support ticket", exact: true }).click()

  await expect(page).toHaveURL(/\/graphs\/open_ticket$/)
  // Versions in plain words; the checksum and usage sit under "Engineering details".
  const rows = page
    .getByTestId("version-actions")
    .locator('[data-testid^="version-row-"][data-group]')

  await expect(rows).toHaveCount(1)
  const row = page.getByTestId("version-row-1")

  await expect(row).toContainText("Version 1")
  await expect(row).toHaveAttribute("data-group", "available")
  await expect(row.locator("code[title]")).toHaveText(/^[0-9a-f]{12}$/)
  await expect(row.getByTestId("usage")).toHaveText("0")
  // A subgraph has no active version: only retire is offered.
  await expect(row.getByRole("button", { name: "Retire…" })).toBeVisible()
  await expect(row.getByRole("button", { name: /Make live|Go back|Undo/ })).toHaveCount(0)
  // Other specs may add newer events to this graph on a shared backend; the import is still listed.
  await page.getByTestId("history-section").locator(":scope > summary").click() // History opens on demand
  await expect(
    page.locator('[data-testid="audit-event"][data-kind="IMPORTED"]').first(),
  ).toBeVisible()
  // The draft is "Your changes"; compare and export sit under "More".
  await expect(page.getByTestId("draft-section")).toContainText("No changes in progress")
  await page.getByTestId("detail-more").locator("summary").click()

  // Export: view the YAML inline, then download it.
  await page.getByRole("button", { name: "View YAML" }).click()
  await expect(page.getByTestId("export-yaml")).toContainText("id: open_ticket")
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Download" }).click(),
  ])

  expect(download.suggestedFilename()).toBe("open_ticket@1.graph.yaml")
  const text = readFileSync(await download.path(), "utf8")

  expect(text).toContain("kind: SUBGRAPH")
  expect(errors).toEqual([])
})

test("a root version links to the subgraph version it pins, drawn read-only", async ({ page }) => {
  const errors = collectErrors(page)

  await page.goto("/graphs/diagnose_gpu_issue/v/1")
  // Steps, never nodes; drawn on the flow canvas.
  await expect(page.getByTestId("view-status")).toContainText("40 steps")
  await expect(page.getByTestId("view-status")).toContainText("read-only")
  await expect(page.getByTestId("version-facts")).toContainText("diagnose_gpu_issue@1")
  await expect(page.getByTestId("sections-panel")).toContainText("responses")

  await page
    .getByTestId("subgraph-uses")
    .getByRole("link", { name: "open_ticket@1" })
    .first()
    .click()
  await expect(page).toHaveURL(/\/graphs\/open_ticket\/v\/1$/)
  await expect(page.getByTestId("view-status")).toContainText("23 steps")
  await expect(page.getByTestId("flow-canvas")).toHaveAttribute("data-steps", "23")
  await expect(page.getByTestId("version-facts")).toContainText("SUBGRAPH")

  // Selecting a step shows its spec, read-only.
  const first = page
    .locator('[data-testid="flow-canvas"] .react-flow__node-step .fnode.k-step')
    .first()
  const id = await first.getAttribute("data-step")

  await first.locator(".shape").click()
  // The side column reads in the draft's sections; the id and stored node sit under "Show technical details".
  const panel = page.getByTestId("node-panel")

  await expect(panel.getByRole("heading", { name: "What happens next" })).toBeVisible()
  await expect(panel.getByRole("heading", { level: 2 })).toBeVisible()
  await expect(panel.getByTestId("node-spec")).toBeHidden()
  await expect(panel.locator("code:visible")).toHaveCount(0)
  await panel.getByText("More options").click()
  await panel.getByText("Show technical details").click()
  await expect(panel.getByTestId("technical-details")).toContainText(defined(id, "first step id"))
  await expect(panel.getByTestId("node-spec")).toBeVisible()
  // The step reads out in the side panel only (no drawer over the canvas), read-only: nothing on
  // the page can be typed into.
  await expect(page.getByRole("complementary", { name: "Step details" })).toHaveCount(0)
  const boxes = page.getByRole("textbox")

  expect(
    await boxes.evaluateAll(
      (els) =>
        els.filter((e) => {
          const locked =
            (e instanceof HTMLInputElement || e instanceof HTMLTextAreaElement) &&
            (e.disabled || e.readOnly)

          return !locked && !e.closest('[data-testid="flow-canvas"] .flow-toolbar')
        }).length,
    ),
  ).toBe(0)
  expect(errors).toEqual([])
})

const discard = () =>
  fetch(`${api}/drafts/check_memory_errors`, {
    method: "DELETE",
    headers: { "X-Builder-Client": "builder-ui-e2e" },
  })

test("the detail page starts a draft from a chosen version and lists it", async ({ page }) => {
  const errors = collectErrors(page)

  await discard()

  try {
    await page.goto("/graphs/check_memory_errors")
    await page.getByRole("button", { name: /^Start changing version/ }).click()
    await expect(page).toHaveURL(/\/graphs\/check_memory_errors\/draft$/)
    await expect(page.getByTestId("draft-status")).toHaveAttribute("data-revision", "1")
    await page.goto("/graphs/check_memory_errors")
    await expect(page.getByTestId("draft-section")).toContainText("Changes to version 1")
    await expect(page.getByTestId("audit-event").first()).toHaveAttribute(
      "data-kind",
      "DRAFT_CREATED",
    )
  } finally {
    await discard()
  }

  expect(errors).toEqual([])
})

test("the detail page works with a picked version: test chat, open it, run all its tests", async ({
  page,
}) => {
  const errors = collectErrors(page)

  await page.goto("/graphs/check_memory_errors")
  await pickOption(page.getByTestId("work-target"), "1")
  await expect(page).toHaveURL(/[?&]work=1/)
  await expect(page.getByTestId("work-chat")).toHaveAttribute("href", /version=1/)
  await expect(page.getByRole("link", { name: "Open version 1", exact: true })).toBeVisible()
  await expect(page.getByTestId("version-run-tests")).toHaveText("Run all tests")
  await expect(page.getByTestId("versions-section")).toHaveAttribute("open", "")
  await expect(page.getByTestId("history-section")).not.toHaveAttribute("open")
  expect(errors).toEqual([])
})
