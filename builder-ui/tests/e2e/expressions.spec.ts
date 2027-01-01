/**
 * Expression coverage, against the throwaway backend
 * (scripts/dev-backend.sh; E2E_ENGINE_API names it). Without typing CEL:
 *
 * 1. diagnose_gpu_issue: a stored "has an item where" route opens as rows; build a new route with an
 *    "any item where" row, a regex-preset row, a within row and a time row; validate clean; the
 *    saved route opens with its pattern named.
 * 2. resolution_check: the stored list values open as helpers; build a list-helper value.
 * 3. emergency: the stored join, first item and if/then/else open in their friendly forms;
 *    build an if/then/else value; apply the COLLECT "Mobile number" preset; validate clean.
 */
import { expect, test, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"
import { type JsonObject } from "@/shared/lib/json"

import { listAt, objectAt, objectMapAt } from "../unit/support/json"
import { discardDraft, freshDraft, getDraft } from "./support/backend"
import { openNode } from "./support/canvasHook"
import { openOptions, pickOption, selectedValue } from "./support/select"

type Nodes = Record<string, JsonObject>

const GRAPHS = ["diagnose_gpu_issue", "resolution_check", "emergency"]

test.beforeEach(async () => {
  for (const g of GRAPHS) await freshDraft(g)
})
test.afterAll(async () => {
  for (const g of GRAPHS) await discardDraft(g)
})

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

async function openDraft(page: Page, graph: string): Promise<void> {
  await page.goto(`/graphs/${graph}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText("step")
}

/** Picks a field the conversation has not saved before this step: behind "More fields…". */
async function selectUnsaved(page: Page, testId: string, path: string): Promise<void> {
  const select = page.getByTestId(testId)

  const options = await openOptions(select)

  await expect(options.and(page.locator(`[data-value="${path}"]`))).toHaveCount(0)
  await options.filter({ hasText: "More fields" }).click()
  await expect(page.getByRole("listbox")).toHaveCount(0)
  await pickOption(select, path)
}

async function save(page: Page, graph: string): Promise<Nodes> {
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")

  return objectMapAt((await getDraft(graph)).spec.nodes, "spec.nodes")
}

async function validateClean(page: Page): Promise<void> {
  await page.getByRole("button", { name: "Run validation" }).click()
  await expect(page.getByTestId("validation")).toContainText("✓ Ready")
}

test("conditions: items, a pattern, within and time open and build as rows", async ({ page }) => {
  const errors = collectErrors(page)

  await openDraft(page, "diagnose_gpu_issue")

  // A stored "exists" route opens as rows, with the item's fields read as "its …".
  await openNode(page, "named_instance")
  await expect(selectedValue(page.getByTestId("branch-when-0-rule-0-op"))).toHaveValue("exists")
  await expect(selectedValue(page.getByTestId("branch-when-0-rule-1-op"))).toHaveValue("any_item")
  await expect(
    selectedValue(page.getByTestId("branch-when-0-rule-1-where-rule-0-field")),
  ).toHaveValue("i.instance_id")
  await expect(page.getByTestId("branch-when-0-preview")).toHaveText(
    "if Symptom › Instance ID exists and Instances has an item where its instance id is Symptom › Instance ID",
  )

  // Build a new route: any GPU that throttles, a named instance of letters and digits only, a
  // temperature within 10% of the limit, and an incident that started less than 30 days ago.
  await openNode(page, "known_incident")
  await page.getByTestId("branch-add-condition").click()
  const w = "branch-when-1"

  await pickOption(page.getByTestId(`${w}-rule-0-field`), "ctx.health.gpus")
  await pickOption(page.getByTestId(`${w}-rule-0-op`), "any_item")
  await pickOption(page.getByTestId(`${w}-rule-0-where-rule-0-field`), "item.thermal_throttling")
  await expect(selectedValue(page.getByTestId(`${w}-rule-0-where-rule-0-op`))).toHaveValue(
    "is_true",
  )

  await page.getByTestId(`${w}-and`).click()
  await pickOption(page.getByTestId(`${w}-rule-1-field`), "ctx.symptom.instance_id")
  await pickOption(page.getByTestId(`${w}-rule-1-op`), "exists")
  await page.getByTestId(`${w}-and`).click()
  await pickOption(page.getByTestId(`${w}-rule-2-field`), "ctx.symptom.instance_id")
  await pickOption(page.getByTestId(`${w}-rule-2-op`), "matches")
  await pickOption(page.getByTestId(`${w}-rule-2-value`), "alnum")

  // Fields that are not saved on every path before this node are guarded with "exists" (V006).
  // Fields saved only after this step are reached through "More fields…".
  await page.getByTestId(`${w}-and`).click()
  await pickOption(page.getByTestId(`${w}-rule-3-field`), "ctx.health.max_temperature_c")
  await pickOption(page.getByTestId(`${w}-rule-3-op`), "within")
  await page.getByTestId(`${w}-rule-3-pct`).fill("10")
  await pickOption(page.getByTestId(`${w}-rule-3-value`), "ctx.health.max_safe_temperature_c")

  await page.getByTestId(`${w}-and`).click()
  await selectUnsaved(page, `${w}-rule-4-field`, "ctx.incident")
  await pickOption(page.getByTestId(`${w}-rule-4-op`), "exists")
  await page.getByTestId(`${w}-and`).click()
  await selectUnsaved(page, `${w}-rule-5-field`, "ctx.incident.started_at")
  await pickOption(page.getByTestId(`${w}-rule-5-op`), "ago_lt")
  await page.getByTestId(`${w}-rule-5-value`).fill("30")
  await pickOption(page.getByTestId(`${w}-rule-5-unit`), "d")

  // Read back with the fields' labels.
  await expect(page.getByTestId(`${w}-preview`)).toHaveText(
    "if Health › Gpus has an item where its thermal throttling is yes and Symptom › Instance ID exists and Symptom › Instance ID matches the pattern of a letters and digits only (an id) and Health › Max temperature C is within 10% of Health › Max safe temperature C and Incident exists and Incident › Started at is less than 30 days ago",
  )
  await expect(page.getByTestId(`check-${w}`)).toHaveAttribute("data-check", "ok")
  await pickOption(page.getByTestId("branch-route-1-target"), "pick_incident")

  await validateClean(page)
  const nodes = await save(page, "diagnose_gpu_issue")
  const next = listAt(
    objectAt(defined(nodes.known_incident, "node known_incident").edges, "known_incident.edges")
      .next,
    "known_incident.edges.next",
  )

  expect(next[1]).toEqual({
    to: "pick_incident",
    when: "ctx.health.gpus.exists(item, item.thermal_throttling) && has(ctx.symptom.instance_id) && ctx.symptom.instance_id.matches('^[A-Za-z0-9]+$') && within(ctx.health.max_temperature_c, ctx.health.max_safe_temperature_c, 10) && has(ctx.incident) && now < ctx.incident.started_at + duration('30d')",
  })

  // The stored pattern opens with its preset named.
  await page.reload()
  await expect(page.getByTestId("canvas-status")).toContainText("step")
  await openNode(page, "known_incident")
  await expect(selectedValue(page.getByTestId(`${w}-rule-2-op`))).toHaveValue("matches")
  await expect(selectedValue(page.getByTestId(`${w}-rule-2-value`))).toHaveValue("alnum")
  expect(errors).toEqual([])
})

test("values: stored list values open as helpers; build a list helper", async ({ page }) => {
  const errors = collectErrors(page)

  await openDraft(page, "resolution_check")

  await openNode(page, "list_untried")
  await expect(selectedValue(page.getByTestId("field-set-value-0-mode"))).toHaveValue("helper")
  await expect(selectedValue(page.getByTestId("field-set-value-0-helper-kind"))).toHaveValue(
    "except",
  )
  await expect(selectedValue(page.getByTestId("field-set-value-0-list"))).toHaveValue(
    "input.checks",
  )
  await expect(selectedValue(page.getByTestId("field-set-value-0-other"))).toHaveValue(
    "input.tried",
  )

  await openNode(page, "try_next")
  await expect(selectedValue(page.getByTestId("field-output-value-0-mode"))).toHaveValue("helper")
  await expect(selectedValue(page.getByTestId("field-output-value-0-helper-kind"))).toHaveValue(
    "append",
  )
  await expect(selectedValue(page.getByTestId("field-output-value-0-item"))).toHaveValue(
    "ctx.next_check",
  )

  // take_next: "first item of" ctx.untried → "last item of" it.
  await openNode(page, "take_next")
  await expect(selectedValue(page.getByTestId("field-set-value-0-helper-kind"))).toHaveValue("pick")
  await expect(selectedValue(page.getByTestId("field-set-value-0-list"))).toHaveValue("ctx.untried")
  await pickOption(page.getByTestId("field-set-value-0-helper-kind"), "last")
  await pickOption(page.getByTestId("field-set-value-0-list"), "ctx.untried")
  await expect(page.getByTestId("field-set-value-0-helper-preview")).toHaveText("last(ctx.untried)")

  await validateClean(page)
  const nodes = await save(page, "resolution_check")

  expect(defined(nodes.take_next, "node take_next").set).toEqual({
    "ctx.next_check": "last(ctx.untried)",
  })
  expect(errors).toEqual([])
})

test("values and COLLECT: friendly forms, an if/then/else value, the Mobile number preset", async ({
  page,
}) => {
  const errors = collectErrors(page)

  await openDraft(page, "emergency")

  // The stored join, first item and if/then/else open in their friendly forms.
  await openNode(page, "open_urgent_ticket")
  await expect(selectedValue(page.getByTestId("field-input-value-details-mode"))).toHaveValue(
    "template",
  )
  // The saved values are chips with their names, never their paths.
  const details = page.getByTestId("field-input-value-details")

  await expect(details).toHaveText("Reported: Danger | place: Place")
  await expect(details.getByTestId("detail-chip")).toHaveCount(2)
  // The account ID is filled in automatically: a plain row.
  await expect(page.getByTestId("node-panel")).toContainText(
    /Account ID\s*← Account › Account ID \(automatic\)/,
  )

  await openNode(page, "note_danger")
  await expect(selectedValue(page.getByTestId("field-set-value-0-helper-kind"))).toHaveValue(
    "ifelse",
  )
  await expect(page.getByTestId("field-set-value-0-if-preview")).toHaveText(
    "if the customer’s last message exists and the customer’s last message is not empty",
  )
  await expect(page.getByTestId("field-set-value-0-else")).toHaveValue("emergency button")

  // no_place: 'unknown' → if the danger exists then the danger else "not given".
  await openNode(page, "no_place")
  await expect(selectedValue(page.getByTestId("field-set-value-0-mode"))).toHaveValue("text")
  await pickOption(page.getByTestId("field-set-value-0-mode"), "helper")
  await pickOption(page.getByTestId("field-set-value-0-helper-kind"), "ifelse")
  await pickOption(page.getByTestId("field-set-value-0-if-rule-0-field"), "ctx.danger")
  await pickOption(page.getByTestId("field-set-value-0-if-rule-0-op"), "exists")
  await pickOption(page.getByTestId("field-set-value-0-then-kind"), "field")
  await pickOption(page.getByTestId("field-set-value-0-then"), "ctx.danger")
  await page.getByTestId("field-set-value-0-else").fill("not given")
  await expect(page.getByTestId("field-set-value-0-helper-preview")).toHaveText(
    "has(ctx.danger) ? ctx.danger : 'not given'",
  )

  // COLLECT: free text → Mobile number.
  await openNode(page, "ask_place")
  await expect(selectedValue(page.getByTestId("collect-preset"))).toHaveValue("free_text")
  await pickOption(page.getByTestId("collect-preset"), "mobile")
  await expect(page.getByTestId("collect-preset-note")).toContainText("A 10-digit mobile number")
  await expect(page.getByTestId("collect-preset-note")).toContainText("Saved as personal data")

  await validateClean(page)
  const nodes = await save(page, "emergency")

  expect(defined(nodes.no_place, "node no_place").set).toEqual({
    "ctx.place": "has(ctx.danger) ? ctx.danger : 'not given'",
  })
  expect(defined(nodes.ask_place, "node ask_place").slot).toEqual({
    name: "place",
    type: "string",
    extract: "pattern",
    pattern: "\\d{10}",
    validate: "value.matches('^[0-9]{10}$')",
  })
  expect(defined(nodes.ask_place, "node ask_place").accept).toEqual(["text"])

  // Reopened from the saved draft, the preset is still shown.
  await page.reload()
  await expect(page.getByTestId("canvas-status")).toContainText("step")
  await openNode(page, "ask_place")
  await expect(selectedValue(page.getByTestId("collect-preset"))).toHaveValue("mobile")
  expect(errors).toEqual([])
})
