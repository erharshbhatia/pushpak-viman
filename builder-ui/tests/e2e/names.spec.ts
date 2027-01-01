/**
 * Names everywhere and plain validation, against the throwaway backend
 * (scripts/dev-backend.sh; E2E_ENGINE_API names it):
 *
 * 1. An empty canvas says "No steps yet", and its validation asks for a first step, with no
 *    V-code, no engine message, no environment, version or revision.
 * 2. A workflow whose nodes have no titles (like an old copy): every card, panel header, target
 *    picker, delete question, problem sentence and Settings line names nodes by their names,
 *    never by their ids; no two derived names repeat.
 * 3. "＋ new step here" keeps the name typed for the new step as its title.
 * 4. A copy of another workflow arrives with every node named, uniquely.
 *
 * On the flow canvas (the default): a step's name is the label under it (an ending drawn
 * as markers beside its sources is one step, named once).
 */
import { expect, test, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"
import { type JsonObject } from "@/shared/lib/json"

import { objectAt, objectMapAt } from "../unit/support/json"
import {
  discardDraft,
  discardGenerated,
  draftIdOfUrl,
  freshDraft,
  getDraft,
  saveDraft,
} from "./support/backend"
import { openNode } from "./support/canvasHook"
import { optionTexts, pickOption } from "./support/select"

type Json = JsonObject
const GRAPH = "find_account"

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

/** Each drawn step's name on the canvas, once per step (markers of an ending repeat it). */
async function shownNames(page: Page): Promise<string[]> {
  const pairs = await page
    .locator('[data-testid="flow-canvas"] .react-flow__node-step .fnode[data-step]')
    .evaluateAll((els) =>
      els.map((el) => ({
        step: el.getAttribute("data-step") ?? "",
        name: el.querySelector(".name .full")?.textContent ?? "",
      })),
    )

  return [
    ...new Map(pairs.map(({ step, name }) => [step, name.replace(/^→ /, "").trim()])).values(),
  ]
}

/** `text` contains none of `ids` as a whole word. */
function expectNoIds(text: string, ids: readonly string[]): void {
  for (const id of ids) expect(text, id).not.toMatch(new RegExp(`(^|[^a-z_])${id}([^a-z_]|$)`))
}

test.beforeAll(async () => {
  await discardGenerated("e2e_names_blank")
  await discardGenerated("e2e_names_copy")
})
test.afterAll(async () => {
  await discardDraft(GRAPH)
})

test("an empty canvas asks for a first step, in plain words", async ({ page }) => {
  const errors = collectErrors(page)

  await page.goto("/new")
  await page.getByTestId("new-graph-name").fill("E2E names blank")
  // A customer-started workflow needs one phrase.
  await page.getByTestId("new-graph-phrases").fill("my GPU shows an error")
  await page.getByTestId("new-graph-create").click()
  await expect(page.getByTestId("draft-status")).toContainText("E2E names blank")
  const graphId = draftIdOfUrl(page.url())

  await expect(page.getByTestId("canvas-status")).toHaveText("No steps yet")
  await expect(page.getByTestId("canvas-status")).not.toContainText("nodes")

  await page.getByRole("button", { name: "Run validation" }).click()
  const validation = page.getByTestId("validation")

  await expect(validation).toContainText("Add a first step")
  const text = await validation.innerText()

  expect(text).not.toMatch(
    /V0\d\d|at least one entry|local|revision|@1|Dictionary|missing required|nodes\./,
  )
  await page.screenshot({ path: "test-results/names-empty-validation.png" })

  await discardDraft(graphId)
  expect(errors).toEqual([])
})

test("nodes are called by their names everywhere, never by their ids", async ({ page }) => {
  test.setTimeout(180_000)
  const errors = collectErrors(page)
  const draft = await freshDraft(GRAPH)
  const spec = structuredClone<Json>(draft.spec)
  const nodes = objectMapAt(spec.nodes, "nodes")

  for (const node of Object.values(nodes)) delete node.title

  // A dangling exit, so validation names a node in its sentence.
  delete objectAt(
    defined(nodes.choose_account, "node choose_account").edges,
    "choose_account.edges",
  ).next
  await saveDraft(GRAPH, draft, { spec })
  const ids = Object.keys(nodes).filter((id) => !["found"].includes(id))

  await page.goto(`/graphs/${GRAPH}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText(
    `${Object.keys(nodes).length} steps`,
  )

  // Cards: unique names, none an id.
  const names = await shownNames(page)

  expect(names.length).toBeGreaterThan(5)
  expect(new Set(names).size).toBe(names.length)
  expectNoIds(names.join("\n"), ids)
  expect(names).toContain("Ask: Which one do you mean?")

  // Panel header: the name only; no id and no id "Rename" in sight.
  await openNode(page, "choose_account")
  const panel = page.getByTestId("node-panel")

  await expect(page.getByTestId("node-name")).toHaveAttribute(
    "placeholder",
    "Ask: Which one do you mean?",
  )
  await expect(page.getByTestId("node-id")).toBeHidden()
  const header = await panel.locator(".node-panel-header").innerText()

  expectNoIds(header, ids)
  // Target pickers: names, never ids.
  const options: string[] = []

  for (const picker of await panel.locator('button[role="combobox"]:visible').all())
    options.push(...(await optionTexts(picker)))

  expectNoIds(options.join("\n"), ids)
  expect(options.join("\n")).not.toContain("{{")
  await page.screenshot({ path: "test-results/names-panel-names.png" })

  // "＋ new step here" keeps the typed name as the new step's name.
  const picker = panel.locator(".target-picker").first().getByRole("combobox").first()

  await pickOption(picker, { label: "＋ new step of another kind…" })
  await pickOption(panel.getByLabel("Kind of step"), "RESPOND")
  await panel.getByLabel("Name of the new step").fill("Say sorry for the wait")
  await panel.getByRole("button", { name: "Add", exact: true }).click()
  await expect(
    page.locator('[data-testid="flow-canvas"] .react-flow__node-step .name .full', {
      hasText: "Say sorry for the wait",
    }),
  ).toHaveCount(1)

  // Delete question: names and kinds, no ids or exit codes.
  await openNode(page, "confirm_account")
  // Delete step sits under the side column's More options.
  await page.getByTestId("more-options").locator(":scope > summary").click()
  await page.getByTestId("node-delete").click()
  const dialog = page.getByTestId("delete-reconnect")

  await expect(dialog).toContainText("lead")
  const question = await dialog.innerText()

  expectNoIds(question, ids)
  expect(question).not.toMatch(/\.(yes|no|next)\b|COLLECT|CONFIRM/)
  await page.screenshot({ path: "test-results/names-delete-names.png" })
  await page.getByTestId("delete-cancel").click()

  // Save, then validation names the node in plain words.
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  const saved = await getDraft(GRAPH)
  const created = Object.values(objectMapAt(saved.spec.nodes, "spec.nodes")).find(
    (n) => n.title === "Say sorry for the wait",
  )

  expect(created?.type).toBe("RESPOND")
  await page.getByRole("button", { name: "Run validation" }).click()
  const validation = page.getByTestId("validation")

  await expect(validation).toContainText("thing")
  const findings = await validation.innerText()

  expect(findings).not.toMatch(/V0\d\d|local as|revision|nodes\.|missing required/)
  expectNoIds(findings, ids)
  await page.screenshot({ path: "test-results/names-validation-names.png" })

  // Settings › Advanced: "Starts at", "saved by" and "used by" name steps.
  await page.goto(`/graphs/${GRAPH}/draft/settings`)
  await page.getByTestId("settings-advanced").locator("summary").first().click()
  await expect(page.getByTestId("settings-entry")).not.toContainText("ask_id")
  const context = page.getByTestId("advanced-context")

  await context.locator("summary").click()
  expectNoIds(await context.innerText(), ids)
  // Every "saved by" / "used by" list names nodes (this is a SUBGRAPH: no "stops replying" section).
  expectNoIds((await page.locator(".settings-summary li").allInnerTexts()).join("\n"), ids)

  expect(errors).toEqual([])
})

test("a copy of another workflow arrives with every step named, uniquely", async ({ page }) => {
  const errors = collectErrors(page)

  await page.goto("/new")
  await page.getByTestId("new-graph-name").fill("E2E names copy")
  await page.getByTestId("start-from-copy").click()
  await pickOption(page.getByTestId("start-copy-graph"), { label: "Restart an instance" })
  await page.getByTestId("new-graph-create").click()
  await expect(page.getByTestId("draft-status")).toContainText("E2E names copy")
  const graphId = draftIdOfUrl(page.url())
  const copied = Object.values(objectMapAt((await getDraft(graphId)).spec.nodes, "spec.nodes"))
  const titles = copied.map((n) => n.title)

  expect(titles.every((t) => typeof t === "string" && t !== "")).toBe(true)
  expect(new Set(titles).size).toBe(titles.length)
  await expect(page.getByTestId("canvas-status")).toContainText(`${copied.length} steps`)
  const shown = await shownNames(page)

  expect(shown.length).toBeGreaterThan(50)
  expect(new Set(shown).size).toBe(shown.length)
  await discardDraft(graphId)
  expect(errors).toEqual([])
})
