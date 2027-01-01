/**
 * Smoke: the library lists every stored graph, and the draft editor draws
 * restart_instance's canvas after starting a draft through the UI (a real POST through the Vite
 * proxy, so the local-only rules and X-Builder-Client are exercised). Needs the throwaway
 * backend (scripts/dev-backend.sh); E2E_ENGINE_API names it. On the flow canvas (the
 * default).
 */
import { expect, test, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { graphs } from "./support/backend"
import { pickOption } from "./support/select"

const api = `${process.env.E2E_ENGINE_API ?? "http://127.0.0.1:18110"}/v1/builder`
const GRAPH = "restart_instance"

async function discardDraft(): Promise<void> {
  const response = await fetch(`${api}/drafts/${GRAPH}`, {
    method: "DELETE",
    headers: { "X-Builder-Client": "builder-ui-e2e" },
  })

  if (!response.ok && response.status !== 404)
    throw new Error(`DELETE draft: HTTP ${response.status}`)
}

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

test.beforeAll(discardDraft)
test.afterAll(discardDraft)

test("the library lists every stored graph", async ({ page }) => {
  const errors = collectErrors(page)

  await page.goto("/")
  // Every stored graph (12 imported, plus any later e2e runs added, e.g. loop.spec's).
  await expect(page.getByTestId("graph-row")).toHaveCount((await graphs()).length)
  // Graphs by name, kinds in words.
  await expect(page.getByTestId("graph-list")).toContainText("Restart an instance")
  await expect(page.getByTestId("graph-list")).toContainText("Reusable parts")
  expect(errors).toEqual([])
})

test("the draft editor draws restart_instance on the canvas", async ({ page }) => {
  const errors = collectErrors(page)

  await page.goto(`/graphs/${GRAPH}/draft`)
  // Earlier runs of journey.spec publish (and retire) later versions; draw v1 as imported.
  await pickOption(page.getByTestId("from-version"), "1")
  await page.getByRole("button", { name: "Start a draft from v1" }).click()

  await expect(page.getByTestId("draft-status")).toHaveAttribute("data-revision", "1")
  await expect(page.getByTestId("canvas-status")).toHaveText("61 steps")
  await expect(page.getByTestId("canvas-status")).toHaveAttribute("data-edges", "102")
  const canvas = page.getByTestId("flow-canvas")

  await expect(canvas).toHaveAttribute("data-steps", "61")

  for (const tab of ["Canvas", "Settings", "Tests", "Go live"]) {
    await expect(page.getByRole("link", { name: tab, exact: true })).toBeVisible()
  }

  const state = await page.evaluate(() => {
    const { __builderCanvas: hook } = window

    if (!hook) return null

    return { nodes: hook.nodes().length, edges: hook.edges().length }
  })

  const counts = defined(state, "builder canvas hook")

  expect(counts.nodes).toBe(61)
  expect(counts.edges).toBe(102)
  // Every step is drawn, as a step or (an ending) beside the steps that end there.
  const drawn = await canvas
    .locator(".react-flow__node-step .fnode[data-step]")
    .evaluateAll((els) => new Set(els.map((el) => el.getAttribute("data-step"))).size)

  expect(drawn).toBeGreaterThan(54)
  // Failure exits are folded into badges, not lines; the rest are drawn.
  expect(await canvas.locator(".fail-badge").count()).toBeGreaterThan(0)
  const lines = await canvas.locator(".react-flow__edge").count()

  expect(lines).toBeGreaterThan(50)
  expect(lines).toBeLessThan(102)
  // The entry step is marked and in view.
  const entry = canvas.locator('.react-flow__node[data-id="find_customer"]')

  await expect(entry.locator(".fnode")).toHaveAttribute("data-start", "true")
  await expect(entry.locator(".start-mark")).toHaveText("▶")
  await expect(entry).toBeInViewport()

  // An edit (moving a step) is reported as an unsaved change.
  await expect(page.getByTestId("canvas-status")).not.toContainText("unsaved changes")
  const box = defined(await entry.locator(".shape").boundingBox(), "shape box")

  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
  await page.mouse.down()
  await page.mouse.move(box.x + 100, box.y + 60, { steps: 10 })
  await page.mouse.up()
  await expect(page.getByTestId("canvas-status")).toContainText("unsaved changes")

  await page.getByRole("link", { name: "Settings", exact: true }).click()
  await expect(page.getByTestId("settings-savebar")).toBeVisible()
  expect(errors).toEqual([])
})
