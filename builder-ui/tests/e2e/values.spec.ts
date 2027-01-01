/**
 * Value widgets, against the throwaway backend (scripts/dev-backend.sh). On a draft
 * of open_ticket, without typing a single quote: a SET value as Text, an ACT input as Text
 * (a saved field shown as a chip), automatic duplicate prevention, an SLA as number +
 * unit, reasons as plain chips, a plain-language error from a formula; then a policy row with a text cell, an enum
 * dropdown and the pinned "Otherwise" row. Saved and read back from the API.
 */
import { expect, test } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { objectAt, objectMapAt, objectsAt } from "../unit/support/json"
import { discardDraft, freshDraft, getDraft, saveDraft } from "./support/backend"
import { objectIn } from "./support/builder-readers"
import { openNode } from "./support/canvasHook"
import { pickOption, selectedValue } from "./support/select"
import { openAdvanced } from "./support/settingsNav"

const GRAPH = "open_ticket"
/** The automatic key: the inputs the tool marks as identity (`identity_inputs`), and the traversal. */
const AUTO_KEY =
  "'open:' + input.account.account_id + ':' + ctx.sorted.category + ':' + input.instance_id + ':' + traversal.id"

test.beforeEach(async () => {
  await freshDraft(GRAPH)
})
test.afterAll(() => discardDraft(GRAPH))

test("build values without quotes: SET, ACT inputs, a duration, reason codes, a policy row", async ({
  page,
}) => {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))
  // One rule's subject as plain text, so the policy table has a text cell beside the formulas.
  const fresh = await getDraft(GRAPH)
  const seeded = structuredClone(fresh.spec)
  const sorting = objectsAt(objectIn(seeded, "policies", "sorting").rules, "policies.sorting.rules")

  objectAt(defined(sorting[0], "first rule").then, "rules[0].then").subject = "'GPU memory errors'"
  await saveDraft(GRAPH, fresh, { spec: seeded })
  await page.goto(`/graphs/${GRAPH}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText("step")

  // SET: "Remember [name]"; the value is plain text, quoted for us.
  await openNode(page, "write_details")
  await expect(page.getByTestId("field-set-key-0")).toHaveValue("Details")
  await expect(page.getByTestId("field-set-hint-0")).toContainText("text")
  // A join of text and fields opens as Text with fields; a typed word goes in a Formula.
  await expect(selectedValue(page.getByTestId("field-set-value-0-mode"))).toHaveValue("template")
  await pickOption(page.getByTestId("field-set-value-0-mode"), "formula")
  // A word typed as a formula reads as a plain-language error; the code is only in the tooltip.
  await page.getByTestId("field-set-value-0-show-formula").click()
  await page.getByTestId("field-set-value-0").fill("Broken")
  await expect(page.getByTestId("check-field-set-value-0")).toHaveAttribute("data-check", "invalid")
  await expect(page.getByTestId("check-field-set-value-0")).toContainText("Text values need quotes")
  await expect(page.getByTestId("check-field-set-value-0")).not.toContainText("V005")
  await expect(
    page.getByTestId("check-field-set-value-0").locator('[data-code="V005"]'),
  ).toHaveCount(1)
  await pickOption(page.getByTestId("field-set-value-0-mode"), "text")
  await page.getByTestId("field-set-value-0").fill("Customer's GPU for review")

  // ACT: a saved field shows as a chip, in the scope's words; text needs no quotes.
  await openNode(page, "open")
  await expect(page.getByTestId("field-input-chip-account_id")).toContainText(
    "← Account › Account ID",
  )
  await expect(page.getByTestId("field-input-chip-account_id")).not.toContainText("input.")
  await page.getByTestId("field-input-change-details").click()
  await pickOption(page.getByTestId("field-input-value-details-mode"), "text")
  await page.getByTestId("field-input-value-details").fill("Memory errors reported")
  // Duplicate prevention: the stored key is the author's own; back to automatic.
  await expect(page.getByTestId("field-idempotency_key-summary")).toContainText("Your own rule")
  await page.getByTestId("field-idempotency_key-automatic").click()
  await expect(page.getByTestId("field-idempotency_key-summary")).toContainText("Automatic")
  // Back to automatic, the formula is no longer shown; it is stored.
  await expect(page.getByTestId("field-idempotency_key-source")).toHaveCount(0)
  await expect
    .poll(() =>
      page.evaluate(() => {
        const { __builderCanvas: hook } = window

        if (hook === undefined) throw new Error("Missing the builder canvas hook")

        // The flow canvas's snapshot is the working document, whose spec holds the nodes.
        const snapshot = hook.snapshot()

        if (typeof snapshot !== "object" || snapshot === null || !("spec" in snapshot)) return null

        const { spec } = snapshot

        if (typeof spec !== "object" || spec === null || !("nodes" in spec)) return null

        const { nodes } = spec

        if (typeof nodes !== "object" || nodes === null || !("open" in nodes)) return null

        const node = nodes.open

        if (typeof node !== "object" || node === null || !("idempotency_key" in node)) return null

        return typeof node.idempotency_key === "string" ? node.idempotency_key : null
      }),
    )
    .toBe(AUTO_KEY)

  // HANDOFF: the SLA as number + unit with an echo; reason codes as tags.
  await openNode(page, "handoff_failed")
  await expect(page.getByTestId("field-sla")).toHaveValue("15")
  await expect(selectedValue(page.getByTestId("field-sla-unit"))).toHaveValue("m")
  await page.getByTestId("field-sla").fill("2")
  await pickOption(page.getByTestId("field-sla-unit"), "h")
  await expect(page.getByTestId("field-sla-echo")).toHaveText(
    "a person should pick it up within 2 hours",
  )
  await expect(page.getByTestId("field-reason_codes-tag")).toHaveText(["Ticket refused"])
  await page.getByTestId("field-reason_codes-add").fill("manual review")
  await page.getByTestId("field-reason_codes-add").press("Enter")
  await page.getByRole("button", { name: "Remove Ticket refused" }).click()
  await expect(page.getByTestId("field-reason_codes-tag")).toHaveText(["Manual review"])

  // Validation findings are grouped by node and read in plain words.
  await page.getByRole("button", { name: "Run validation" }).click()
  await expect(page.getByTestId("validation")).toContainText("your unsaved changes")

  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  const saved = await getDraft(GRAPH)
  const nodes = objectMapAt(saved.spec.nodes, "spec.nodes")

  expect(defined(nodes.write_details, "node write_details").set).toEqual({
    "ctx.details": "'Customer\\'s GPU for review'",
  })
  expect(objectAt(defined(nodes.open, "node open").input, "open.input").details).toBe(
    "'Memory errors reported'",
  )
  expect(objectAt(defined(nodes.open, "node open").input, "open.input").account_id).toBe(
    "input.account.account_id",
  )
  expect(defined(nodes.open, "node open").idempotency_key).toBe(AUTO_KEY)
  expect(defined(nodes.handoff_failed, "node handoff_failed").sla).toBe("2h")
  expect(defined(nodes.handoff_failed, "node handoff_failed").reason_codes).toBe(
    "['MANUAL_REVIEW']",
  )

  // Policies: typed cells (text, enum dropdown), a formula behind ƒ, the pinned Otherwise row.
  await page.getByRole("link", { name: "Settings", exact: true }).click()
  await openAdvanced(page, "Policies")
  const table = page.getByTestId("policy-table-sorting")

  await expect(table.getByTestId("policy-otherwise")).toBeVisible()
  await expect(table.getByLabel("rule S1_MEMORY subject", { exact: true })).toHaveValue(
    "GPU memory errors",
  )
  await table.getByLabel("rule S1_MEMORY subject", { exact: true }).fill("Memory fault (urgent)")
  const category = table.getByLabel("rule S1_MEMORY category", { exact: true })

  await expect(selectedValue(category)).toHaveValue("HARDWARE")
  await pickOption(category, "OTHER")
  await expect(table.getByLabel("rule S2_HEAT subject", { exact: true })).toHaveValue(
    "params.subject_heat",
  )
  await expect(page.getByText("If data is missing", { exact: true })).toBeVisible()
  await page.getByTestId("settings-save").click()
  await expect(page.getByTestId("settings-status")).toContainText("Saved")

  const after = await getDraft(GRAPH)
  const rules = objectsAt(
    objectIn(after.spec, "policies", "sorting").rules,
    "policies.sorting.rules",
  )

  expect(defined(rules[0], "first rule").then).toMatchObject({
    subject: "'Memory fault (urgent)'",
    category: "'OTHER'",
  })
  expect(objectAt(defined(rules[1], "second rule").then, "rules[1].then").subject).toBe(
    "params.subject_heat",
  )
  expect(defined(rules[rules.length - 1], "last rule").when).toBe("true")
  expect(errors).toEqual([])
})
