/**
 * Validation, templates and first run, against the throwaway backend
 * (scripts/dev-backend.sh; E2E_ENGINE_API names it):
 *
 * 1. New workflow asks for at least one phrase for a customer-started workflow.
 * 2. Validation in one pass with one count: a list question with no question and no answers
 *    shows both at once; the verdict, every group heading and the canvas badge agree;
 * lines name their subject; the
 *    panel floats over the canvas; a finding opens its card at the field.
 * 3. A test chat of a workflow with no phrase says so, with a link to Settings.
 * 4. "Report a problem and raise a ticket" identifies the customer with the ready-made flow,
 *    leaves the ticket action to pick, and picking it fills the customer, asks for what it cannot
 *    know, and leaves an automatic key and no leftover note.
 */
import { expect, test, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"
import { parseJson, type JsonObject } from "@/shared/lib/json"

import { objectAt, objectMapAt, objectsAt, textAt } from "../unit/support/json"
import {
  discardDraft,
  discardGenerated,
  draftIdOfUrl,
  getDraft,
  saveDraft,
} from "./support/backend"
import { objectIn } from "./support/builder-readers"
import { pickOption } from "./support/select"

type Json = JsonObject

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

async function createWorkflow(
  page: Page,
  name: string,
  phrase: string,
  template?: string,
): Promise<string> {
  await page.goto("/new")
  await page.getByTestId("new-graph-name").fill(name)
  await page.getByTestId("new-graph-phrases").fill(phrase)

  if (template) {
    await page.getByTestId("start-from-template").click()
    await pickOption(page.getByTestId("start-template"), template)
  }

  await page.getByTestId("new-graph-create").click()
  await expect(page.getByTestId("draft-status")).toContainText(name)

  return draftIdOfUrl(page.url())
}

test.beforeAll(async () => {
  for (const base of [
    "e2e_first_phrase",
    "e2e_first_validation",
    "e2e_first_template",
    "e2e_first_no_phrase",
  ]) {
    await discardGenerated(base)
  }
})

test("New workflow asks for a phrase when customers start it", async ({ page }) => {
  const errors = collectErrors(page)

  await page.goto("/new")
  await page.getByTestId("new-graph-name").fill("E2E first phrase")
  await expect(page.getByText("(at least one, one per line)")).toBeVisible()
  await expect(page.getByText("optional, one per line")).toHaveCount(0)
  await expect(page.getByTestId("new-graph-create")).toBeDisabled()
  await expect(page.getByTestId("new-graph-needs-phrase")).toHaveText(
    "Add at least one thing a customer might say to start it.",
  )
  await page.screenshot({ path: "test-results/first-run-new-needs-phrase.png" })
  // A reusable part is not started by customers: no phrase asked.
  await page.getByTestId("new-graph-starter-workflows").check()
  await expect(page.getByTestId("new-graph-phrases")).toHaveCount(0)
  await expect(page.getByTestId("new-graph-create")).toBeEnabled()
  await page.getByTestId("new-graph-starter-customers").check()
  await page.getByTestId("new-graph-phrases").fill("my GPU shows an error")
  await expect(page.getByTestId("new-graph-create")).toBeEnabled()
  expect(errors).toEqual([])
})

test("validation in one pass, one count, named subjects, over the canvas, opening the field", async ({
  page,
}) => {
  test.setTimeout(150_000)
  const errors = collectErrors(page)
  const graphId = await createWorkflow(page, "E2E first validation", "my GPU shows an error")
  const draft = await getDraft(graphId)
  const spec = structuredClone<Json>(draft.spec)

  // A list question with neither a question nor answers, and a closing reply.
  spec.entry = "pick_account"
  spec.nodes = {
    pick_account: {
      type: "CHOOSE",
      title: "Pick the account",
      save_as: "ctx.account",
      edges: { next: "done" },
    },
    done: { type: "COMPLETE", title: "Done", outcome: "DONE" },
  }
  spec.context = { account: { type: "string", source: "CUSTOMER" } }
  spec.defaults = { prompt_ttl: "24h", on_prompt_expired: "done" }
  await saveDraft(graphId, draft, { spec })
  await page.reload()
  await expect(page.getByTestId("canvas-status")).toContainText("2 steps")
  const canvasTop = defined(await page.locator(".react-flow").boundingBox(), "react-flow box").y

  await page.getByRole("button", { name: "Run validation" }).click()
  const validation = page.getByTestId("validation")

  // One pass: the missing question and the missing answers together.
  await expect(validation).toContainText("‘Pick the account’ needs a question to ask.")
  await expect(validation).toContainText("‘Pick the account’ needs at least one answer.")
  await expect(validation).toContainText("✗ 2 things to fix")
  await expect(validation.getByTestId("validation-group-count")).toHaveText(["(2 things to fix)"])
  await expect(page.getByTestId("validation-structure-only")).toBeVisible()
  const text = await validation.innerText()

  expect(text).not.toMatch(/shape the engine|V0\d\d|CHOOSE|options'/)
  // The panel floats: the canvas keeps its place.
  expect(defined(await page.locator(".react-flow").boundingBox(), "react-flow box").y).toBe(
    canvasTop,
  )
  await expect(page.getByTestId("flow-problems")).toHaveText("2 to fix")
  await page.screenshot({ path: "test-results/first-run-validation-one-pass.png" })

  // Fix the question and answers: the deeper checks run and still name their subjects.
  const fixed = await getDraft(graphId)
  const next = structuredClone<Json>(fixed.spec)
  const nodes = objectAt(next.nodes, "nodes")

  nodes.pick_account = {
    ...objectAt(nodes.pick_account, "nodes.pick_account"),
    prompt: "pick_prompt",
    choices: ["A", "B"],
  }
  next.responses = {
    pick_prompt: { mode: "TEMPLATE", text: { en: { default: "Which one?" } } },
    left_over: { mode: "TEMPLATE", text: { en: { default: "An old message nobody uses" } } },
  }
  next.params = { ticket_window: "30d" }
  await saveDraft(graphId, fixed, { spec: next })
  await page.reload()
  await expect(page.getByTestId("canvas-status")).toContainText("2 steps")
  await page.getByRole("button", { name: "Run validation" }).click()
  await expect(validation).toContainText(
    "The shared setting ‘Ticket window’ is not used by any card",
  )
  await expect(validation).toContainText(
    "The message “An old message nobody uses” is not used by any card",
  )
  await expect(validation).toContainText("✓ Ready · 2 suggestions")
  await expect(validation.getByTestId("validation-group-count")).toHaveText(["(2 suggestions)"])
  await expect(validation).not.toContainText("thing to fix")
  await expect(page.getByTestId("flow-problems")).toHaveText("2 suggestions")
  await page.screenshot({ path: "test-results/first-run-validation-suggestions.png" })

  // A finding on a field opens its card there; the list folds to its verdict line.
  const broken = await getDraft(graphId)
  const again = structuredClone<Json>(broken.spec)

  objectIn(again, "nodes", "pick_account").first = "size("
  await saveDraft(graphId, broken, { spec: again })
  await page.reload()
  await expect(page.getByTestId("canvas-status")).toContainText("2 steps")
  await page.getByRole("button", { name: "Run validation" }).click()
  const finding = validation.getByTestId("finding-link").filter({ hasText: "bracket" })

  await expect(finding).toBeVisible()
  await expect(finding).toContainText("‘Put this answer first’")
  await finding.click()
  await expect(page.getByTestId("node-panel")).toHaveAttribute("data-node-id", "pick_account")
  await expect(validation).not.toHaveAttribute("open", "")
  await expect(page.locator(".field-flash")).toBeVisible()
  await expect(page.locator(".field-flash")).toBeInViewport()
  await page.screenshot({ path: "test-results/first-run-finding-opens-field.png" })

  await discardDraft(graphId)
  expect(errors).toEqual([])
})

test("a test chat with no phrase to start it says so, with a link to Settings", async ({
  page,
}) => {
  const errors = collectErrors(page)
  const graphId = await createWorkflow(page, "E2E first no phrase", "my GPU shows an error")
  const draft = await getDraft(graphId)
  const spec = structuredClone<Json>(draft.spec)

  // As an older workflow or an import may be: its one way to start has no phrase.
  defined(objectsAt(spec.intents, "spec.intents")[0], "first spec intent").examples = { en: [] }
  spec.entry = "hello"
  spec.nodes = {
    hello: { type: "RESPOND", title: "Say hello", message: "hello", edges: { next: "done" } },
    done: { type: "COMPLETE", title: "Done", outcome: "DONE" },
  }
  spec.responses = { hello: { mode: "TEMPLATE", text: { en: { default: "Hello" } } } }
  await saveDraft(graphId, draft, { spec })

  await page.goto(`/chat?target=draft&graph=${graphId}&go=1`)
  const start = page.getByRole("button", { name: "Start the test chat" })

  if (await start.isVisible()) await start.click()

  const refusal = page.getByTestId("preview-refusal")

  await expect(refusal).toContainText("Customers have no way to start it yet")
  await expect(refusal).toContainText("Add at least one thing a customer might say")
  await expect(refusal).not.toContainText("could be sent twice")
  await page.screenshot({ path: "test-results/first-run-chat-needs-phrase.png" })
  await refusal.getByTestId("preview-refusal-fix").click()
  await expect(page).toHaveURL(new RegExp(`/graphs/${graphId}/draft/settings`))

  await discardDraft(graphId)
  expect(errors).toEqual([])
})

test('"Report a problem" identifies by contact and leaves the ticket action to pick', async ({
  page,
}) => {
  test.setTimeout(150_000)
  const errors = collectErrors(page)

  // The template looks for a published part whose title says it identifies the customer.
  await page.route("**/v1/builder/catalog/subgraphs", async (route) => {
    const response = await route.fetch()
    const parts = objectsAt(parseJson(await response.text()), "catalog.subgraphs")

    await route.fulfill({
      response,
      json: parts.map((p) =>
        p.graph_id === "find_account"
          ? Object.assign({}, p, { title: "Identify the customer" })
          : p,
      ),
    })
  })
  const graphId = await createWorkflow(
    page,
    "E2E first template",
    "my GPU shows an error",
    "report_problem",
  )
  const stored = await getDraft(graphId)
  const nodes = objectMapAt(stored.spec.nodes, "spec.nodes")

  // The ready-made identify flow, not a typed reference.
  expect(nodes.identify_customer).toMatchObject({
    type: "SUBGRAPH",
    graph: "find_account@1",
    save_as: "ctx",
  })
  expect(nodes.remember_customer).toBeUndefined()
  expect(nodes.open_ticket).toMatchObject({ type: "ACT", title: "Raise a ticket" })
  expect(defined(nodes.open_ticket, "node open_ticket").tool).toBeUndefined()
  expect(JSON.stringify(stored.spec)).not.toContain("engine.counter")

  await page.getByRole("button", { name: "Run validation" }).click()
  const validation = page.getByTestId("validation")

  await expect(validation).toContainText("‘Raise a ticket’ needs an action picked from the list.")
  await page.screenshot({ path: "test-results/first-run-template-validation.png" })

  // Pick the system's action: the details fill in, the key is automatic, the note goes.
  await validation.getByTestId("finding-link").first().click()
  await expect(page.getByTestId("node-panel")).toHaveAttribute("data-node-id", "open_ticket")
  const tool = page.getByTestId("field-tool")

  await tool.click()
  await tool.fill("open support")
  await expect(page.getByTestId("field-tool-option")).toHaveCount(1)
  await tool.press("Enter")
  await expect(tool).toHaveAttribute("data-value", "tickets.create")
  await expect(page.getByTestId("field-input-missing")).toContainText("Details")
  // The customer ID comes from the identify flow's account: what a ready-made flow gives back
  // counts as saved on its "found" path.
  await expect(page.getByTestId("field-input-chip-account_id")).toContainText(
    "Account › Account ID",
  )
  await expect(page.getByTestId("field-input-chip-account_id")).toContainText("(automatic)")
  await page.screenshot({ path: "test-results/first-run-template-action-picked.png" })
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  const after = objectMapAt((await getDraft(graphId)).spec.nodes, "spec.nodes")
  const raise = defined(after.open_ticket, "node open_ticket after the edit")

  expect(raise.input).toMatchObject({ account_id: "ctx.account.account_id" })
  expect(raise.description).toBeUndefined()
  const key = textAt(raise.idempotency_key, "open_ticket.idempotency_key")

  expect(key).not.toMatch(/^'ticket:'/)
  // The automatic key leads with the step's name as an id and holds the account.
  expect(key).toMatch(/^'raise_a_ticket:' \+ ctx\.account\.account_id/)

  await discardDraft(graphId)
  expect(errors).toEqual([])
})
