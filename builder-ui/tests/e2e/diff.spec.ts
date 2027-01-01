/**
 * Version diff: v1 of resolution_check against a draft saved through the API with a
 * removed node, an added node, a changed field, a retargeted edge and a changed section. The
 * canvas draws the union (the removed node stays visible) with added / removed / changed marks;
 * the side panel lists the changes and focuses a node on click. Also v1 against v1 (no change).
 * Needs the throwaway backend (scripts/dev-backend.sh).
 *
 * On the flow canvas (the default): marks are `data-diff` on steps and on the lines that
 * draw an exit (`data-edges`), not a card's highlight or an edge's stroke. The
 * draft side is a real draft saved through the API (two published versions cannot be made here:
 * publishing needs a passing check and the test backend has no check worker).
 */
import { expect, test, type Page } from "@playwright/test"

import { objectAt, readJsonBody } from "../unit/support/json"
import { parseDraftOut } from "./support/backend"
import { objectIn } from "./support/builder-readers"
import { pickOption } from "./support/select"

const api = `${process.env.E2E_ENGINE_API ?? "http://127.0.0.1:18110"}/v1/builder`
const GRAPH = "resolution_check"
const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }

async function discardDraft(): Promise<void> {
  const response = await fetch(`${api}/drafts/${GRAPH}`, { method: "DELETE", headers: WRITE })

  if (!response.ok && response.status !== 404)
    throw new Error(`DELETE draft: HTTP ${response.status}`)
}

async function saveEditedDraft(): Promise<void> {
  const created = await fetch(`${api}/drafts`, {
    method: "POST",
    headers: WRITE,
    body: JSON.stringify({ graph_id: GRAPH, kind: "SUBGRAPH", from_version: 1 }),
  })

  if (created.status !== 201) throw new Error(`POST draft: HTTP ${created.status}`)

  const draft = parseDraftOut(await readJsonBody(created))
  const spec = structuredClone(draft.spec)
  const nodes = objectAt(spec.nodes, "spec.nodes")

  delete nodes.try_next
  objectIn(nodes, "take_next", "edges").next = "out_of_checks"
  objectIn(nodes, "ask_solved").description = "Asked once, after the explanation"
  nodes.say_more = { type: "RESPOND", response: "great", edges: { next: "solved" } }
  objectIn(nodes, "tell_great", "edges").next = "say_more"
  objectIn(spec, "graph").title = "Resolution check (edited)"
  const saved = await fetch(`${api}/drafts/${GRAPH}`, {
    method: "PUT",
    headers: { ...WRITE, "If-Match": created.headers.get("ETag") ?? '"1"' },
    body: JSON.stringify({ spec, layout: draft.layout, scenarios: draft.scenarios }),
  })

  if (!saved.ok) throw new Error(`PUT draft: HTTP ${saved.status} ${await saved.text()}`)
}

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

const node = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"]`)
/** A drawn step or ending by its step id (an ending may also be drawn as markers beside its sources). */
const fnode = (page: Page, id: string) =>
  page.locator(`.react-flow__node .fnode[data-step="${id}"]`).first()

test.beforeAll(async () => {
  await discardDraft()
  await saveEditedDraft()
})
test.afterAll(discardDraft)

test("v1 against the draft: union canvas with marks, change list, focus on click", async ({
  page,
}) => {
  const errors = collectErrors(page)

  // From the detail page's draft section.
  await page.goto(`/graphs/${GRAPH}`)
  await expect(page.getByTestId("draft-section")).toContainText("Changes to version 1")
  await page.getByRole("link", { name: "See what changed since version 1" }).click()
  await expect(page).toHaveURL(new RegExp(`/graphs/${GRAPH}/diff\\?a=1&b=draft$`))

  // 8 nodes in v1, one removed and one added: the union has 9, the removed one still drawn.
  const canvas = page.getByTestId("flow-canvas")

  await expect(canvas).toHaveAttribute("data-steps", "9")
  await expect(fnode(page, "try_next")).toHaveAttribute("data-diff", "removed")
  await expect(fnode(page, "say_more")).toHaveAttribute("data-diff", "added")
  await expect(fnode(page, "ask_solved")).toHaveAttribute("data-diff", "changed")
  await expect(fnode(page, "take_next")).toHaveAttribute("data-diff", "changed")
  // Unchanged: no mark wherever it is drawn (here in "Say more"'s read-out, a reply that only finishes).
  await expect(page.locator('.react-flow__node .fnode[data-step="solved"][data-diff]')).toHaveCount(
    0,
  )

  // Edge marks are on the lines that draw them.
  // (The new "Say more" only finishes, so its own way out is in its read-out, not drawn: the step
  // itself is marked added above.)
  await expect(canvas.locator('path.line[data-edges~="tell_great--next--0"]')).toHaveAttribute(
    "data-diff",
    "changed",
  )

  // In plain words first: cards by name, settings by what they are.
  const panel = page.getByTestId("change-list")
  const plain = panel.getByTestId("plain-change")

  await expect(plain.filter({ hasText: "Added ‘Say more’" })).toHaveCount(1)
  await expect(plain.filter({ hasText: "Removed ‘Try next’" })).toHaveCount(1)
  await expect(plain.filter({ hasText: "‘Ask solved’ changed: its note" })).toHaveCount(1)
  await expect(plain.filter({ hasText: "The name or description changed" })).toHaveCount(1)
  await expect(panel.getByTestId("plain-changes")).not.toContainText("ask_solved")

  // Clicking a line focuses the card; the field-level list stays under the developer details.
  await plain.filter({ hasText: "‘Ask solved’ changed" }).getByRole("button").click()
  await panel.getByTestId("diff-details").locator("summary").click()
  await expect(page.getByTestId("diff-counts")).toContainText("Nodes +1 −1 ~")
  await expect(panel.getByTestId("section-change")).toContainText("graph")
  await expect(panel.getByTestId("section-change")).toContainText("Resolution check (edited)")
  await expect(panel.getByTestId("edge-change").filter({ hasText: "take_next" })).toContainText(
    "try_next → out_of_checks",
  )
  await expect(page.getByTestId("selected-change")).toContainText("description")
  await expect(page.getByTestId("selected-change")).toContainText(
    "Asked once, after the explanation",
  )
  await expect(node(page, "ask_solved")).toBeInViewport()
  expect(errors).toEqual([])
})

test("v1 against v1 has no changes, and the pickers switch sides", async ({ page }) => {
  const errors = collectErrors(page)

  await page.goto(`/graphs/${GRAPH}/diff?a=1&b=1`)
  await expect(page.getByTestId("no-changes")).toContainText(
    "No differences between version 1 and version 1",
  )
  await expect(page.getByTestId("flow-canvas")).toHaveAttribute("data-steps", "8")
  await expect(page.locator(".react-flow__node [data-diff]")).toHaveCount(0)
  await expect(page.locator("path.line[data-diff]")).toHaveCount(0)
  await pickOption(page.getByTestId("diff-pickers").getByLabel("Diff to"), "draft")
  await expect(page).toHaveURL(/b=draft/)
  await expect(page.getByTestId("diff-summary")).toBeVisible()
  expect(errors).toEqual([])
})
