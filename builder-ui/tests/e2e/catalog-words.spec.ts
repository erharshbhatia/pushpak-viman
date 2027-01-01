/**
 * Catalog words everywhere, against the throwaway backend.
 *
 * The seeded flow: the account is noted, a check runs; the check's "no record" refusal leads to a
 * lookup of the open ticket (a value saved on that path only), its success to a new ticket; that
 * is followed by a wait for updates and two splits on the update's status.
 *
 * 1. The action is picked by title from a grouped, searchable list; typing never stores a tool.
 * 2. Inputs read with the catalog's titles and help; only values saved before the ticket is opened are
 *    filled in; the refusal path's lookup is never offered by itself.
 * 3. The split lists its cases and its field in words, and its selects stay inside the panel.
 * 4. A condition picks values by their labels and reads back in words.
 * 5. A split with no conditions makes its exactly 1 / otherwise routes from one pick of a list.
 */
import { expect, test } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { objectAt, objectMapAt, readJsonBody } from "../unit/support/json"
import { API, discardDraft, getDraft, saveDraft, parseDraftOut } from "./support/backend"
import { openNode } from "./support/canvasHook"
import { closeOptions, openOptions, pickOption } from "./support/select"

/** The same editors on both canvases (the flow canvas opens them in its side column). */
const GRAPH = "e2e_catalog_words"

async function seed(): Promise<void> {
  await discardDraft(GRAPH)
  const created = await fetch(`${API}/drafts`, {
    method: "POST",
    headers: { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" },
    body: JSON.stringify({ graph_id: GRAPH, kind: "ROOT" }),
  })

  if (!created.ok) throw new Error(`create draft: HTTP ${created.status}`)

  const draft = parseDraftOut(await readJsonBody(created))

  await saveDraft(GRAPH, draft, {
    spec: {
      ...draft.spec,
      graph: {
        ...objectAt(draft.spec.graph, "spec.graph"),
        title: "Catalog words",
        connectors: ["gpucloud", "fixture"],
      },
      entry: "note_account",
      context: {
        account_id: { type: "string", source: "CUSTOMER" },
        check: { type: "gpucloud.InstanceHealth", source: "ENTERPRISE" },
        get_the_open_ticket: { type: "gpucloud.Ticket", source: "ENTERPRISE" },
        maintenance_update: { type: "fixture.MaintenanceUpdate", source: "ENTERPRISE" },
        tickets: { type: "list<gpucloud.Ticket>", source: "ENTERPRISE" },
      },
      nodes: {
        note_account: {
          type: "SET",
          set: { "ctx.account_id": "'AK-1001'" },
          edges: { next: "check" },
        },
        check: {
          type: "FETCH",
          calls: {
            lookup: {
              tool: "instances.get_health",
              input: { account_id: "ctx.account_id", instance_id: "'gpu-nil-01'" },
              save_as: "ctx.check",
            },
          },
          edges: { next: "file_ticket", "business_error.NOT_FOUND": "get_open", error: "done" },
        },
        get_open: {
          type: "FETCH",
          calls: {
            lookup: {
              tool: "tickets.get",
              input: { account_id: "ctx.account_id", ticket_id: "'TCK-000001'" },
              save_as: "ctx.get_the_open_ticket",
            },
          },
          edges: { next: "count_tickets", error: "done" },
        },
        count_tickets: {
          type: "SET",
          set: { "ctx.tickets": "[ctx.get_the_open_ticket]" },
          edges: { next: "route_count" },
        },
        route_count: { type: "BRANCH", edges: { next: [{ to: "done" }] } },
        file_ticket: { type: "ACT", edges: { confirmed: "wait_for_update" } },
        wait_for_update: {
          type: "WAIT_EVENT",
          source: "maintenance",
          key: "'D1'",
          save_as: "ctx.maintenance_update",
          edges: { next: "route_status" },
        },
        route_status: {
          type: "BRANCH",
          switch: "ctx.maintenance_update.status",
          edges: {
            ENGINEER_ASSIGNED: "tell_engineer_assigned_to_your_ticket_and_on_the_way",
            default: "done",
          },
        },
        route_resolved: {
          type: "BRANCH",
          edges: {
            next: [{ when: "ctx.maintenance_update.status == 'DONE'", to: "done" }, { to: "done" }],
          },
        },
        tell_engineer_assigned_to_your_ticket_and_on_the_way: {
          type: "COMPLETE",
          outcome: "ASSIGNED",
        },
        done: { type: "COMPLETE", outcome: "DONE" },
      },
      responses: {},
    },
  })
}

test.beforeEach(seed)
test.afterAll(() => discardDraft(GRAPH))

test(`actions by title, inputs in catalog words, auto-fill only from the path, splits and conditions in labels`, async ({
  page,
}) => {
  test.setTimeout(120_000)
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))
  await page.goto(`/graphs/${GRAPH}/draft`)
  await expect(page.getByTestId("canvas-status")).toBeVisible()
  const panel = page.getByTestId("node-panel")

  // 1. The action picker: grouped by system and area, titles and descriptions, no codes.
  await openNode(page, "file_ticket")
  const tool = page.getByTestId("field-tool")

  await tool.click()
  const options = page.getByTestId("field-tool-options")

  await expect(options).toBeVisible()
  await expect(options).toContainText("Gpucloud · Support")
  await expect(options).toContainText("Open a support ticket")
  await expect(options).toContainText("Opens a ticket for the support engineers")
  await expect(options).not.toContainText("tickets.")
  await expect(options).not.toContainText("WRITE_")
  await expect(options).not.toContainText("gpucloud ·")
  // Lookups are not offered for an action.
  await expect(options).not.toContainText("Check a support ticket")
  await page.screenshot({ path: "test-results/catalog-words-tool-picker.png" })
  // Typing searches; a word that names no action stores nothing.
  await tool.fill("ticketx")
  await expect(page.getByText("No action matches “ticketx”.")).toBeVisible()
  await tool.press("Enter")
  // Escape closes the list, not the panel.
  await tool.press("Escape")
  await expect(panel).toBeVisible()
  await expect(tool).toHaveAttribute("data-value", "")
  await tool.click()
  await tool.fill("open support")
  await expect(page.getByTestId("field-tool-option")).toHaveCount(1)
  await tool.press("Enter")
  await expect(tool).toHaveValue("Open a support ticket")
  await expect(tool).toHaveAttribute("data-value", "tickets.create")
  await expect(page.getByTestId("field-tool-info")).toContainText("Changes something in Gpucloud")
  await expect(page.getByTestId("field-tool-info")).toContainText(
    "needs Account ID, Category, Details",
  )

  // 2. Inputs: catalog titles and help; auto-fill only from what is saved before the ticket.
  await expect(page.getByTestId("field-input-row-account_id")).toContainText("Account ID")
  await expect(page.getByTestId("field-input-row-details")).toContainText("Details")
  await expect(page.getByTestId("field-input-help-details")).toHaveText(
    "What happened and what was checked.",
  )
  await expect(page.getByTestId("field-input-row-category")).toContainText("Category")
  await expect(page.getByTestId("field-input-chip-account_id")).toContainText(
    "Account ID (automatic)",
  )
  await expect(page.getByTestId("field-input-chip-instance_id")).toContainText(
    "Check › Instance ID (automatic)",
  )
  // The open ticket's category and subject are saved only on the "no record" path: never taken by
  // themselves.
  await expect(page.getByTestId("field-input-chip-category")).toHaveCount(0)
  await expect(page.getByTestId("field-input-chip-subject")).toHaveCount(0)
  await expect(page.getByTestId("field-input-missing")).toContainText("Subject")
  await page.screenshot({ path: "test-results/catalog-words-inputs.png" })
  // Giving it from a saved value: the refusal path's lookup is not offered (only under "More fields").
  await pickOption(page.getByTestId("field-input-value-subject-mode"), "field")
  const picker = page.getByTestId("field-input-value-subject")
  const fields = await openOptions(picker)

  await expect(fields.filter({ hasText: "Get the open ticket" })).toHaveCount(0)
  await expect(fields.filter({ hasText: /^Open ticket/ })).toHaveCount(0)
  await expect(fields.filter({ hasText: "More fields" })).toHaveCount(1)
  await expect(
    page.getByRole("listbox").getByRole("group", { name: "From the conversation" }),
  ).toHaveCount(1)
  // The action's own result is not offered as its own input.
  await expect(fields.filter({ hasText: /^File ticket ›/ })).toHaveCount(0)
  await closeOptions(picker)
  // The way of giving a value: formula and the like sit under "Advanced".
  const subjectMode = page.getByTestId("field-input-value-subject-mode")

  await openOptions(subjectMode)
  await expect(
    page
      .getByRole("listbox")
      .getByRole("group", { name: "Advanced" })
      .getByRole("option", { name: "Formula" }),
  ).toHaveCount(1)
  await closeOptions(subjectMode)
  // An input with a set of values lists them in words.
  await pickOption(page.getByTestId("field-input-value-category-mode"), "text")
  const category = page.getByTestId("field-input-value-category")

  await expect(await openOptions(category)).toContainText(["Hardware", "Performance"])
  await closeOptions(category)
  // (The duplicate-prevention key and the status-update reference are other tasks' panels.)
  const inputs = page.getByTestId("field-input")

  await expect(inputs).not.toContainText("ctx.")
  await expect(inputs).not.toContainText("HARDWARE")

  // 3. The split: field and cases in words; nothing past the panel's right edge.
  await openNode(page, "route_status")
  await expect(page.getByTestId("branch-switch-field")).toHaveText("Maintenance update › Status")
  await expect(page.getByTestId("branch-switch-type")).toContainText(
    "Maintenance update › Status: one of 6 values",
  )
  await expect(page.getByTestId("branch-case-ENGINEER_ASSIGNED-name")).toHaveText(
    "Engineer assigned →",
  )
  await expect(page.getByTestId("branch-case-DONE-name")).toHaveText("Finished →")
  await expect(page.getByTestId("branch-remaining")).toContainText("Planned")
  await expect(panel).not.toContainText("ctx.")
  await expect(panel).not.toContainText("ENGINEER_ASSIGNED")
  await page.screenshot({ path: "test-results/catalog-words-branch.png" })
  const box = await panel.boundingBox()
  const past: string[] = []

  for (const select of await panel.locator(".branch-routing").getByRole("combobox").all()) {
    const at = await select.boundingBox()

    if (!box || !at || at.width === 0) continue

    if (at.x + at.width > box.x + box.width + 1)
      past.push((await select.getAttribute("data-testid")) ?? "?")
  }

  expect(past, "split selects past the panel").toEqual([])

  // 4. A condition: the field and its values in words, and the sentence it reads as.
  await openNode(page, "route_resolved")
  await expect(page.getByTestId("branch-when-0-rule-0-field")).toHaveText(
    "Maintenance update › Status",
  )
  await expect(page.getByTestId("branch-when-0-rule-0-value")).toHaveText("Finished")
  await expect(page.getByTestId("branch-when-0-preview")).toHaveText(
    "if Maintenance update › Status is “Finished”",
  )
  await pickOption(page.getByTestId("branch-when-0-rule-0-value"), {
    label: "Fault found",
  })
  await expect(page.getByTestId("branch-when-0-preview")).toHaveText(
    "if Maintenance update › Status is “Fault found”",
  )
  await expect(panel).not.toContainText("ctx.")

  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  const nodes = objectMapAt((await getDraft(GRAPH)).spec.nodes, "spec.nodes")

  expect(nodes.file_ticket).toMatchObject({
    tool: "tickets.create",
    input: { account_id: "ctx.account_id", instance_id: "ctx.check.instance_id" },
  })
  expect(
    objectAt(defined(nodes.file_ticket, "node file_ticket").input, "file_ticket.input").subject ??
      "",
  ).toBe("")
  expect(JSON.stringify(nodes.route_resolved)).toContain(
    "ctx.maintenance_update.status == 'FAULT_FOUND'",
  )
  expect(errors).toEqual([])
})

test(`a split made from how many items a list has`, async ({ page }) => {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))
  await page.goto(`/graphs/${GRAPH}/draft`)
  await expect(page.getByTestId("canvas-status")).toBeVisible()
  await openNode(page, "route_count")
  const preset = page.getByTestId("branch-count-preset")

  await expect(preset).toContainText("Or split by how many items")
  await expect(page.getByTestId("branch-count-make")).toBeDisabled()
  await pickOption(page.getByTestId("branch-count-field"), { label: "Tickets" })
  await page.getByTestId("branch-count-make").click()
  await expect(page.getByTestId("branch-when-0-preview")).toContainText("Tickets")
  await expect(page.getByTestId("branch-when-0-preview")).toContainText("1")
  await expect(preset).toHaveCount(0)
  await page.screenshot({ path: "test-results/catalog-words-count-preset.png" })
  await expect(page.getByTestId("branch-route-1")).toHaveCount(0)
  await pickOption(page.getByTestId("branch-route-0-target"), "done")
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  const nodes = objectMapAt((await getDraft(GRAPH)).spec.nodes, "spec.nodes")
  const routes = JSON.stringify(nodes.route_count)

  expect(routes).toContain("size(ctx.tickets) == 1")
  expect(routes).not.toContain(">= 2")
  expect(errors).toEqual([])
})
