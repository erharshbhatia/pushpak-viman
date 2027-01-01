/**
 * "If time runs out" is added from the node panel's exit select with
 * the same "＋ new step here" targets as the drawer, and the hand-off's "Why we hand over" offers
 * the chosen team's own reasons as chips that add and remove a reason. Throwaway draft, deleted
 * at the end.
 */
import { expect, test, type Locator, type Page } from "@playwright/test"

import { objectAt, textAt } from "../unit/support/json"
import { objectIn } from "./support/builder-readers"
import { pickOption } from "./support/select"
import { discard, draftOf, seed, type Draft, type Json } from "./support/throwaway"

const GRAPH = "e2e_timeout_reasons"
const T = (text: string) => ({ mode: "TEMPLATE", text: { en: { default: text } } })

function spec(): Json {
  return {
    graph: {
      id: GRAPH,
      version: 1,
      kind: "ROOT",
      title: "Timeout and reasons (e2e)",
      description: "throwaway",
    },
    entry: "check",
    defaults: { prompt_ttl: "24h", on_prompt_expired: "done" },
    context: {},
    nodes: {
      check: { type: "CONFIRM", title: "Check it", prompt: "q_go", edges: { yes: "handoff" } },
      handoff: {
        type: "HANDOFF",
        title: "Hand over",
        queue: "gpu_support",
        reason_codes: "['THE_CUSTOMER_CANNOT_NAME_THE_INSTANCE']",
        summary: "q_go",
        customer_message: "q_go",
        sla: "15m",
        edges: { release: "done", sla_breach: "done" },
      },
      done: { type: "COMPLETE", title: "Done", outcome: "DONE" },
    },
    responses: { q_go: T("Shall we go on?") },
  }
}

const node = (canvas: Locator, id: string) => canvas.locator(`.react-flow__node[data-id="${id}"]`)
const draft = () => draftOf(GRAPH)
const nodesOf = (d: Draft) => objectAt(d.spec.nodes, "spec.nodes")
const nodeOf = (d: Draft, id: string) => objectIn(d.spec, "nodes", id)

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

test('"If time runs out" is added from the panel, to a new step made there', async ({ page }) => {
  const canvas = page.getByTestId("flow-canvas")
  const panel = await openStep(page, canvas, "check")
  const add = panel.getByTestId("exit-add")

  await pickOption(add.getByTestId("exit-add-label"), { label: "If time runs out" })
  await pickOption(add.getByTestId("exit-add-target"), { label: "＋ new: Reply to the customer" })
  await page.getByTestId("save-draft").click()
  const timeoutTo = async () => objectIn(nodeOf(await draft(), "check"), "edges").timeout

  await expect.poll(timeoutTo).toBeTruthy()
  const made = textAt(await timeoutTo(), "check.edges.timeout")

  expect(Object.keys(nodesOf(await draft()))).toContain(made)
})

test("the team’s reasons are chips that add and remove a reason", async ({ page }) => {
  const canvas = page.getByTestId("flow-canvas")
  const panel = await openStep(page, canvas, "handoff")
  const chips = panel.getByTestId("field-reason_codes-team-reason")

  await expect(chips).toHaveCount(2)
  const reason = chips.filter({ hasText: "The telemetry could not be read" })

  await reason.click()
  await expect(reason).toHaveAttribute("aria-pressed", "true")
  await page.getByTestId("save-draft").click()
  await expect
    .poll(async () => JSON.stringify(nodeOf(await draft(), "handoff").reason_codes))
    .toContain("THE_TELEMETRY_COULD_NOT_BE_READ")
  await reason.click()
  await page.getByTestId("save-draft").click()
  await expect
    .poll(async () => JSON.stringify(nodeOf(await draft(), "handoff").reason_codes))
    .not.toContain("THE_TELEMETRY_COULD_NOT_BE_READ")
  // Free text still works.
  await panel.getByTestId("field-reason_codes-add").fill("Customer is upset")
  await panel.getByTestId("field-reason_codes-add").press("Enter")
  await page.getByTestId("save-draft").click()
  await expect
    .poll(async () => JSON.stringify(nodeOf(await draft(), "handoff").reason_codes))
    .toContain("CUSTOMER_IS_UPSET")
})
