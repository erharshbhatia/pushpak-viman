/**
 * Endings and new steps on the flow canvas, on a throwaway graph this spec makes and deletes
 * (`throwaway.ts`): a Finish step the author adds is a card on the canvas (visible, selectable),
 * and steps added in quick succession never cover another card.
 */
import { expect, test, type Locator, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { discard, otherDrafts, seed, type Json } from "./support/throwaway"

const GRAPH = "e2e_step_space"
const T = (text: string) => ({ mode: "TEMPLATE", text: { en: { default: text } } })

function seedSpec(): Json {
  return {
    graph: {
      id: GRAPH,
      version: 1,
      kind: "ROOT",
      title: "New step space (e2e)",
      description: "throwaway",
    },
    entry: "ask",
    defaults: { prompt_ttl: "24h", on_prompt_expired: "done" },
    nodes: {
      ask: {
        type: "CONFIRM",
        title: "Ask to go on",
        prompt: "q_go",
        edges: { yes: "tell", exhausted: "done" },
      },
      tell: { type: "RESPOND", title: "Tell them", message: "m_a", edges: { next: "done" } },
      done: { type: "COMPLETE", title: "Done", outcome: "DONE" },
    },
    responses: { q_go: T("Shall we go on?"), m_a: T("Fine.") },
  }
}

const node = (canvas: Locator, id: string) => canvas.locator(`.react-flow__node[data-id="${id}"]`)

/** The cards (steps, endings), not the stage frames drawn behind them. */
const cardsOf = (canvas: Locator) => canvas.locator('.react-flow__node:not([data-id^="frame:"])')

async function expectNoOverlap(canvas: Locator) {
  const cards = cardsOf(canvas)
  const count = await cards.count()
  const boxes: { id: string; x: number; y: number; width: number; height: number }[] = []

  for (let i = 0; i < count; i++) {
    const card = cards.nth(i)
    const box = await card.locator(".shape").first().boundingBox()

    if (box) boxes.push({ id: (await card.getAttribute("data-id")) ?? String(i), ...box })
  }

  for (let i = 0; i < boxes.length; i++)
    for (let j = i + 1; j < boxes.length; j++) {
      const a = defined(boxes[i], `box ${i}`)
      const b = defined(boxes[j], `box ${j}`)
      const apart =
        a.x + a.width <= b.x ||
        b.x + b.width <= a.x ||
        a.y + a.height <= b.y ||
        b.y + b.height <= a.y

      expect(apart, `${a.id} and ${b.id} overlap`).toBe(true)
    }
}

test.describe.configure({ mode: "serial" })

let others = new Map<string, string>()

test.beforeAll(async () => {
  others = await otherDrafts(GRAPH)
})
test.afterAll(async () => {
  await discard(GRAPH)
  expect(await otherDrafts(GRAPH)).toEqual(others)
})

async function open(page: Page) {
  await seed(GRAPH, seedSpec())
  await page.goto(`/graphs/${GRAPH}/draft`)
  const canvas = page.getByTestId("flow-canvas")

  await expect(canvas).toHaveAttribute("data-editable", "true")
  await expect(node(canvas, "ask")).toBeVisible()

  return canvas
}

test("a Finish step added from the palette is a card on the canvas, selectable", async ({
  page,
}) => {
  const canvas = await open(page)

  await canvas.getByTestId("palette-COMPLETE").click()
  const added = canvas.locator('.react-flow__node[data-id^="complete"]')

  await expect(added).toHaveCount(1)
  await expect(added.locator(".shape")).toBeVisible()
  await added.locator(".shape").click()
  await expect(page.getByTestId("node-panel")).toBeVisible()
  await expectNoOverlap(canvas)
})

test("three steps added quickly never overlap each other or the cards already there", async ({
  page,
}) => {
  const canvas = await open(page)
  const cards = cardsOf(canvas)
  const before = await cards.count()

  for (const type of ["INFORM", "CHOOSE", "INFORM"])
    await canvas.getByTestId(`palette-${type}`).click()

  await expect(cards).toHaveCount(before + 3)
  await expectNoOverlap(canvas)
  // One undo takes back one step.
  await canvas.getByTestId("flow-undo").click()
  await expect(cards).toHaveCount(before + 2)
})
