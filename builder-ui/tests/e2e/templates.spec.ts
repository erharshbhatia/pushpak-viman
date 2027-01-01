/**
 * Templates, against the throwaway backend (scripts/dev-backend.sh; E2E_ENGINE_API names it):
 *
 * 1. New workflow → "Start from: A template": every template becomes a draft that passes
 *    `POST /validate` (and "Run validation" in the editor says valid). The author gives a
 *    name only; the id is generated from it.
 * 2. Graph detail → "Duplicate as a new workflow…": restart_instance v1 becomes a new draft with
 *    the id rewritten where it holds the id; the New page's "A copy of another workflow" does
 *    the same.
 * 3. The palette shows friendly names, the AGENT step among them; the node card and
 *    the editor show the friendly title with the type as a badge; exits explain themselves.
 *
 * 3 on the flow canvas (the default): its palette, the step's name and kind, and its
 * read-out's ways out (the old card's exit dots and "+ more exits").
 */
import { expect, test, type Page } from "@playwright/test"

import { TEMPLATES } from "@/features/start-workflow/config/templates"
import { type JsonObject, type JsonValue } from "@/shared/lib/json"

import { objectAt, objectsAt, readJsonBody } from "../unit/support/json"
import {
  API,
  discardDraft,
  discardGenerated,
  draftIdOfUrl,
  parseDraftOut,
  type DraftOut,
} from "./support/backend"
import { optionTexts, pickOption } from "./support/select"

const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }
const DUPLICATE = "E2E dup restart instance"
const COPY = "E2E copy feedback"

async function stored(graphId: string): Promise<DraftOut> {
  const response = await fetch(`${API}/drafts/${graphId}`)

  if (!response.ok) throw new Error(`GET draft ${graphId}: ${response.status}`)

  return parseDraftOut(await readJsonBody(response))
}

async function validate(
  document: JsonValue,
): Promise<{ valid: boolean; diagnostics: JsonObject[] }> {
  const response = await fetch(`${API}/validate`, {
    method: "POST",
    headers: WRITE,
    body: JSON.stringify({ document }),
  })

  if (!response.ok) throw new Error(`POST /validate: ${response.status}`)

  const answer = objectAt(await readJsonBody(response), "validation")

  if (typeof answer.valid !== "boolean") throw new TypeError("validation.valid is not a boolean")

  return {
    valid: answer.valid,
    diagnostics: objectsAt(answer.diagnostics, "validation.diagnostics"),
  }
}

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

test("every template starts a draft that validates", async ({ page }) => {
  const errors = collectErrors(page)

  for (const [i, template] of TEMPLATES.entries()) {
    const name = `E2E tpl ${template.id.replace(/_/g, " ")}`
    const kind = i % 2 === 0 ? "ROOT" : "SUBGRAPH"

    await discardGenerated(`e2e_tpl_${template.id}`)
    await page.goto("/new")
    await page.getByTestId("new-graph-name").fill(name)
    await page
      .getByTestId(kind === "ROOT" ? "new-graph-starter-customers" : "new-graph-starter-workflows")
      .check()

    // Real phrases come from the author, never the name; V013 needs one.
    if (kind === "ROOT")
      await page.getByTestId("new-graph-phrases").fill("something is wrong with my GPU")

    await page.getByTestId("start-from-template").click()
    await pickOption(page.getByTestId("start-template"), template.id)
    await page.getByTestId("new-graph-create").click()
    await expect(page.getByTestId("draft-status")).toContainText(name)
    const graphId = draftIdOfUrl(page.url())

    expect(graphId).toBe(`e2e_tpl_${template.id}`)
    await expect(page.getByTestId("canvas-status")).toContainText(
      `${Object.keys(objectAt((await stored(graphId)).spec.nodes, "spec.nodes")).length} step`,
    )

    const draft = await stored(graphId)

    expect(draft.spec.graph).toMatchObject({ id: graphId, kind, title: name })
    const result = await validate(draft.spec)

    await page.getByRole("button", { name: "Run validation" }).click()

    if (template.id === "report_problem") {
      // Its ticket action is left for the author to pick: that is the only finding.
      expect(result.diagnostics, JSON.stringify(result.diagnostics)).toHaveLength(1)
      await expect(page.getByTestId("validation")).toContainText(
        "needs an action picked from the list",
      )
    } else {
      expect(result.valid, `${template.id}: ${JSON.stringify(result.diagnostics)}`).toBe(true)
      await expect(page.getByTestId("validation")).toContainText("✓ Ready")
    }

    await discardDraft(graphId)
  }

  expect(errors).toEqual([])
})

test("duplicate restart_instance as a new graph, and copy one from the New graph page", async ({
  page,
}) => {
  const errors = collectErrors(page)

  await discardGenerated("e2e_dup_restart_instance")
  await discardGenerated("e2e_copy_feedback")

  await page.goto("/graphs/restart_instance")
  await page.getByTestId("duplicate-open").click()
  await pickOption(page.getByTestId("duplicate-version"), "1")
  await page.getByTestId("duplicate-name").fill(DUPLICATE)
  await page
    .getByTestId("duplicate")
    .getByRole("button", { name: "Create the copy as a draft" })
    .click()
  await expect(page.getByTestId("draft-status")).toContainText(DUPLICATE)
  await expect(page.getByTestId("draft-status")).toContainText(/not live yet/i)
  const duplicateId = draftIdOfUrl(page.url())

  expect(duplicateId).toBe("e2e_dup_restart_instance")

  const copy = await stored(duplicateId)

  expect(copy.spec.graph).toMatchObject({
    id: duplicateId,
    kind: "ROOT",
    version: 1,
    title: DUPLICATE,
  })
  const text = JSON.stringify(copy.spec)

  expect(text).not.toMatch(/(?<![A-Za-z0-9_])restart_instance(?![A-Za-z0-9_])/)
  expect(copy.scenarios.length).toBeGreaterThan(0)
  expect((await validate(copy.spec)).valid).toBe(true)

  await page.goto("/new")
  await page.getByTestId("new-graph-name").fill(COPY)
  await page.getByTestId("start-from-copy").click()
  await pickOption(page.getByTestId("start-copy-graph"), "collect_feedback")
  await expect(page.getByTestId("new-graph-starter-workflows")).toBeChecked()
  await expect(page.getByTestId("new-graph-starter-workflows")).toBeDisabled()
  await page.getByTestId("new-graph-create").click()
  await expect(page.getByTestId("draft-status")).toContainText(COPY)
  const copyId = draftIdOfUrl(page.url())

  expect((await stored(copyId)).spec.graph).toMatchObject({
    id: copyId,
    kind: "SUBGRAPH",
    title: COPY,
  })

  await discardDraft(duplicateId)
  await discardDraft(copyId)
  expect(errors).toEqual([])
})

test("the palette, node card and editor speak plainly", async ({ page }) => {
  const errors = collectErrors(page)

  await discardGenerated("e2e_tpl_palette")
  await page.goto("/new")
  await page.getByTestId("new-graph-name").fill("E2E tpl palette")
  await page.getByTestId("new-graph-phrases").fill("something is wrong")
  await page.getByTestId("start-from-template").click()
  await pickOption(page.getByTestId("start-template"), "lookup_decide_act")
  await page.getByTestId("new-graph-create").click()
  await expect(page.getByTestId("canvas-status")).toContainText("step")
  const graphId = draftIdOfUrl(page.url())

  // The flow canvas's palette: friendly titles by friendly group.
  const canvas = page.getByTestId("flow-canvas")
  const palette = canvas.getByTestId("flow-palette")
  const items = palette.locator("button.flow-palette-item")

  for (const title of [
    "Ask for information",
    "Offer a list to choose from",
    "Do an action in a system",
    "Look up data",
    "Investigate with AI",
  ]) {
    await expect(items.filter({ hasText: title }).first()).toBeVisible()
  }

  await expect(palette.getByText("Talk to the customer", { exact: true }).first()).toBeVisible()
  // The type and what its exits are, as a tooltip only.
  await expect(canvas.getByTestId("palette-ACT")).toHaveAttribute("title", /^ACT/)
  await expect(canvas.getByTestId("palette-ACT")).not.toContainText("ACT")
  // Every kind of step runs in this engine, so nothing is held back as a preview.
  await expect(palette.getByRole("switch", { name: "Show steps still in preview" })).toHaveCount(0)

  // The step: a name, its kind in words (no type code); its ways out in plain words, only the
  // required and used ones listed until another is asked for.
  const step = canvas.locator('.react-flow__node[data-id="act"]')

  await expect(step.locator(".name .full")).not.toHaveText("act")
  await expect(step).not.toContainText("ACT")
  await expect(step.locator(".fnode")).toHaveAttribute("title", /^Act: /)
  await step.locator(".shape").click()
  await expect(page.getByTestId("node-friendly-title")).toHaveText("Do an action in a system")
  const readOut = page.getByTestId("node-panel")

  await expect(readOut.getByTestId("node-name")).not.toHaveValue("act")
  const listed = readOut.getByTestId("node-exits").locator(".exit-row > .exit-head > .exit-words")

  await expect(listed.filter({ hasText: /^Not sure it worked/ })).toHaveCount(1)
  await expect(listed.filter({ hasText: /^If time runs out/ })).toHaveCount(0)
  // "Add a way out" offers the others, in words.
  const offered = await optionTexts(readOut.getByTestId("exit-add-label"))

  expect(offered.filter((text) => text.startsWith("If time runs out"))).toHaveLength(1)

  await discardDraft(graphId)
  expect(errors).toEqual([])
})
