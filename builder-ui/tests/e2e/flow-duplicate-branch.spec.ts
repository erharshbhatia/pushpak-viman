/**
 * "Duplicate this branch" on the flow canvas, on a throwaway graph this spec makes and deletes
 * (`throwaway.ts`; no other draft is touched): right-click a step, pick the menu entry, pick the
 * free way out for the copy. The copy holds the step and what only it leads to, named "(copy)",
 * with new ids; the shared ending is not copied (the copy leads to it); one undo takes the whole
 * copy back; saved, the draft has exactly the intended change.
 */
import { expect, test, type Locator } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { objectAt, objectMapAt } from "../unit/support/json"
import { discard, draftOf, otherDrafts, seed, type Draft, type Json } from "./support/throwaway"

const GRAPH = "e2e_dup_branch"
const T = (text: string) => ({ mode: "TEMPLATE", text: { en: { default: text } } })

function seedSpec(): Json {
  return {
    graph: {
      id: GRAPH,
      version: 1,
      kind: "ROOT",
      title: "Duplicate branch (e2e)",
      description: "throwaway",
    },
    entry: "ask",
    defaults: { prompt_ttl: "24h", on_prompt_expired: "done" },
    nodes: {
      ask: {
        type: "CONFIRM",
        title: "Ask to go on",
        prompt: "q_go",
        edges: { yes: "reason_a", exhausted: "done" },
      },
      reason_a: {
        type: "RESPOND",
        title: "Refuse: reason A",
        message: "m_a",
        edges: { next: "say_sorry" },
      },
      say_sorry: {
        type: "RESPOND",
        title: "Say sorry",
        message: "m_sorry",
        edges: { next: "done" },
      },
      done: { type: "COMPLETE", title: "Done", outcome: "DONE" },
    },
    responses: {
      q_go: T("Shall we go on?"),
      m_a: T("Not possible: reason A."),
      m_sorry: T("Sorry."),
    },
  }
}

const nodesOf = (d: Draft) => objectMapAt(d.spec.nodes, "spec.nodes")
const node = (canvas: Locator, id: string) => canvas.locator(`.react-flow__node[data-id="${id}"]`)

test.describe.configure({ mode: "serial" })

let others = new Map<string, string>()

test.beforeAll(async () => {
  others = await otherDrafts(GRAPH)
})
test.afterAll(async () => {
  await discard(GRAPH)
  expect(await otherDrafts(GRAPH)).toEqual(others)
})

test('right-click a step, "Duplicate this branch", pick a free way out: one undo step', async ({
  page,
}) => {
  const before = await seed(GRAPH, seedSpec())

  await page.goto(`/graphs/${GRAPH}/draft`)
  const canvas = page.getByTestId("flow-canvas")

  await expect(canvas).toHaveAttribute("data-editable", "true")
  await expect(node(canvas, "reason_a")).toBeVisible()

  await node(canvas, "reason_a").locator(".shape").click({ button: "right" })
  await page.getByTestId("step-menu-duplicate-branch").click()
  // The free ways out of the step that leads here ("No" is free; "Yes" and the failure exit are used).
  await expect(page.getByTestId("exit-picker")).toBeVisible()
  await expect(page.getByTestId("exit-choice-yes")).toHaveCount(0)
  await page.getByTestId("exit-choice-no").click()

  const copyRoot = node(canvas, "refuse_reason_a_copy")
  const copyTail = node(canvas, "say_sorry_copy")

  await expect(copyRoot).toBeVisible()
  await expect(copyTail).toBeVisible()

  // Beside the original: no card covers another.
  const ids = ["reason_a", "say_sorry", "refuse_reason_a_copy", "say_sorry_copy", "ask"]
  const boxes = await Promise.all(
    ids.map(async (id) =>
      defined(await node(canvas, id).locator(".shape").boundingBox(), "shape box"),
    ),
  )

  for (let i = 0; i < boxes.length; i++)
    for (let j = i + 1; j < boxes.length; j++) {
      const a = defined(boxes[i], `box ${i}`)
      const b = defined(boxes[j], `box ${j}`)
      const apart =
        a.x + a.width <= b.x ||
        b.x + b.width <= a.x ||
        a.y + a.height <= b.y ||
        b.y + b.height <= a.y

      expect(apart, `${ids[i]} and ${ids[j]} overlap`).toBe(true)
    }

  // One undo takes the whole copy and its way in back; redo brings it again.
  await page.getByTestId("flow-undo").click()
  await expect(copyRoot).toHaveCount(0)
  await expect(copyTail).toHaveCount(0)
  await page.getByTestId("flow-redo").click()
  await expect(copyRoot).toBeVisible()

  await page.getByTestId("save-draft").click()
  await expect.poll(async () => (await draftOf(GRAPH)).revision).toBeGreaterThan(before.revision)
  const after = await draftOf(GRAPH)
  const nodes = nodesOf(after)

  expect(Object.keys(nodes).toSorted()).toEqual(
    ["ask", "done", "reason_a", "refuse_reason_a_copy", "say_sorry", "say_sorry_copy"].toSorted(),
  )
  expect(nodes.refuse_reason_a_copy).toEqual({
    type: "RESPOND",
    title: "Refuse: reason A (copy)",
    message: "m_a",
    edges: { next: "say_sorry_copy" },
  })
  expect(nodes.say_sorry_copy).toEqual({
    type: "RESPOND",
    title: "Say sorry (copy)",
    message: "m_sorry",
    edges: { next: "done" },
  })
  expect(nodes.ask?.edges).toEqual({
    yes: "reason_a",
    no: "refuse_reason_a_copy",
    exhausted: "done",
  })
  expect(nodes.reason_a).toEqual(objectAt(seedSpec().nodes, "seed nodes").reason_a)
  expect(nodes.say_sorry).toEqual(objectAt(seedSpec().nodes, "seed nodes").say_sorry)
  expect(after.spec.entry).toBe("ask")
})
