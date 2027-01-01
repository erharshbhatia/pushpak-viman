/**
 * The canvas drawer and the node panel list the same ways out in the
 * same words and order (one `exitOptions`), and a typed value to compare offers the values the
 * flow already uses. Throwaway draft, deleted at the end.
 */
import { expect, test, type Locator, type Page } from "@playwright/test"

import { optionTexts } from "./support/select"
import { discard, seed, type Json } from "./support/throwaway"

const GRAPH = "e2e_exit_words"
const T = (text: string) => ({ mode: "TEMPLATE", text: { en: { default: text } } })

function spec(): Json {
  return {
    graph: {
      id: GRAPH,
      version: 1,
      kind: "ROOT",
      title: "Exit words (e2e)",
      description: "throwaway",
    },
    entry: "check",
    defaults: { prompt_ttl: "24h", on_prompt_expired: "done" },
    context: { tier: { type: "string", source: "COMPUTED", freshness: null, pii: false } },
    nodes: {
      check: { type: "CONFIRM", title: "Check it", prompt: "q_go", edges: { yes: "route" } },
      route: {
        type: "BRANCH",
        title: "Route it",
        edges: { next: [{ when: 'ctx.tier == "Gold"', to: "done" }, { to: "done" }] },
      },
      done: { type: "COMPLETE", title: "Done", outcome: "DONE" },
    },
    responses: { q_go: T("Shall we go on?") },
  }
}

const node = (canvas: Locator, id: string) => canvas.locator(`.react-flow__node[data-id="${id}"]`)

async function openStep(page: Page, canvas: Locator, id: string): Promise<Locator> {
  await node(canvas, id).locator(".shape").click()
  await expect(canvas.getByTestId("flow-side")).toHaveAttribute("data-step", id)

  return page.getByTestId("node-panel")
}

test.beforeEach(async ({ page }) => {
  await seed(GRAPH, spec())
  await page.goto(`/graphs/${GRAPH}/draft`)
  await expect(page.getByTestId("flow-canvas")).toHaveAttribute("data-editable", "true")
})
test.afterAll(() => discard(GRAPH))

test("the panel offers each way out once, in words, and the drawer is gone from the column", async ({
  page,
}) => {
  const canvas = page.getByTestId("flow-canvas")
  const panel = await openStep(page, canvas, "check")

  await expect(page.getByRole("complementary", { name: "Step details" })).toHaveCount(0)
  const texts = (await optionTexts(panel.getByTestId("exit-add-label"))).filter((t) => t !== "")
  const shared = texts.filter((t) => !t.startsWith("+"))

  expect(shared.length).toBeGreaterThan(0)
  expect(new Set(shared).size).toBe(shared.length)
})

test("a value to compare offers the values the flow already uses", async ({ page }) => {
  const canvas = page.getByTestId("flow-canvas")
  const panel = await openStep(page, canvas, "route")
  const inputs = panel.getByRole("combobox", { name: "value" })

  await expect(inputs.first()).toBeVisible()
  const list = await inputs.first().getAttribute("list")

  expect(list).toBeTruthy()
  await expect(page.locator(`datalist[id="${list}"] option[value="Gold"]`)).toHaveCount(1)
})
