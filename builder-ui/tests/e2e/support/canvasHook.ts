/**
 * Selecting a step through the canvas test hook (`window.__builderCanvas`, installed by
 * `src/shared/lib/canvas-test-hook.ts` in dev builds), as a click on its card would.
 */
import { expect, type Page } from "@playwright/test"

/** Bring a step into view and select it; does nothing while no canvas has installed the hook. */
export async function focusNode(page: Page, nodeId: string): Promise<void> {
  await page.evaluate((id) => {
    const { __builderCanvas: hook } = window

    hook?.focus(id)
  }, nodeId)
}

/** Select a step (as a click would) and wait for its editor panel to show it. */
export async function openNode(page: Page, nodeId: string): Promise<void> {
  await focusNode(page, nodeId)
  await expect(page.getByTestId("node-panel")).toHaveAttribute("data-node-id", nodeId)
}
