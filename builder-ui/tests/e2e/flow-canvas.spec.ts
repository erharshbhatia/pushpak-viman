/**
 * The flow canvas, the default, on restart_instance (61 steps) against
 * the throwaway backend (E2E_ENGINE_API). It draws the steps as nodes, Fit is readable at
 * 1600×1000 (≥ 35%), a click opens the details drawer, and on the version and diff pages it only
 * reads (every API call it makes is a GET; no palette or edit tools). On the draft it
 * edits (`flow-edit.spec.ts`). `?canvas=old` in an old link draws it too.
 *
 * It never discards a draft it did not make: the draft test reuses restart_instance's draft when
 * there is one.
 */
import { expect, test, type Page } from "@playwright/test"

import { readJsonBody, textAt } from "../unit/support/json"
import { API, discardDraft, freshDraft } from "./support/backend"
import { objectIn } from "./support/builder-readers"
import { display } from "./support/canvasBar"

const GRAPH = "restart_instance"
const STEPS = 61

/** Every builder API call the page makes from now on, as "METHOD path". */
function recordApi(page: Page): string[] {
  const calls: string[] = []

  page.on("request", (request) => {
    const url = new URL(request.url())

    if (url.pathname.startsWith("/v1/")) calls.push(`${request.method()} ${url.pathname}`)
  })

  return calls
}

async function settledZoom(page: Page): Promise<number> {
  const now = () =>
    page
      .locator('[data-testid="flow-canvas"] .react-flow__viewport')
      .evaluate((el) => new DOMMatrix(getComputedStyle(el).transform).a)
  let last = await now()

  for (;;) {
    await page.waitForTimeout(150)
    const next = await now()

    if (next === last) return next

    last = next
  }
}

async function entryOf(): Promise<string> {
  const response = await fetch(`${API}/graphs/${GRAPH}/versions/1`)

  return textAt(objectIn(await readJsonBody(response), "spec").entry, "spec.entry")
}

async function expectDrawn(page: Page): Promise<void> {
  const canvas = page.getByTestId("flow-canvas")

  await expect(canvas).toHaveAttribute("data-steps", String(STEPS))
  // Every step not folded into an ending marker is a node; endings and markers add a few.
  expect(await canvas.locator(".react-flow__node .fnode.k-step").count()).toBeGreaterThan(40)
  expect(await canvas.locator(".react-flow__edge").count()).toBeGreaterThan(50)
  await expect(canvas).toHaveAttribute("data-fit-zoom", /\d/)
}

async function openDrawerOn(page: Page, nodeId: string): Promise<void> {
  await page
    .locator(`[data-testid="flow-canvas"] .react-flow__node[data-id="${nodeId}"] .shape`)
    .click()
  const drawer = page.getByRole("complementary", { name: "Step details" })

  await expect(drawer).toBeVisible()
  await expect(drawer.getByRole("heading", { level: 3, name: "What it does" })).toBeVisible()
  await drawer.getByRole("button", { name: "Close" }).click()
  await expect(drawer).toBeHidden()
}

/** The version page reads a step in its side panel, never in a drawer over the canvas. */
async function openVersionStepOn(page: Page, nodeId: string): Promise<void> {
  await page
    .locator(`[data-testid="flow-canvas"] .react-flow__node[data-id="${nodeId}"] .shape`)
    .click()
  const panel = page.getByTestId("node-panel")

  await expect(panel).toHaveAttribute("data-node-id", nodeId)
  await expect(panel.getByRole("heading", { level: 3, name: "What it does" })).toBeVisible()
  await expect(page.getByRole("complementary", { name: "Step details" })).toHaveCount(0)
  await page.getByRole("button", { name: /@1$/ }).click()
  await expect(page.getByTestId("version-facts")).toBeVisible()
}

/** The draft's side column is one panel, not the drawer. */
async function openPanelOn(page: Page, nodeId: string): Promise<void> {
  await page
    .locator(`[data-testid="flow-canvas"] .react-flow__node[data-id="${nodeId}"] .shape`)
    .click()
  const panel = page.getByTestId("node-panel")

  await expect(panel).toBeVisible()
  await expect(panel.getByTestId("node-purpose")).toBeVisible()
  await expect(page.getByRole("complementary", { name: "Step details" })).toHaveCount(0)
  await panel.getByRole("button", { name: "Close editor" }).click()
  await expect(panel).toBeHidden()
}

test.describe("draft canvas tab", () => {
  let made = false

  test.beforeAll(async () => {
    const existing = await fetch(`${API}/drafts/${GRAPH}`)

    if (existing.status === 404) {
      await freshDraft(GRAPH)
      made = true
    }
  })
  test.afterAll(async () => {
    if (made) await discardDraft(GRAPH)
  })

  test("draws restart_instance editable, Fit ≥ 35% at 1600×1000, a click opens the drawer", async ({
    page,
  }) => {
    // No flag: the flow canvas is the default.
    await page.goto(`/graphs/${GRAPH}/draft`)
    await expectDrawn(page)
    await expect(page.getByTestId("canvas-status")).toContainText(`${STEPS} steps`)
    await expect(page.getByTestId("flow-canvas")).toHaveAttribute("data-editable", "true")
    // No second canvas is drawn alongside.
    await expect(page.getByTestId("graph-canvas")).toHaveCount(0)

    const zoom = await settledZoom(page)

    expect(zoom).toBeGreaterThanOrEqual(0.35)
    expect(Number(await page.getByTestId("flow-canvas").getAttribute("data-fit-zoom"))).toBeCloseTo(
      zoom,
      3,
    )

    await openPanelOn(page, await entryOf())
  })
})

test("the version and diff pages draw the flow canvas, ?canvas=old too", async ({ page }) => {
  await page.goto(`/graphs/${GRAPH}/v/1`)
  await expect(page.getByTestId("flow-canvas")).toBeVisible()
  await expect(page.getByTestId("graph-canvas")).toHaveCount(0)
  await page.goto(`/graphs/${GRAPH}/diff?a=1&b=1`)
  await expect(page.getByTestId("flow-canvas")).toBeVisible()
  await expect(page.getByTestId("graph-canvas")).toHaveCount(0)
  await page.goto(`/graphs/${GRAPH}/v/1?canvas=old`)
  await expect(page.getByTestId("flow-canvas")).toBeVisible()
  await expect(page.getByTestId("graph-canvas")).toHaveCount(0)
})

test("version page: the flow canvas draws v1 and only reads", async ({ page }) => {
  const calls = recordApi(page)

  await page.goto(`/graphs/${GRAPH}/v/1`)
  await expectDrawn(page)
  await expect(page.getByTestId("view-status")).toHaveText(`${STEPS} steps · read-only`)
  // Read-only: no palette, no edit tools, nothing to drag.
  await expect(page.getByTestId("flow-canvas")).not.toHaveAttribute("data-editable", "true")
  await expect(page.getByTestId("flow-palette")).toHaveCount(0)
  await expect(page.getByTestId("flow-undo")).toHaveCount(0)
  await openVersionStepOn(page, await entryOf())
  await page.getByRole("button", { name: "Fit" }).click()
  await display(page, "Show all exits", true)
  await expect(page.getByTestId("flow-canvas")).toHaveAttribute("data-steps", String(STEPS))
  expect(calls.length).toBeGreaterThan(0)
  expect(calls.filter((c) => !c.startsWith("GET "))).toEqual([])
})

test("diff page: the flow canvas draws both sides and only reads", async ({ page }) => {
  const calls = recordApi(page)

  await page.goto(`/graphs/${GRAPH}/diff?a=1&b=1`)
  await expectDrawn(page)
  await expect(page.getByTestId("diff-legend")).toBeVisible()
  await expect(page.getByTestId("flow-palette")).toHaveCount(0)
  await openDrawerOn(page, await entryOf())
  expect(calls.length).toBeGreaterThan(0)
  expect(calls.filter((c) => !c.startsWith("GET "))).toEqual([])
})
