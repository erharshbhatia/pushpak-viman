/**
 * Drive the library Select (`@/shared/ui/select`, through `OptionSelect`) the way a user
 * does: click the trigger, then click a choice in the popup list.
 */
import { expect, type Locator } from "@playwright/test"

/** A choice by its value (string), or by its visible text. */
export type OptionPick = string | { label: string | RegExp }

function listOf(select: Locator): Locator {
  return select.page().getByRole("listbox")
}

/** Open the Select whose trigger is `select` and pick `option`; waits for the list to close. */
export async function pickOption(select: Locator, option: OptionPick): Promise<void> {
  await select.click()

  const list = listOf(select)
  const item =
    typeof option === "string"
      ? list.locator(`[role="option"][data-value=${JSON.stringify(option)}]`)
      : list.getByRole("option", { name: option.label, exact: true })

  await item.click()
  await expect(list).toHaveCount(0)
}

/** Open the Select and return its choices; call `closeOptions` when done reading them. */
export async function openOptions(select: Locator): Promise<Locator> {
  await select.click()

  const list = listOf(select)

  await expect(list).toBeVisible()

  return list.getByRole("option")
}

/** Close an open Select list without picking. */
export async function closeOptions(select: Locator): Promise<void> {
  await select.page().keyboard.press("Escape")
  await expect(listOf(select)).toHaveCount(0)
}

/** The texts of every choice in the Select, read by opening and closing it. */
export async function optionTexts(select: Locator): Promise<string[]> {
  const options = await openOptions(select)
  const texts = await options.allTextContents()

  await closeOptions(select)

  return texts
}

/** Base UI's hidden form input beside the trigger; its value is the chosen choice's value. */
export function selectedValue(select: Locator): Locator {
  return select.locator("xpath=following-sibling::input[@aria-hidden='true'][1]")
}
