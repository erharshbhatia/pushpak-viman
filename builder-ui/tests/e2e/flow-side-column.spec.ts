/**
 * The draft's side column is ONE panel (header, summary, settings, "What happens next",
 * "Reached from", "More options"). Each way out of a Split and of a Look-up appears once, there is
 * one name field and one close button, and the extras the old read-out held (the start, the
 * stage, Delete) sit in More options, never on an ending. Throwaway draft, deleted at the end.
 */
import { expect, test, type Locator, type Page } from "@playwright/test"

import { discard, seed, type Json } from "./support/throwaway"

const GRAPH = "e2e_side_column"

function spec(): Json {
  return {
    graph: {
      id: GRAPH,
      version: 1,
      kind: "ROOT",
      title: "Side column (e2e)",
      description: "throwaway",
    },
    entry: "look_up",
    defaults: { prompt_ttl: "24h", on_prompt_expired: "done" },
    context: {
      account_id: { type: "string", source: "CUSTOMER" },
      ticket_id: { type: "string", source: "CUSTOMER" },
      ticket: { type: "gpucloud.Ticket", source: "ENTERPRISE" },
      n: { type: "int", source: "COMPUTED", freshness: null, pii: false },
    },
    nodes: {
      look_up: {
        type: "FETCH",
        title: "Look up the ticket",
        calls: {
          lookup: {
            tool: "tickets.get",
            input: { account_id: "ctx.account_id", ticket_id: "ctx.ticket_id" },
            save_as: "ctx.ticket",
          },
        },
        edges: { next: "route", error: "done", "business_error.NOT_FOUND": "done" },
      },
      route: {
        type: "BRANCH",
        title: "Route it",
        edges: { next: [{ when: "ctx.n > 1", to: "done" }, { to: "look_up" }] },
      },
      done: { type: "COMPLETE", title: "Done", outcome: "DONE" },
    },
  }
}

async function openStep(page: Page, id: string): Promise<Locator> {
  const canvas = page.getByTestId("flow-canvas")

  await canvas.locator(`[data-step="${id}"] .shape`).first().click()
  await expect(canvas.getByTestId("flow-side")).toHaveAttribute("data-step", id)

  return canvas.getByTestId("flow-side")
}

test.describe.configure({ mode: "serial" })
test.beforeEach(async ({ page }) => {
  await seed(GRAPH, spec())
  await page.goto(`/graphs/${GRAPH}/draft`)
  await expect(page.getByTestId("flow-canvas")).toHaveAttribute("data-editable", "true")
})
test.afterAll(() => discard(GRAPH))

const onceEach = async (side: Locator, testIds: string[]) => {
  for (const id of testIds) await expect(side.getByTestId(id)).toHaveCount(1)
}

test("a Look-up step: every way out once, one name, one close, no read-out above the panel", async ({
  page,
}) => {
  const side = await openStep(page, "look_up")

  await expect(page.getByRole("complementary", { name: "Step details" })).toHaveCount(0)
  await expect(side.locator(".drawer")).toHaveCount(0)
  await onceEach(side, [
    "node-name",
    "node-purpose",
    "node-exits",
    "exit-row-next",
    "exit-row-error",
  ])
  await expect(side.getByRole("button", { name: /^Close/ })).toHaveCount(1)
  await expect(side.getByText(/^(Lines out|Lines in)$/)).toHaveCount(0)
  // The "not found" way out the old read-out missed is here, once.
  await expect(side.locator('[data-testid^="exit-row-business_error"]')).toHaveCount(1)
  // The system reads as lines of words: "Reached from" lists the step that leads here, collapsed.
  const from = side.getByTestId("reached-from")

  await expect(from).toContainText("Route it")
  await expect(from.locator("li")).not.toBeVisible()
  // The extras are in More options: the start is offered; delete is below.
  await side.getByTestId("more-options").locator(":scope > summary").click()
  await expect(side.getByTestId("drawer-is-start")).toBeVisible()
  await expect(side.getByTestId("more-options").getByTestId("node-delete")).toHaveCount(1)
})

test("a Split step: each rule and the otherwise once; an ending is never the start", async ({
  page,
}) => {
  const side = await openStep(page, "route")

  await onceEach(side, ["node-name", "branch-route-0", "branch-otherwise"])
  await expect(side.locator("ul.exits")).toHaveCount(0)
  await expect(side.getByRole("button", { name: /^Close/ })).toHaveCount(1)
  await expect(side.getByTestId("reached-from")).toContainText("Look up the ticket")
  await side.getByTestId("more-options").locator(":scope > summary").click()
  await expect(side.getByTestId("drawer-make-start")).toBeVisible()

  const ending = await openStep(page, "done")

  await ending.getByTestId("more-options").locator(":scope > summary").click()
  await expect(ending.getByTestId("drawer-make-start")).toHaveCount(0)
  await expect(ending.getByTestId("drawer-is-start")).toHaveCount(0)
})
