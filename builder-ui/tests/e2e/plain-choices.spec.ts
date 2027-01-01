/**
 * How a finish step ends and the team a hand-off goes to are picked
 * from lists in plain words, never typed as a code (the account's id: `team-and-account-pick.spec.ts`).
 * Throwaway copy of `emergency` (`tests/e2e/support/throwaway.ts`); every other draft is left unchanged.
 */
import { expect, test } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { objectMapAt } from "../unit/support/json"
import { openNode } from "./support/canvasHook"
import { optionTexts, pickOption, selectedValue } from "./support/select"
import { discard, draftOf, otherDrafts, seedCopy } from "./support/throwaway"

const GRAPH = "e2e_plain_choices"
let others: Map<string, string>

test.beforeAll(async () => {
  others = await otherDrafts(GRAPH)
  await seedCopy(GRAPH, "emergency")
})
test.afterAll(async () => {
  await discard(GRAPH)
  expect(await otherDrafts(GRAPH)).toEqual(others)
})

test("ending and team are dropdowns in plain words", async ({ page }) => {
  const errors: string[] = []

  page.on("pageerror", (e) => errors.push(e.message))
  await page.goto(`/graphs/${GRAPH}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText("step")

  // 1. How a finish step ends: a list of endings, a new one named in words.
  await openNode(page, "done_handled")
  const ending = page.getByTestId("field-outcome")

  await expect(ending).toHaveAttribute("aria-haspopup", "listbox")
  await expect(selectedValue(ending)).toHaveValue("HANDLED")
  const endings = await optionTexts(ending)

  expect(endings).toContain("Handled")
  expect(endings).toContain("Expired")
  await pickOption(ending, "__other__")
  await page.getByTestId("field-outcome-new").fill("Sent to floor team")
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  const nodes = objectMapAt((await draftOf(GRAPH)).spec.nodes, "spec.nodes")

  expect(defined(nodes.done_handled, "node done_handled").outcome).toBe("SENT_TO_FLOOR_TEAM")

  // 2. The team: every team the engine lists is offered by its title; none is typed.
  await openNode(page, "call_person_with_ticket")
  const team = page.getByTestId("field-queue")

  await expect(team).toHaveAttribute("aria-haspopup", "listbox")
  await expect(selectedValue(team)).toHaveValue("site_safety")
  const teams = (await optionTexts(team)).join(" | ")

  expect(teams).toContain("GPU support")
  expect(teams).not.toContain("Another team")
  await pickOption(team, "gpu_support")
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  expect(
    defined(
      objectMapAt((await draftOf(GRAPH)).spec.nodes, "spec.nodes").call_person_with_ticket,
      "node call_person_with_ticket",
    ).queue,
  ).toBe("gpu_support")

  expect(errors).toEqual([])
})
