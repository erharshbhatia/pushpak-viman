/**
 * Drive the library Select (`OptionSelect`) in jsdom the way a user does: click the trigger,
 * then click a choice in the popup list.
 */
import { screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"

/** Open the Select whose trigger is `trigger` and click the choice named `name`. */
export async function pickOption(trigger: HTMLElement, name: string | RegExp): Promise<void> {
  await userEvent.click(trigger)
  await userEvent.click(within(await screen.findByRole("listbox")).getByRole("option", { name }))
}

/** The names of every choice in the Select, read by opening it and closing it with Escape. */
export async function optionNames(trigger: HTMLElement): Promise<string[]> {
  await userEvent.click(trigger)
  const list = await screen.findByRole("listbox")
  const names = within(list)
    .getAllByRole("option")
    .map((option) => option.textContent)

  await userEvent.keyboard("{Escape}")

  return names
}

/** Open the Select whose trigger is `trigger` and return its popup list (close it with Escape). */
export async function openList(trigger: HTMLElement): Promise<HTMLElement> {
  await userEvent.click(trigger)

  return screen.findByRole("listbox")
}
