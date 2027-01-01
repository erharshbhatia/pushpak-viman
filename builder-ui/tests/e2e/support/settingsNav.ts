/**
 * The Settings page is one page with three blocks and Advanced. Sections that were tabs
 * now live under Advanced, each a collapsed `<details>`; the summaries of saved information,
 * types, prompts and policies open their editors with "Edit here".
 */
import { expect, type Page } from "@playwright/test"

const SECTIONS = {
  Params: { id: "advanced-params", edit: false },
  Responses: { id: "advanced-responses", edit: false },
  Interface: { id: "advanced-interface", edit: true }, // worked out from the cards
  Defaults: { id: "advanced-defaults", edit: false },
  Requires: { id: "advanced-requires", edit: false },
  Context: { id: "advanced-context", edit: true },
  Types: { id: "advanced-types", edit: true },
  Prompts: { id: "advanced-prompts", edit: true },
  Policies: { id: "advanced-policies", edit: true },
} as const

export type AdvancedSection = keyof typeof SECTIONS

async function openDetails(page: Page, testId: string): Promise<void> {
  const details = page.getByTestId(testId)

  if ((await details.getAttribute("open")) === null)
    await details.locator("summary").first().click()

  await expect(details).toHaveAttribute("open", "")
}

/** Open Settings → Advanced → `section` (and its editor, for the summaries). */
export async function openAdvanced(page: Page, section: AdvancedSection): Promise<void> {
  const { id, edit } = SECTIONS[section]

  await openDetails(page, "settings-advanced")
  await openDetails(page, id)
  const toggle = page.getByTestId(`${id}-edit`)

  if (edit && (await toggle.textContent()) === "Edit here") await toggle.click()
}
