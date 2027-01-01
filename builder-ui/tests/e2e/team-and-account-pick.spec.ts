/**
 * A field of a saved list's first record is one pick in an input's picker (no "first item" plus
 * field steps), and the hand-off team is picked from every team the engine lists, by its title.
 * Throwaway copy of `emergency` with a list of instances looked up before its ticket
 * (`tests/e2e/support/throwaway.ts`); every other draft is left unchanged.
 */
import { expect, test } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { objectAt, objectMapAt } from "../unit/support/json"
import { openNode } from "./support/canvasHook"
import { optionTexts, pickOption, selectedValue } from "./support/select"
import { discard, draftOf, otherDrafts, seed, version, type Json } from "./support/throwaway"

const GRAPH = "e2e_team_account"
let others: Map<string, string>

/** `emergency` v1 that also looks up the account's instances and names the first in the ticket. */
async function withInstances(): Promise<Json> {
  const spec = structuredClone((await version("emergency")).spec)
  const nodes = objectMapAt(spec.nodes, "spec.nodes")
  const ticket = defined(nodes.open_urgent_ticket, "node open_urgent_ticket")

  objectAt(spec.context, "spec.context").instances = {
    type: "list<gpucloud.Instance>",
    source: "ENTERPRISE",
  }
  objectAt(defined(nodes.find_contact, "node find_contact").edges, "find_contact.edges").next =
    "list_instances"
  objectAt(spec.nodes, "spec.nodes").list_instances = {
    type: "FETCH",
    calls: {
      instances: {
        tool: "instances.list",
        input: { account_id: "ctx.account.account_id" },
        save_as: "ctx.instances",
      },
    },
    edges: { next: "open_urgent_ticket", error: "call_person" },
  }
  objectAt(ticket.input, "open_urgent_ticket.input").instance_id = "ctx.instances[0].instance_id"

  return spec
}

test.beforeAll(async () => {
  others = await otherDrafts(GRAPH)
  await seed(GRAPH, await withInstances())
})
test.afterAll(async () => {
  await discard(GRAPH)
  expect(await otherDrafts(GRAPH)).toEqual(others)
})

test("the first record’s id is one pick and the team comes from the engine’s list", async ({
  page,
}) => {
  const errors: string[] = []

  page.on("pageerror", (e) => errors.push(e.message))
  await page.goto(`/graphs/${GRAPH}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText("step")

  // 1. The first instance's ID: shown in words, and offered directly when the input is changed.
  await openNode(page, "open_urgent_ticket")
  await expect(page.getByTestId("field-input-chip-instance_id")).toContainText(
    "First instance › Instance ID",
  )
  await page.getByTestId("field-input-change-instance_id").click()
  const instance = page
    .getByTestId("node-panel")
    .getByRole("combobox", { name: "Instance ID", exact: true })

  await expect(instance).toHaveText(/First instance › Instance ID/)
  await expect(selectedValue(instance)).toHaveValue("ctx.instances[0].instance_id")

  // 2. The team: every configured team by its title; no "Another team…" while the list is there.
  await openNode(page, "call_person_with_ticket")
  const team = page.getByTestId("field-queue")

  const teams = (await optionTexts(team)).join(" | ")

  expect(teams).toContain("Site safety team")
  expect(teams).toContain("GPU support")
  expect(teams).toContain("Compute operations")
  expect(teams).toContain("Support desk")
  expect(teams).not.toContain("Another team")
  await pickOption(team, "compute_operations")
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  expect(
    defined(
      objectMapAt((await draftOf(GRAPH)).spec.nodes, "spec.nodes").call_person_with_ticket,
      "node call_person_with_ticket",
    ).queue,
  ).toBe("compute_operations")

  expect(errors).toEqual([])
})
