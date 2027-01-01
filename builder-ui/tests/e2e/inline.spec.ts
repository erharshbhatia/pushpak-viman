/**
 * Inline create and safe editing, on a fresh draft of emergency@1 against the
 * throwaway backend, without leaving the canvas:
 *
 * 1. a RESPOND node's message is the field: edited in place with field completion of a
 *    typed slot, and a Hindi translation on its language tab;
 * 2. a context slot created from an ACT's advanced `save_as` (type from the tool's output);
 * 3. a node renamed with its edges, the prompt-expiry reference and the scenario cursors;
 * 4. a node deleted with its incoming edge reconnected (and the node it left marked);
 * 5. save, reload, and the document validates clean.
 */
import { expect, test } from "@playwright/test"

import { objectAt } from "../unit/support/json"
import { discardDraft, freshDraft, getDraft } from "./support/backend"
import { openNode } from "./support/canvasHook"
import { pickOption, selectedValue } from "./support/select"
import { openAdvanced } from "./support/settingsNav"

const GRAPH = "emergency"

/** Open a `<details>` (in the page). */
const openDetails = (d: Element) => {
  if (!(d instanceof HTMLDetailsElement)) throw new Error("not a details")

  d.open = true
}

test.beforeEach(async () => {
  await freshDraft(GRAPH)
})
test.afterEach(() => discardDraft(GRAPH))

test("inline create, rename with refactor and delete with reconnect", async ({ page }) => {
  test.setTimeout(150_000)
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))
  await page.goto(`/graphs/${GRAPH}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText("14 steps")

  // 1. The message is the field: edited in place, with completion; a Hindi tab.
  await openNode(page, "tell_still_calling")
  await expect(page.getByTestId("field-message-new")).toHaveCount(0)
  // Details are chips from the Insert menu, never typed as a template.
  const template = page.getByTestId("field-message-editor-text")

  await expect(template).toBeVisible()
  await template.fill("Still calling. Ticket ")
  await page.getByTestId("insert-detail-open").click()
  await page
    .getByTestId("insert-detail-item")
    .filter({ hasText: /^Ticket › Ticket ID$/ })
    .click()
  await page.keyboard.type(".")
  await expect(template.getByTestId("detail-chip")).toHaveText(["Ticket › Ticket ID"])
  await expect(template).toHaveText("Still calling. Ticket Ticket › Ticket ID.")
  await page.getByTestId("field-message-lang-hi").click()
  await template.fill("अभी जोड़ रहे हैं।")
  // Translate drafts the languages still empty from the English.
  await expect(page.getByTestId("field-message-translate")).toBeEnabled()
  await expect(page.getByTestId("node-panel")).toBeVisible()
  // The existing message of another node is editable in place too.
  await openNode(page, "tell_ticket")
  await expect(page.getByTestId("field-message-editor-text")).not.toHaveText("")

  // 2. A slot from the advanced save_as: the type comes from the tool's output, the source from ACT.
  await openNode(page, "open_urgent_ticket")
  await page.getByTestId("more-options").evaluate(openDetails)
  await page.getByTestId("field-save_as").fill("ctx.raised")
  await expect(page.getByTestId("field-save_as-slot-proposal")).toContainText(
    "gpucloud.Ticket · ENTERPRISE",
  )
  await page.getByTestId("field-save_as-create-slot").click()
  await expect(page.getByTestId("field-save_as-create-slot")).toHaveCount(0)
  await page.getByTestId("field-save_as").fill("ctx.ticket")

  // 3. Rename ask_place (edges in from safety_first, scenario cursors) to ask_where.
  // The id lives under More options › For developers: the header shows only the name.
  await openNode(page, "ask_place")
  await page.getByTestId("more-options").evaluate(openDetails)
  await page.getByTestId("node-developer").evaluate(openDetails)
  await page.getByTestId("node-rename").click()
  await page.getByTestId("node-rename-input").fill("safety_first")
  await expect(page.getByTestId("node-rename-problem")).toContainText("already exists")
  await page.getByTestId("node-rename-input").fill("Ask Where")
  await expect(page.getByTestId("node-rename-problem")).toContainText("lowercase")
  await page.getByTestId("node-rename-input").fill("ask_where")
  await page.getByTestId("node-rename-apply").click()
  await expect(page.getByTestId("node-panel")).toHaveAttribute("data-node-id", "ask_where")
  await openNode(page, "safety_first")
  await expect(
    selectedValue(page.getByTestId("node-exits").getByRole("combobox").first()),
  ).toHaveValue("ask_where")

  // 4. Delete tell_ticket (open_urgent_ticket's confirmed edge points at it): reconnect it.
  await openNode(page, "tell_ticket")
  await page.getByTestId("node-delete").click()
  const dialog = page.getByTestId("delete-reconnect")

  await expect(dialog).toContainText("1 step leads here")
  await expect(dialog).not.toContainText("open_urgent_ticket")
  await pickOption(page.getByTestId("delete-reconnect-target"), "call_person_with_ticket")
  await page.getByTestId("delete-reconnect-apply").click()
  await expect(page.getByTestId("node-panel")).toHaveCount(0)
  // The step whose way out was sent elsewhere is marked changed, saying why (on the flow canvas).
  const reconnected = page.locator(
    '[data-testid="flow-canvas"] .react-flow__node[data-id="open_urgent_ticket"] .fnode',
  )

  await expect(reconnected).toHaveAttribute("data-diff", "changed")
  await expect(reconnected).toHaveAttribute("title", /now goes to/)

  // 5. Save, reload, validate clean.
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  const saved = await getDraft(GRAPH)
  const nodes = objectAt(saved.spec.nodes, "spec.nodes")
  const texts = objectAt(
    objectAt(objectAt(saved.spec.responses, "spec.responses").still_calling, "still_calling").text,
    "still_calling.text",
  )

  expect(objectAt(nodes.tell_still_calling, "tell_still_calling").message).toBe("still_calling")
  expect(objectAt(texts.en, "still_calling.text.en").default).toBe(
    "Still calling. Ticket {{ ctx.ticket.ticket_id }}.",
  )
  expect(objectAt(texts.hi, "still_calling.text.hi").default).toBe("अभी जोड़ रहे हैं।")
  expect(objectAt(saved.spec.context, "spec.context").raised).toEqual({
    type: "gpucloud.Ticket",
    source: "ENTERPRISE",
    freshness: null,
    pii: false,
  })
  expect(nodes.ask_place).toBeUndefined()
  expect(nodes.tell_ticket).toBeUndefined()
  expect(objectAt(nodes.safety_first, "safety_first").edges).toEqual({ next: "ask_where" })
  expect(objectAt(nodes.ask_where, "ask_where").edges).toEqual({
    next: "find_contact",
    timeout: "no_place",
    exhausted: "no_place",
  })
  expect(objectAt(nodes.open_urgent_ticket, "open_urgent_ticket").edges).toEqual({
    failed: "call_person",
    unknown: "call_person",
    confirmed: "call_person_with_ticket",
  })
  expect(JSON.stringify(saved.scenarios)).not.toContain('"ask_place"')
  expect(JSON.stringify(saved.scenarios)).toContain('"cursor":"ask_where"')

  await page.reload()
  await expect(page.getByTestId("canvas-status")).toContainText("13 steps")
  await openNode(page, "ask_where")
  await page.getByRole("button", { name: "Run validation" }).click()
  await expect(page.getByTestId("validation")).toContainText("✓ Ready")
  expect(errors).toEqual([])
})

test("subgraph helpers and the type builder", async ({ page }) => {
  const graph = "diagnose_gpu_issue"

  await freshDraft(graph)

  try {
    await page.goto(`/graphs/${graph}/draft`)
    await expect(page.getByTestId("canvas-status")).toContainText("step")
    await openNode(page, "open_ticket")
    // A ready-made flow by its title; its inputs as chips; what it gives back, saved automatically.
    await expect(selectedValue(page.getByTestId("field-graph"))).toHaveValue("open_ticket")
    await expect(page.getByTestId("field-graph")).toHaveText("Open a support ticket")
    await expect(page.getByTestId("field-input-chip-account")).toContainText("Account")
    await expect(page.getByTestId("subflow-outputs")).toContainText("Ticket ID")
    await expect(page.getByTestId("node-panel")).not.toContainText("@1")
    // Advanced: all outputs in one new value; the slot and a matching local type are declared.
    await page.getByTestId("more-options").evaluate(openDetails)
    await page.getByTestId("field-save_as").fill("ctx.raised")
    await page.getByTestId("field-save_as-create-slot").click()
    await expect(page.getByTestId("field-save_as-create-slot")).toHaveCount(0)

    // The type builder in Settings → Context: list of an enum, values as chips.
    await page.getByRole("link", { name: "Settings", exact: true }).click()
    await openAdvanced(page, "Context")
    const row = page
      .getByTestId("context-table")
      .locator("tr", { has: page.locator('input[value="instance_id"]') })

    await pickOption(row.getByLabel("type", { exact: true }), "enum")
    await row.getByLabel("type enum value").fill("A100, H100")
    await row.getByLabel("type enum value").press("Enter")
    await row.getByLabel("type list of").check()
    await page.getByTestId("save-draft").click()
    await expect(page.getByTestId("dirty-state")).toHaveText("Saved")

    const saved = await getDraft(graph)
    const step = objectAt(objectAt(saved.spec.nodes, "spec.nodes").open_ticket, "open_ticket")

    expect(objectAt(step.input, "step.input").account).toBe("ctx.account")
    expect(step.save_as).toBe("ctx.raised")
    const context = objectAt(saved.spec.context, "spec.context")

    expect(context.raised).toMatchObject({ type: "local.Raised", source: "COMPUTED" })
    // (JSONB does not keep key order.)
    const raised = objectAt(objectAt(saved.spec.types, "spec.types").Raised, "types.Raised")

    expect(Object.keys(objectAt(raised.fields, "types.Raised.fields")).toSorted()).toEqual([
      "status",
      "ticket_id",
    ])
    expect(objectAt(context.instance_id, "instance_id").type).toBe("list<enum[A100, H100]>")
  } finally {
    await discardDraft(graph)
  }
})
