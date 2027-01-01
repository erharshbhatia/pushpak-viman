/**
 * Reading a flow on the flow canvas, on throwaway copies
 * of the stored graphs (`e2e_read_*`, deleted at the end; every other draft is checked unchanged):
 *
 * 1. No step drawn on another, on every stored graph and on a long flow that follows a repair; a draft
 *    saved with its steps on each other opens laid out, and that is not an edit.
 * 2. Every step has a name, no two alike, never a generic one; the status line counts steps.
 * 3. Loops are a "↺ back to <name>" badge only where the flow goes back; an ending never offers
 *    "Make this the start".
 * 4. The toolbar is one row with our tools; reading (Fit, zoom, search) is not an
 *    edit.
 * 5. Far away the names stay readable; one Ctrl+wheel notch is one zoom step; Ctrl/⌘ F focuses the
 *    search and the arrows walk the matches.
 * 6. The panel tells the story: what the bot says, its answers, the action by
 *    its title, the ways out in words and in the business order, loops by name, a switch's cases
 *    by the event source's labels, a wait's "If the customer writes meanwhile".
 * 7. A step's problem badge (after validation) opens that step; the toolbar counts the problems in
 *    the verdict's words.
 */
import { fileURLToPath } from "node:url"

import { expect, test, type Locator, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { objectAt, readJsonFile } from "../unit/support/json"
import { objectIn } from "./support/builder-readers"
import { discard, draftOf, otherDrafts, seed, seedCopy, type Draft } from "./support/throwaway"

const PREFIX = "e2e_read_"
const RESTART = `${PREFIX}restart_instance`
const REPAIR = `${PREFIX}repair`
const STORED = [
  "check_memory_errors",
  "check_slowdown",
  "collect_feedback",
  "diagnose_gpu_issue",
  "emergency",
  "find_account",
  "handoff",
  "open_ticket",
  "request_quota_increase",
  "resolution_check",
  "restart_instance",
  "usage_and_cost",
]
const repairFlow = {
  spec: objectIn(
    readJsonFile(
      fileURLToPath(new URL("../fixtures/audit/maintenance_wait.json", import.meta.url)),
    ),
    "spec",
  ),
}

const node = (canvas: Locator, id: string) => canvas.locator(`.react-flow__node[data-id="${id}"]`)
const shape = (canvas: Locator, id: string) => node(canvas, id).locator(".shape")

async function open(page: Page, graphId: string): Promise<Locator> {
  await page.goto(`/graphs/${graphId}/draft`)
  const canvas = page.getByTestId("flow-canvas")

  await expect(canvas).toHaveAttribute("data-fit-zoom", /\d/)
  await expect(page.getByTestId("canvas-status")).toContainText(/\d+ steps?/)

  return canvas
}

const zoomOf = (canvas: Locator) =>
  canvas
    .locator(".react-flow__viewport")
    .evaluate((el) => new DOMMatrix(getComputedStyle(el).transform).a)

async function settledZoom(canvas: Locator): Promise<number> {
  let last = await zoomOf(canvas)

  for (;;) {
    await canvas.page().waitForTimeout(150)
    const next = await zoomOf(canvas)

    if (Math.abs(next - last) < 1e-6) return next

    last = next
  }
}

/**
 * Pairs of drawn steps and endings whose boxes (shape and name) overlap on screen, at 100% (zoomed
 * out the names are drawn larger than the flow's scale on purpose, to stay readable at Fit).
 */
async function overlaps(canvas: Locator): Promise<string[]> {
  await canvas.getByTestId("flow-zoom").click() // the zoom: actual size
  await settledZoom(canvas)

  return canvas.locator(".react-flow__node-step").evaluateAll((els) => {
    const boxes = els.map((el) => {
      // The shape and the name shown (the full one, or the short one when zoomed out).
      const parts = [
        el.querySelector(".shape"),
        el.querySelector(".name .full"),
        el.querySelector(".name .short"),
      ]
      const rects = parts
        .filter((p): p is Element => p !== null)
        .map((p) => p.getBoundingClientRect())
        .filter((r) => r.width > 0 && r.height > 0)

      return {
        id: el.getAttribute("data-id") ?? "?",
        left: Math.min(...rects.map((r) => r.left)),
        top: Math.min(...rects.map((r) => r.top)),
        right: Math.max(...rects.map((r) => r.right)),
        bottom: Math.max(...rects.map((r) => r.bottom)),
      }
    })
    const out: string[] = []

    for (let i = 0; i < boxes.length; i++)
      for (let j = i + 1; j < boxes.length; j++) {
        const a = boxes[i]
        const b = boxes[j]

        if (a === undefined || b === undefined) throw new Error("Missing a step box")

        if (
          a.left < b.right - 0.5 &&
          b.left < a.right - 0.5 &&
          a.top < b.bottom - 0.5 &&
          b.top < a.bottom - 0.5
        )
          out.push(`${a.id}×${b.id}`)
      }

    return out
  })
}

const drawer = (page: Page) => page.getByRole("complementary", { name: "Step details" })

test.describe.configure({ mode: "serial" })

const others = new Map<string, string>()

test.beforeAll(async () => {
  for (const [id, value] of await otherDrafts(PREFIX)) others.set(id, value)
})
test.afterAll(async () => {
  for (const id of [...STORED.map((g) => PREFIX + g), REPAIR]) await discard(id)

  const now = await otherDrafts(PREFIX)

  expect([...now.keys()].toSorted()).toEqual([...others.keys()].toSorted())

  for (const [id, value] of others) expect(now.get(id), `${id} draft changed`).toBe(value)
})

let errors: string[] = []

test.beforeEach(({ page }) => {
  errors = []
  page.on("pageerror", (e) => errors.push(e.message))
})
test.afterEach(() => expect(errors).toEqual([]))

test("no step is drawn on another, on every stored graph", async ({ page }) => {
  test.setTimeout(180_000)

  for (const graphId of STORED) {
    const id = PREFIX + graphId

    await seedCopy(id, graphId)
    const canvas = await open(page, id)

    expect(await canvas.locator(".react-flow__node-step").count(), graphId).toBeGreaterThan(1)
    expect(await overlaps(canvas), graphId).toEqual([])
    await discard(id)
  }
})

test("a flow that follows a repair: no overlaps, loops only where it goes back, endings never the start", async ({
  page,
}) => {
  await seed(REPAIR, {
    ...repairFlow.spec,
    graph: { ...objectAt(repairFlow.spec.graph, "spec.graph"), title: "E2E read repair" },
  })
  const canvas = await open(page, REPAIR)

  await expect(page.getByTestId("canvas-status")).toHaveText(/^27 steps/)
  expect(await overlaps(canvas)).toEqual([])

  // The status replies go back to the wait: a loop badge, by name. "Route late" → "Tell
  // done" is a jump forward and the turn exit steps forward to the lookup: no badge.
  // A loop is drawn as a "↺" line back, or (when the layout cannot draw it) a "↺ back to" badge.
  const loopsOut = async (id: string) =>
    (await canvas.locator(`path.line.is-loop[data-edges*="${id}--"]`).count()) +
    (await node(canvas, id).locator(".loop-badge").count())

  expect(await loopsOut("tell_status")).toBeGreaterThan(0)
  const badge = node(canvas, "tell_status").locator(".loop-badge")

  if ((await badge.count()) > 0)
    await expect(badge).toContainText("↺ back to Wait for a repair update")

  expect(await loopsOut("route_late")).toBe(0)
  expect(await loopsOut("wait_for_update")).toBe(0)
  // The draft's side column is one panel: the tags ride on the way out's own row.
  const panel = page.getByTestId("node-panel")
  const openPanel = async (id: string) => {
    await canvas.locator(`.react-flow__node-step [data-step="${id}"] .shape`).first().click()
    await expect(panel).toHaveAttribute("data-node-id", id)
    const more = page.getByTestId("more-options")

    const expanded = await more.evaluate((el) => {
      if (!(el instanceof HTMLDetailsElement)) throw new Error("more options is not a details")

      return el.open
    })

    if (!expanded) await more.locator(":scope > summary").click()
  }

  await openPanel("route_late")
  await expect(panel).not.toContainText("↺ loop")
  await openPanel("tell_status")
  await expect(page.getByTestId("exit-tags-next")).toContainText("↺ loop")
  await expect(page.getByRole("complementary", { name: "Step details" })).toHaveCount(0)

  // An ending is never offered as the start; a step is.
  await openPanel("done_repaired")
  await expect(page.getByTestId("drawer-make-start")).toHaveCount(0)
  await openPanel("tell_status")
  await expect(page.getByTestId("drawer-make-start")).toBeVisible()
  await page.keyboard.press("Escape")

  // A one-row toolbar with our tools.
  const bar = defined(await canvas.locator(".flow-toolbar").boundingBox(), "flow-toolbar box")

  // One row of library-size buttons is 44px; a wrapped second row would be about twice that.
  expect(bar.height).toBeLessThan(60)

  for (const tool of ["flow-undo", "flow-redo", "flow-tidy", "flow-fit", "flow-search"])
    await expect(canvas.getByTestId(tool)).toBeVisible()

  await expect(canvas.getByRole("button", { name: "Zoom in" })).toBeVisible()
  await expect(page.getByText("Graph loaded")).toHaveCount(0)
})

test("a draft saved with its steps on each other opens laid out, and that is not an edit", async ({
  page,
}) => {
  const ids = Object.keys(objectAt(repairFlow.spec.nodes, "spec.nodes"))
  const layout = {
    format: "workflowbuilder-sdk/1",
    direction: "DOWN",
    nodes: Object.fromEntries(
      ids.map((id, i) => [id, { x: (i % 3) * 30, y: Math.floor(i / 3) * 20 }]),
    ),
  }
  const seeded = await seed(REPAIR, repairFlow.spec, { layout })
  const canvas = await open(page, REPAIR)

  await page.waitForTimeout(400)
  expect(await overlaps(canvas)).toEqual([])
  await expect(canvas).not.toHaveAttribute("data-placed", /\d/)
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  await expect(page.getByTestId("canvas-status")).not.toContainText("unsaved")
  expect((await draftOf(REPAIR)).revision).toBe(seeded.revision)
})

test.describe("restart instance", () => {
  let seeded: Draft

  test.beforeAll(async () => {
    seeded = await seedCopy(RESTART, "restart_instance")
  })

  test("every step has a name, no two alike, never a generic one", async ({ page }) => {
    const canvas = await open(page, RESTART)

    await expect(page.getByTestId("canvas-status")).toContainText("61 steps")
    const names = await canvas
      .locator(".react-flow__node-step .fnode.k-step .name .full")
      .evaluateAll((els) => els.map((el) => el.textContent ?? ""))

    expect(names.length).toBeGreaterThan(40)
    expect(new Set(names).size).toBe(names.length)

    for (const generic of ["Reply to the customer", "Look up", "Ask the customer", ""])
      expect(names, generic).not.toContain(generic)

    for (const id of Object.keys(objectAt(seeded.spec.nodes, "spec.nodes")))
      expect(names, id).not.toContain(id)

    await expect(node(canvas, "check_status").locator(".name .full")).toHaveText("Check status")
  })

  test("far away the names stay readable; one wheel notch is one step; Ctrl/⌘ F walks the matches", async ({
    page,
  }) => {
    const canvas = await open(page, RESTART)

    await canvas.getByTestId("flow-fit").click()
    const fitted = await settledZoom(canvas)

    expect(fitted).toBeLessThan(0.55)
    // Zoomed out, a name is drawn larger than the flow's scale (the short name, its kind dropped).
    await expect(canvas.locator(".flow-stage.far")).toHaveCount(1)
    const px = await node(canvas, "check_status")
      .locator(".name .short")
      .evaluate((el) => el.getBoundingClientRect().height)

    expect(px).toBeGreaterThanOrEqual(8)

    // One Ctrl+wheel notch: one step of zoom, not down to the minimum.
    const pane = defined(
      await canvas.locator(".react-flow__pane").boundingBox(),
      "react-flow__pane box",
    )

    await page.mouse.move(pane.x + pane.width / 2, pane.y + pane.height / 2)
    await page.keyboard.down("Control")
    await page.mouse.wheel(0, 120)
    await page.keyboard.up("Control")
    const after = await settledZoom(canvas)

    expect(after).toBeLessThan(fitted)
    expect(after).toBeGreaterThan(fitted * 0.7)

    // Ctrl/⌘ F focuses the search; the arrows walk the matches.
    await canvas.locator(".react-flow__pane").click({ position: { x: 10, y: pane.height - 10 } })
    await page.keyboard.press("ControlOrMeta+f")
    await expect(canvas.getByTestId("flow-search")).toBeFocused()
    await page.keyboard.type("restart")
    await expect(canvas.getByTestId("flow-search-count")).toHaveText(/^\d+ found$/)
    await page.keyboard.press("ArrowDown")
    await expect(canvas.getByTestId("flow-search-count")).toHaveText(/^1 of \d+$/)
    await page.keyboard.press("ArrowDown")
    await expect(canvas.getByTestId("flow-search-count")).toHaveText(/^2 of \d+$/)
    await page.keyboard.press("ArrowUp")
    await expect(canvas.getByTestId("flow-search-count")).toHaveText(/^1 of \d+$/)
    // Reading is not an edit.
    await expect(canvas.getByTestId("flow-undo")).toBeDisabled()
    await expect(page.getByTestId("canvas-status")).not.toContainText("unsaved")
  })
})

/** The version page's step panel: its kind line, its settings, and its ways out. */
const kind = (d: Locator) => d.getByTestId("node-kind")
const settings = (d: Locator) => d.getByTestId("node-settings")
const ways = (d: Locator) => d.getByTestId("next").locator("li")

test.describe("the step panel tells the story (version page, read-only)", () => {
  test("questions, answers, actions, ways out in order, loops, switches and waits in words", async ({
    page,
  }) => {
    await page.goto("/graphs/restart_instance/v/1")
    const canvas = page.getByTestId("flow-canvas")

    await expect(canvas).toHaveAttribute("data-fit-zoom", /\d/)
    // The version page reads a step in its side panel; no drawer opens over the canvas.
    const openPanel = async (id: string): Promise<Locator> => {
      await shape(canvas, id).click()
      const d = page.getByTestId("node-panel")

      await expect(d).toHaveAttribute("data-node-id", id)
      await expect(drawer(page)).toHaveCount(0)

      return d
    }

    // A question: what the bot asks and its answers; the name says it, no id or type code.
    let d = await openPanel("confirm_restart")

    await expect(d.locator("h2")).toHaveText("Ask: Restart it now?")
    await expect(settings(d)).toContainText("Restart it now?")
    await expect(settings(d).getByTestId("setting-chip")).toHaveText(["Yes", "No"])
    await expect(d.locator("h2")).not.toContainText("confirm_restart")
    // The kind line is words: the group and the friendly kind, never the type code.
    await expect(kind(d)).toHaveText(/^[A-Z][a-z ]+ · Ask a yes\/no question/)
    await expect(kind(d)).not.toContainText(/confirm/i)
    await expect(d.getByTestId("node-summary")).not.toContainText("CONFIRM")
    d = await openPanel("ask_cause")
    await expect(
      settings(d).getByTestId("setting").filter({ hasText: "Answers" }).getByTestId("setting-chip"),
    ).toHaveText(["Driver errors", "It does not respond", "It is slow", "Planned work"])

    // A lookup names its action by the catalog's title; two lookups of the same data are told apart by name.
    d = await openPanel("check_status")
    await expect(d.locator("h2")).toHaveText("Check status")
    await expect(d.getByTestId("node-summary")).toContainText("Check an instance's GPU health")

    // Ways out in words, in the business order.
    d = await openPanel("send_restart")
    await expect(kind(d)).toHaveText(/^Act · Do an action in a system/)
    const words = await ways(d).getByTestId("exit-words").allTextContents()

    expect(words.slice(0, 3)).toEqual(["It worked", "It did not work", "Not sure it worked"])

    // A loop is tagged, and names the step it goes back to.
    d = await openPanel("tell_in_progress")
    const back = ways(d).filter({ hasText: "↺ loop" })

    await expect(back).toHaveCount(1)
    await expect(back).toContainText("Wait for restart updates from the data centre")

    // A switch: its cases by the event source's status labels, in declared order.
    d = await openPanel("route_update")
    const cases = await ways(d).getByTestId("exit-words").allTextContents()

    expect(cases.slice(0, 2)).toEqual(["Finished", "Failed"])

    // A wait offers the customer's message meanwhile.
    d = await openPanel("await_restart")
    await expect(
      ways(d).getByTestId("exit-words").filter({ hasText: "If the customer writes meanwhile" }),
    ).toHaveCount(1)
  })
})

test("a step’s problem badge opens that step; the toolbar counts problems in the verdict’s words", async ({
  page,
}) => {
  const spec = structuredClone(repairFlow.spec)

  objectIn(spec, "nodes", "tell_fault").message = "no_such_message"
  await seed(REPAIR, spec)
  const canvas = await open(page, REPAIR)

  await expect(canvas.getByTestId("flow-problems")).toHaveCount(0)
  await page.getByRole("button", { name: "Run validation" }).click()
  const validation = page.getByTestId("validation")

  await expect(validation).toContainText(/to fix/)
  const verdict = ((await validation.locator("summary").textContent()) ?? "").match(
    /(\d+) things? to fix/,
  )?.[1]

  await validation.locator("summary").click()
  await expect(validation).not.toHaveAttribute("open", "")
  await expect(canvas.getByTestId("flow-problems")).toContainText(`${verdict} to fix`)
  const badge = node(canvas, "tell_fault").getByTestId("node-problems")

  await expect(badge).toBeVisible()
  await expect(badge).toHaveAttribute("title", /.+/)
  await badge.click()
  await expect(canvas.getByTestId("flow-side")).toHaveAttribute("data-step", "tell_fault")
  await expect(page.getByTestId("node-panel")).toHaveAttribute("data-node-id", "tell_fault")
  // Reading the problems is not an edit.
  await expect(page.getByTestId("canvas-status")).not.toContainText("unsaved")
  expect((await draftOf(REPAIR)).spec.nodes).toEqual(spec.nodes)
})
