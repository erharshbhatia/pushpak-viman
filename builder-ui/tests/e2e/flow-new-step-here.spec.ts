/**
 * "＋ new step here…" in the panel's target pickers (a
 * way out, a Split's "go to") creates the step AND joins the way out it was chosen from, as one
 * undo step, beside the source; the drawer's "New step…" link is not offered on a way out that
 * already leads somewhere (it would silently replace the target). Throwaway draft, deleted at the end.
 */
import { expect, test, type Locator, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { objectAt, textAt } from "../unit/support/json"
import { closeOptions, openOptions, pickOption, selectedValue } from "./support/select"
import { callDraft, discard, seed, type Draft, type Json } from "./support/throwaway"

const GRAPH = "e2e_new_step_here"
const T = (text: string) => ({ mode: "TEMPLATE", text: { en: { default: text } } })

function spec(): Json {
  return {
    graph: {
      id: GRAPH,
      version: 1,
      kind: "ROOT",
      title: "New step here (e2e)",
      description: "throwaway",
    },
    entry: "ask",
    defaults: { prompt_ttl: "24h", on_prompt_expired: "done" },
    context: { n: { type: "int", source: "COMPUTED", freshness: null, pii: false } },
    nodes: {
      ask: {
        type: "CONFIRM",
        title: "Ask to go on",
        prompt: "q_go",
        edges: { yes: "route", no: "done" },
      },
      check: { type: "CONFIRM", title: "Check it", prompt: "q_go", edges: { yes: "done" } },
      route: {
        type: "BRANCH",
        title: "Route it",
        edges: { next: [{ when: "ctx.n > 1", to: "done" }, { to: "done" }] },
      },
      done: { type: "COMPLETE", title: "Done", outcome: "DONE" },
    },
    responses: { q_go: T("Shall we go on?") },
  }
}

const node = (canvas: Locator, id: string) => canvas.locator(`.react-flow__node[data-id="${id}"]`)
const draft = () => callDraft("GET", `/drafts/${GRAPH}`)
const nodesOf = (d: Draft) => objectAt(d.spec.nodes, "spec.nodes")

async function openStep(page: Page, canvas: Locator, id: string): Promise<Locator> {
  await node(canvas, id).locator(".shape").click()
  await expect(canvas.getByTestId("flow-side")).toHaveAttribute("data-step", id)

  return page.getByTestId("node-panel")
}

test.describe.configure({ mode: "serial" })
test.beforeEach(async ({ page }) => {
  await seed(GRAPH, spec())
  await page.goto(`/graphs/${GRAPH}/draft`)
  await expect(page.getByTestId("flow-canvas")).toHaveAttribute("data-editable", "true")
})
test.afterAll(() => discard(GRAPH))

test('a way out picks "new step here": the step is made, joined, beside the source, one undo', async ({
  page,
}) => {
  const canvas = page.getByTestId("flow-canvas")
  const panel = await openStep(page, canvas, "ask")
  const side = canvas.getByTestId("flow-side")

  // A way out that already goes somewhere has no "New step…" link: it would replace the target.
  await expect(side.getByRole("button", { name: "New step…" })).toHaveCount(0)
  await expect(side.locator('[data-testid^="exit-next-"]')).toHaveCount(0)

  const row = panel.getByTestId("exit-row-yes")

  await pickOption(row.getByRole("combobox").first(), { label: "＋ new: Reply to the customer" })
  // One pick: named from the way out, opened in the panel with its first field focused.
  await expect(node(canvas, "after_yes")).toBeVisible()
  await expect(canvas.getByTestId("flow-side")).toHaveAttribute("data-step", "after_yes")
  await expect
    .poll(() =>
      page.evaluate(() => document.activeElement?.closest('[data-testid="node-panel"]') !== null),
    )
    .toBe(true)

  // The canvas may still be moving to the new layout: both boxes are read in one go, and the
  // place where they come to rest is what counts.
  const boxOf = async (id: string) =>
    defined(await node(canvas, id).elementHandle(), `${id} on the canvas`)
  const boxes = { a: await boxOf("ask"), b: await boxOf("after_yes") }

  await expect
    .poll(() =>
      page.evaluate(({ a, b }) => {
        const [s, m] = [a.getBoundingClientRect(), b.getBoundingClientRect()]

        return m.right <= s.left || m.left >= s.right || m.top >= s.bottom || m.bottom <= s.top
      }, boxes),
    )
    .toBe(true)

  await page.getByTestId("save-draft").click()
  await expect.poll(async () => (nodesOf(await draft()).after_yes ? 1 : 0)).toBe(1)
  expect(objectAt(nodesOf(await draft()).ask, "nodes.ask").edges).toEqual({
    yes: "after_yes",
    no: "done",
  })

  await canvas.getByTestId("flow-undo").click()
  await expect(node(canvas, "after_yes")).toHaveCount(0)
})

test('a Split "go to" picks "new step here": the condition goes to the new step', async ({
  page,
}) => {
  const canvas = page.getByTestId("flow-canvas")
  const panel = await openStep(page, canvas, "route")
  const row = panel.getByTestId("branch-route-0")

  await pickOption(row.getByTestId("branch-route-0-target"), {
    label: "＋ new: Reply to the customer",
  })
  await expect(node(canvas, "after_condition_1")).toBeVisible()
  await page.getByTestId("save-draft").click()
  await expect.poll(async () => (nodesOf(await draft()).after_condition_1 ? 1 : 0)).toBe(1)
  const edges = objectAt(objectAt(nodesOf(await draft()).route, "nodes.route").edges, "route.edges")

  expect(edges.next).toEqual([{ when: "ctx.n > 1", to: "after_condition_1" }, { to: "done" }])
})

test('an empty way out still to be added: "new step here" joins it at once', async ({ page }) => {
  const canvas = page.getByTestId("flow-canvas")
  const panel = await openStep(page, canvas, "check")
  const add = panel.getByTestId("exit-add")
  // the first way out the step does not show yet
  const label = add.getByTestId("exit-add-label")

  const labels = await openOptions(label)

  await labels.nth(1).click()
  const added = await selectedValue(label).inputValue()

  await pickOption(add.getByTestId("exit-add-target"), { label: "＋ new: Reply to the customer" })
  await page.getByTestId("save-draft").click()
  await expect.poll(async () => Object.keys(nodesOf(await draft())).length).toBe(5)
  const edges = objectAt(objectAt(nodesOf(await draft()).check, "nodes.check").edges, "check.edges")
  const made = textAt(edges[added], `check.edges.${added}`)

  expect(made).not.toBe("")
  expect(Object.keys(nodesOf(await draft()))).toContain(made)
  // Named from the way out, not the kind.
  expect(
    textAt(objectAt(nodesOf(await draft())[made], `nodes.${made}`).title, `${made}.title`),
  ).toMatch(/^After /)
  await canvas.getByTestId("flow-undo").click()
  await expect(node(canvas, made)).toHaveCount(0)
})

test('"another kind…" prefills the name from the way out, opens the step on Add', async ({
  page,
}) => {
  const canvas = page.getByTestId("flow-canvas")
  const panel = await openStep(page, canvas, "ask")
  const picker = panel.getByTestId("exit-row-yes").getByRole("combobox").first()
  const options = await openOptions(picker)

  // The commonest kinds are listed, each named.
  for (const t of [
    "Look up data",
    "Do an action in a system",
    "Hand to a person",
    "Finish (success)",
  ]) {
    await expect(options.filter({ hasText: `＋ new: ${t}` })).toHaveCount(1)
  }

  await closeOptions(picker)

  await pickOption(picker, { label: "＋ new step of another kind…" })
  await expect(panel.getByLabel("Name of the new step")).toHaveValue(/^After /)
  await panel.getByRole("button", { name: "Add", exact: true }).click()
  await expect(canvas.getByTestId("flow-side")).toHaveAttribute("data-step", "after_yes")
  await page.getByTestId("save-draft").click()
  await expect
    .poll(async () => {
      const made = nodesOf(await draft()).after_yes

      return made === undefined ? undefined : objectAt(made, "nodes.after_yes").title
    })
    .toBe("After Yes")
})
