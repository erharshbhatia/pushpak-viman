/**
 * The flow canvas bar's menus: Show a path, Stages and
 * Display open as menus, so a spec opens the menu before it picks or ticks something there.
 */
import { expect, type Page } from "@playwright/test"

/** Show a path by its menu label (a test's title, "Pick a route", "The last test chat") or value ("scenario:0"). */
export async function showPath(page: Page, pick: { label: string } | string): Promise<void> {
  await page.getByTestId("show-path").click()
  const menu = page.getByRole("menu")

  if (typeof pick === "string") await menu.locator(`[data-value="${pick}"]`).click()
  else await menu.getByRole("menuitem", { name: pick.label, exact: true }).click()

  await expect(menu).toHaveCount(0)
}

/** The path shown now, as the old select's value ("" for none, "run", "scenario:0", …). */
export function shownPath(page: Page) {
  return page.getByTestId("show-path")
}

/** Run one item of the Stages menu (Collapse all, Expand all, Re-suggest stages) by its test id. */
export async function stagesAction(
  page: Page,
  testId: "flow-collapse-all" | "flow-expand-all" | "flow-resuggest",
): Promise<void> {
  await page.getByTestId("flow-stages-menu").click()
  await page.getByRole("menu").getByTestId(testId).click()
}

/** The Stages menu's item, for checks on whether it is enabled; closes with Escape. */
export async function stagesItem(
  page: Page,
  testId: "flow-collapse-all" | "flow-expand-all" | "flow-resuggest" | "open-stages-on-path",
) {
  await page.getByTestId("flow-stages-menu").click()
  // Open first: "this item is not there" would hold for a menu that is still closed.
  await expect(page.getByRole("menu")).toBeVisible()

  return page.getByRole("menu").getByTestId(testId)
}

/** Set "Open stages on the path" in the Stages menu. */
export async function openStagesOnPath(page: Page, on: boolean): Promise<void> {
  const item = await stagesItem(page, "open-stages-on-path")
  const checked = (await item.getAttribute("aria-checked")) === "true"

  if (checked !== on) await item.click()

  await page.keyboard.press("Escape")
}

/** Tick or untick one of the Display menu's checkboxes ("Coverage", "Show all exits"). */
export async function display(page: Page, name: string, on: boolean): Promise<void> {
  await page.getByTestId("flow-display").click()
  const item = page.getByRole("menuitemcheckbox", { name, exact: true })
  const checked = (await item.getAttribute("aria-checked")) === "true"

  if (checked !== on) await item.click()

  await page.keyboard.press("Escape")
}
