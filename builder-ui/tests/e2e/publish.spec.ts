/**
 * The Go live tab explains a refusal (no run yet: CHECK_MISSING), then goes live
 * once the tests passed (a change note and a confirmation; nothing pre-ticked, no environment);
 * the graph page undoes the go-live and retires the new version after showing who uses it. Re-runnable: each run publishes the next
 * version of emergency and retires it. Needs scripts/dev-backend.sh with a checker worker.
 */
import { expect, test } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { objectAt } from "../unit/support/json"
import {
  checkToEnd,
  discardDraft,
  EMERGENCY_TEST,
  freshDraft,
  graphs,
  saveDraft,
} from "./support/backend"

const GRAPH = "emergency"

test.afterAll(() => discardDraft(GRAPH))

test("publish and activate, roll back, retire with usage", async ({ page }) => {
  test.setTimeout(120_000)
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  // A draft whose one test the worker can pass without a model key.
  const created = await freshDraft(GRAPH)
  // A check is keyed by revision and content (not by draft generation), so an earlier run's
  // passed check of identical content would unlock this publish: make the content unique.
  const header = {
    ...objectAt(created.spec.graph, "spec.graph"),
    description: `e2e publish ${Date.now()}`,
  }

  await saveDraft(GRAPH, created, {
    spec: { ...created.spec, graph: header },
    scenarios: [EMERGENCY_TEST],
  })
  const before = defined(
    (await graphs()).find((g) => g.graph_id === GRAPH),
    `graph ${GRAPH}`,
  )
  const previous = defined(before.active, "active version before the publish")
  const next = Math.max(...before.versions.map((v) => v.version)) + 1

  // 1. Without a run of this revision, going live is refused and explained in plain words.
  await page.goto(`/graphs/${GRAPH}/draft/publish`)
  await expect(page.getByTestId("gate-tests")).toContainText(
    "1 test saved, not run on your latest changes yet",
  )
  await expect(page.getByLabel("target environment")).toHaveCount(0)
  await expect(page.getByRole("checkbox")).toHaveCount(0)
  await page.getByLabel("What changed").fill("e2e publish")
  await page.getByTestId("go-live").click()
  await page.getByTestId("go-live-confirm-yes").click()
  const refusal = page.getByTestId("refusal")

  await expect(refusal).toHaveAttribute("data-code", "CHECK_MISSING")
  await expect(refusal).toContainText("No check of this revision")

  // 2. With a passed run, go live (confirmed); the graph page opens on its versions.
  expect((await checkToEnd(GRAPH)).status).toBe("PASSED")
  await page.reload()
  await expect(page.getByTestId("gate-tests")).toContainText("Works in tests")
  await page.getByLabel("What changed").fill("e2e publish")
  await page.getByTestId("go-live").click()
  await page.getByTestId("go-live-confirm-yes").click()
  await expect(page).toHaveURL(new RegExp(`/graphs/${GRAPH}$`))
  await expect(page.getByTestId("publish-result")).toContainText(`is live (version ${next})`)
  await expect(page.getByTestId(`version-row-${next}`)).toContainText("Live")
  await expect(page.getByTestId(`version-row-${next}`)).toContainText("e2e publish")

  // 3. Undo go-live, confirmed: the version that was live is live again.
  await page.getByTestId(`version-row-${next}`).getByTestId("undo-go-live").click()
  await page.getByTestId("activate-confirm-yes").click()
  await expect(page.getByTestId("activate-result")).toContainText(
    `Version ${previous} is live (it was version ${next})`,
  )
  await expect(page.getByTestId(`version-row-${previous}`)).toContainText("Live")

  // 4. Retire the new version: who uses it first, then confirm.
  await page.getByTestId(`version-row-${next}`).getByRole("button", { name: "Retire…" }).click()
  const dialog = page.getByTestId("retire-dialog")

  await expect(dialog.getByTestId("open-traversals")).toHaveText("0")
  await expect(dialog.getByRole("button", { name: `Retire version ${next}` })).toBeDisabled()
  await dialog.getByRole("checkbox").check()
  await dialog.getByRole("button", { name: `Retire version ${next}` }).click()
  await expect(dialog.getByTestId("retire-result")).toContainText(`Version ${next} is retired`)
  await expect(page.getByTestId("versions-retired")).toContainText(`Version ${next}`)

  // 5. The history records all of it, newest first, in plain words.
  const kinds = page.getByTestId("audit-log").getByTestId("audit-event")

  await expect(kinds.first()).toHaveAttribute("data-kind", "RETIRED")
  await expect(page.getByTestId("audit-log")).toContainText(`Version ${next} was saved`)
  await expect(page.getByTestId("audit-log")).toContainText(`Version ${previous} was made live`)

  const after = defined(
    (await graphs()).find((g) => g.graph_id === GRAPH),
    `graph ${GRAPH}`,
  )

  expect(after.active).toBe(previous)
  expect(after.versions.find((v) => v.version === next)?.status).toBe("RETIRED")
  expect(errors).toEqual([])
})
