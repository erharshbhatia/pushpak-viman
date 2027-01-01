/**
 * Settings in plain words: an Ask / Look up / Decide step shows no formula, field path or
 * snake_case id by default; "Show formula" reveals the raw input; rules are one-line rows that
 * open on click. Against the throwaway backend (E2E_ENGINE_API).
 */
import { expect, test, type Page } from "@playwright/test"

import { discardDraft, freshDraft } from "./support/backend"
import { focusNode } from "./support/canvasHook"

const GRAPHS = ["check_slowdown", "restart_instance"]

test.beforeEach(async () => {
  for (const g of GRAPHS) await freshDraft(g)
})
test.afterAll(async () => {
  for (const g of GRAPHS) await discardDraft(g)
})

async function openNode(page: Page, graph: string, nodeId: string): Promise<void> {
  await page.goto(`/graphs/${graph}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText("step")
  await focusNode(page, nodeId)
  await expect(page.getByTestId("node-panel")).toHaveAttribute("data-node-id", nodeId)
}

const DEVELOPER = /syntax OK|\bctx\.|\b[a-z]+_[a-z0-9_]+\b|Type: string|later nodes|subgraph/

for (const [graph, node, kind] of [
  ["check_slowdown", "ask_job", "Ask"],
  ["restart_instance", "load_instances", "Look up"],
  ["check_slowdown", "find_pattern", "Decide"],
] as const) {
  test(`${kind} step shows no formula or id by default`, async ({ page }) => {
    await openNode(page, graph, node)
    const panel = page.getByTestId("node-panel")
    const text = await panel.innerText()

    expect(text.match(new RegExp(DEVELOPER, "g")) ?? []).toEqual([])
    await expect(panel.locator("textarea.cel")).toHaveCount(0)
  })
}

test("Show formula reveals the raw formula", async ({ page }) => {
  await openNode(page, "check_slowdown", "find_pattern")
  const panel = page.getByTestId("node-panel")

  await page.getByTestId("rule-0-toggle").click()
  await expect(panel.locator("textarea.cel")).toHaveCount(0)
  await page.getByTestId("rule-0-when-edit-expression").click()
  await expect(panel.locator("textarea.cel").first()).toBeVisible()
  await expect(panel.locator("textarea.cel").first()).toHaveValue(/ctx\./)
})

test("Decide rules are one-line rows that open on click", async ({ page }) => {
  await openNode(page, "check_slowdown", "find_pattern")
  const rule = page.getByTestId("rule-0")

  await expect(rule).toHaveAttribute("data-open", "false")
  await expect(rule).toContainText("When")
  const collapsed = (await page.getByTestId("node-panel").boundingBox())?.height ?? 0

  // Collapsed rows keep the panel well under 1,500px.
  expect(collapsed).toBeLessThan(1500)
  await page.getByTestId("rule-0-toggle").click()
  await expect(rule).toHaveAttribute("data-open", "true")
  await expect(
    page.getByTestId("rule-0-when-builder").or(page.getByTestId("rule-0-when-custom")),
  ).toBeVisible()
  const expanded = (await page.getByTestId("node-panel").boundingBox())?.height ?? 0

  expect(expanded).toBeGreaterThan(collapsed)
  await expect(page.getByTestId("node-panel")).not.toContainText(/\bctx\./)
})
