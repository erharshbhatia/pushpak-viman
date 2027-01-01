/**
 * The canvas and its last leaks, against the throwaway backend:
 *
 * 1. Undo and redo cover a move and Tidy up.
 * 2. The canvas fits the window, and Fit shows every step, endings included, on the biggest flow;
 * zoomed out, the names stay readable.
 * 3. A step's saved value and duplicate key follow the name the author types;
 *    the key's formula is not shown while it is automatic; a wait's time from Settings reads by
 *    its name in words.
 * 4. The split panel uses the plain way-out rows (no "Other exits", no codes) and the split reads
 *    "Split by <field>"; conditions and the "run only if" way out read
 *    forwards in the fields' words.
 *
 * On the flow canvas (the default). The old cards' words (title, badge, exit tooltips)
 * are read where the flow canvas shows them: the step's name and the details read-out's ways out.
 * Moves and Fit run on throwaway copies (`e2e_fit_*`), never on drafts people work on.
 */
import { expect, test, type Locator, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"
import { type JsonObject } from "@/shared/lib/json"

import { objectAt, readJsonBody } from "../unit/support/json"
import { API, discardDraft, parseDraftOut, saveDraft } from "./support/backend"
import { openNode } from "./support/canvasHook"
import { pickOption, selectedValue } from "./support/select"
import { discard, seedCopy } from "./support/throwaway"

const EDIT = "e2e_fit_emergency"
const BIG = "e2e_fit_restart_instance"
const WORDS = "e2e_canvas_words"
/** Screenshots go to `E2E_SHOTS` when it is set (default: the test output). */
const SHOTS = `${process.env.E2E_SHOTS ?? "test-results"}/canvas-fit`

const canvasOf = (page: Page) => page.getByTestId("flow-canvas")
/** A step as drawn (an ending may be drawn beside the step that leads to it, under another node id). */
const card = (page: Page, id: string) =>
  canvasOf(page)
    .locator(".react-flow__node")
    .filter({ has: page.locator(`.fnode[data-step="${id}"]`) })
    .first()
const shape = (page: Page, id: string) => card(page, id).locator(".shape")

/** Where the step is stored now: its `layout.nodes.<id>.flow` position, or 'automatic' (none stored). */
async function posOf(page: Page, id: string): Promise<string> {
  const { layout } = await snapshotOf(page)
  const nodes =
    layout === null || layout === undefined ? undefined : objectAt(layout, "snapshot.layout").nodes
  const placed = nodes === undefined ? undefined : objectAt(nodes, "snapshot.layout.nodes")[id]
  const at = placed === undefined ? undefined : objectAt(placed, `layout.nodes.${id}`).flow

  return at ? JSON.stringify(at) : "automatic"
}

/** The flow canvas's snapshot: the working document (spec, layout and scenarios). */
async function snapshotOf(page: Page): Promise<JsonObject> {
  const snapshot = await page.evaluate(() => {
    const { __builderCanvas: hook } = window

    return hook?.snapshot()
  })

  return objectAt(snapshot, "canvas snapshot")
}

async function specOf(page: Page): Promise<JsonObject> {
  return objectAt((await snapshotOf(page)).spec, "snapshot.spec")
}

async function specNode(page: Page, id: string): Promise<JsonObject | undefined> {
  const node = objectAt((await specOf(page)).nodes, "spec.nodes")[id]

  return node === undefined ? undefined : objectAt(node, `spec.nodes.${id}`)
}

const specContext = async (page: Page) => objectAt((await specOf(page)).context, "spec.context")

async function settledZoom(page: Page): Promise<number> {
  const now = () =>
    canvasOf(page)
      .locator(".react-flow__viewport")
      .evaluate((el) => new DOMMatrix(getComputedStyle(el).transform).a)
  let last = await now()

  for (;;) {
    await page.waitForTimeout(150)
    const next = await now()

    if (next === last) return next

    last = next
  }
}

async function open(page: Page, graphId: string, steps: number): Promise<void> {
  await page.goto(`/graphs/${graphId}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText(`${steps} steps`)
  await expect(canvasOf(page)).toHaveAttribute("data-fit-zoom", /\d/)
}

async function drag(page: Page, id: string, dx: number, dy: number): Promise<void> {
  const box = defined(await shape(page, id).boundingBox(), "shape box")
  const [x, y] = [box.x + box.width / 2, box.y + box.height / 2]

  await page.mouse.move(x, y)
  await page.mouse.down()
  await page.mouse.move(x + dx / 3, y + dy / 3, { steps: 5 })
  await page.mouse.move(x + dx, y + dy, { steps: 10 })
  await page.mouse.up()
}

/** The open step's panel (the draft's one side column), its More options opened. */
async function panelOf(page: Page): Promise<Locator> {
  const panel = page.getByTestId("node-panel")

  await expect(panel).toBeVisible()
  const more = page.getByTestId("more-options")

  if (
    !(await more.evaluate((el) => {
      if (!(el instanceof HTMLDetailsElement)) throw new Error("more-options is not a details")

      return el.open
    }))
  )
    await more.locator(":scope > summary").click()

  return panel
}

test.describe("undo and redo cover moves and tidy up", () => {
  test.beforeEach(async () => {
    await seedCopy(EDIT, "emergency")
  })
  test.afterAll(() => discard(EDIT))

  test("a move is one undo step, and comes back with redo", async ({ page }) => {
    const errors: string[] = []

    page.on("pageerror", (e) => errors.push(e.message))
    await open(page, EDIT, 14)
    const start = await posOf(page, "safety_first")

    expect(start).toBe("automatic")
    await drag(page, "safety_first", 200, 60)
    await expect.poll(() => posOf(page, "safety_first")).not.toBe(start)
    const moved = await posOf(page, "safety_first")

    await page.keyboard.press("Escape")
    await canvasOf(page).getByTestId("flow-undo").click()
    await expect.poll(async () => posOf(page, "safety_first")).toEqual(start)
    await canvasOf(page).getByTestId("flow-redo").click()
    await expect.poll(async () => posOf(page, "safety_first")).toEqual(moved)
    // The keys do the same.
    await canvasOf(page)
      .locator(".react-flow__pane")
      .click({ position: { x: 5, y: 5 } })
    await page.keyboard.press("ControlOrMeta+z")
    await expect.poll(async () => posOf(page, "safety_first")).toEqual(start)
    await page.keyboard.press("ControlOrMeta+Shift+z")
    await expect.poll(async () => posOf(page, "safety_first")).toEqual(moved)
    expect(errors).toEqual([])
  })

  test("tidy up is undone and redone as one step", async ({ page }) => {
    await open(page, EDIT, 14)
    const start = await posOf(page, "safety_first")

    await drag(page, "safety_first", 260, 0)
    await expect.poll(() => posOf(page, "safety_first")).not.toBe(start)
    const dragged = await posOf(page, "safety_first")

    await page.keyboard.press("Escape")
    // Tidy up forgets the hand placement: the step is laid out automatically again.
    await canvasOf(page).getByTestId("flow-tidy").click()
    await expect.poll(() => posOf(page, "safety_first")).toBe("automatic")
    const tidied = await posOf(page, "safety_first")

    await canvasOf(page).getByTestId("flow-undo").click()
    await expect.poll(async () => posOf(page, "safety_first")).toEqual(dragged)
    await canvasOf(page).getByTestId("flow-redo").click()
    await expect.poll(async () => posOf(page, "safety_first")).toEqual(tidied)
  })
})

test.describe("the canvas fits the window", () => {
  test.beforeAll(async () => {
    await seedCopy(BIG, "restart_instance")
  })
  test.afterAll(() => discard(BIG))

  for (const viewport of [
    { width: 1600, height: 1000 },
    { width: 1280, height: 800 },
  ]) {
    test(`no overflow, and Fit shows all 61 steps at ${viewport.width}×${viewport.height}`, async ({
      page,
    }) => {
      await page.setViewportSize(viewport)
      await open(page, BIG, 61)
      const pane = defined(
        await canvasOf(page).locator(".react-flow").boundingBox(),
        "react-flow box",
      )

      // The canvas ends at the window's bottom and right.
      expect(pane.y + pane.height).toBeLessThanOrEqual(viewport.height + 0.5)
      expect(pane.x + pane.width).toBeLessThanOrEqual(viewport.width + 0.5)
      await canvasOf(page).getByTestId("flow-fit").click()
      const zoom = await settledZoom(page)

      // The flow canvas's bar at 1600×1000.
      if (viewport.width === 1600) expect(zoom).toBeGreaterThanOrEqual(0.35)

      const outside = await page.evaluate((p) => {
        const out: string[] = []

        document
          .querySelectorAll('[data-testid="flow-canvas"] .react-flow__node-step')
          .forEach((el) => {
            const r = el.getBoundingClientRect()

            if (
              r.left < p.x - 1 ||
              r.top < p.y - 1 ||
              r.right > p.x + p.width + 1 ||
              r.bottom > p.y + p.height + 1
            )
              out.push(el.getAttribute("data-id") ?? "?")
          })

        return out
      }, pane)

      expect(outside).toEqual([])
      // Zoomed out, every name is its short form, drawn large enough to read and never cut off.
      // Below 30% the stages' tiles cover the steps: then the tiles are what is read.
      await expect(canvasOf(page).locator(".flow-stage.far")).toHaveCount(1)
      const tiles = canvasOf(page).locator(".stage-tile")

      if (zoom < 0.3) await expect(tiles.first()).toBeVisible()
      else await expect(tiles).toHaveCount(0)

      const unreadable = await page.evaluate((tiled) => {
        const out: string[] = []

        document
          .querySelectorAll(
            `[data-testid="flow-canvas"] ${tiled ? ".stage-tile span" : ".fnode.k-step .name .short"}`,
          )
          .forEach((el) => {
            const r = el.getBoundingClientRect()
            const tile = el.closest(".stage-tile")?.getBoundingClientRect()

            if (!(el instanceof HTMLElement)) throw new Error("a name is not an element")

            // What a clamped name draws past its box still shows within the box's own padding.
            const room = parseFloat(getComputedStyle(el).paddingRight)
            const cut = tile
              ? r.top < tile.top || r.bottom > tile.bottom || r.left < tile.left
              : el.scrollWidth > el.offsetWidth + room + 1

            if (r.height < 7 || cut) out.push(el.textContent ?? "")
          })

        return out
      }, zoom < 0.3)

      expect(unreadable).toEqual([])

      await page.screenshot({ path: `${SHOTS}-restart-${viewport.width}.png` })
    })
  }
})

async function seedWords(): Promise<void> {
  await discardDraft(WORDS)
  const created = await fetch(`${API}/drafts`, {
    method: "POST",
    headers: { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" },
    body: JSON.stringify({ graph_id: WORDS, kind: "ROOT" }),
  })

  if (!created.ok) throw new Error(`create draft: HTTP ${created.status}`)

  const draft = parseDraftOut(await readJsonBody(created))

  await saveDraft(WORDS, draft, {
    spec: {
      ...draft.spec,
      graph: {
        ...objectAt(draft.spec.graph, "spec.graph"),
        title: "Canvas words",
        connectors: ["gpucloud"],
      },
      entry: "note_account",
      params: { restart_wait: "72h" },
      context: {
        account_id: { type: "string", source: "CUSTOMER" },
        opted_in: { type: "bool", source: "CUSTOMER" },
        restart_update: { type: "gpucloud.InstanceOperationEvent", source: "ENTERPRISE" },
      },
      responses: { hello: { text: { en: { default: "Your restart is registered." } } } },
      nodes: {
        note_account: {
          type: "SET",
          set: { "ctx.account_id": "'AK-1001'" },
          edges: { next: "act_1a2b3c4d" },
        },
        act_1a2b3c4d: { type: "ACT", edges: { confirmed: "wait_for_update" } },
        wait_for_update: {
          type: "WAIT_EVENT",
          source: "instance_operation",
          timeout: "params.restart_wait",
          save_as: "ctx.restart_update",
          edges: { next: "route_status", timeout: "done" },
        },
        route_status: {
          type: "BRANCH",
          switch: "ctx.restart_update.status",
          edges: { IN_PROGRESS: "tell", default: "route_opt_in", error: "done" },
        },
        route_opt_in: {
          type: "BRANCH",
          edges: { next: [{ when: "ctx.opted_in == true", to: "tell" }, { to: "done" }] },
        },
        tell: {
          type: "INFORM",
          message: "hello",
          guard: "ctx.opted_in",
          edges: { next: "done", skip: "done" },
        },
        done: { type: "COMPLETE", outcome: "NOT_RESTARTED" },
      },
    },
  })
}

test.describe("words on the cards and panels", () => {
  test.beforeEach(seedWords)
  test.afterAll(() => discardDraft(WORDS))

  test("derived names follow the step name; the key formula and setting keys are hidden", async ({
    page,
  }) => {
    const errors: string[] = []

    page.on("pageerror", (e) => errors.push(e.message))
    await open(page, WORDS, 7)
    await openNode(page, "act_1a2b3c4d")
    // Before an action is picked there is nothing to keep unique ("the same this conversation").
    await expect(page.getByTestId("field-idempotency_key-summary")).toHaveText(
      "Automatic once you pick what to do.",
    )
    const tool = page.getByTestId("field-tool")

    await tool.click()
    await tool.fill("restart instance")
    await expect(page.getByTestId("field-tool-option")).toHaveCount(1)
    await tool.press("Enter")
    await expect(tool).toHaveAttribute("data-value", "instances.restart")
    // Picking the action keeps duplicate prevention automatic, with no formula on screen.
    await expect(page.getByTestId("field-idempotency_key-summary")).toContainText(
      "Automatic: the same request",
    )
    await expect(page.getByTestId("field-idempotency_key-source")).toHaveCount(0)
    await expect(page.getByTestId("node-panel")).not.toContainText("traversal.id")
    // The author names the step: the saved value and the key follow.
    await page.getByTestId("node-name").fill("Restart it safely")
    await expect(page.getByTestId("action-saved")).toHaveText(
      "Saved for later steps as “Restart it safely”.",
    )
    await expect
      .poll(async () => (await specNode(page, "act_1a2b3c4d"))?.save_as)
      .toBe("ctx.restart_it_safely")
    await expect
      .poll(async () => {
        const key = (await specNode(page, "act_1a2b3c4d"))?.idempotency_key

        return typeof key === "string" ? key : JSON.stringify(key)
      })
      .toMatch(/^'restart_it_safely:' \+ /)
    await expect
      .poll(async () => Object.keys(await specContext(page)))
      .toContain("restart_it_safely")
    await expect
      .poll(async () => Object.keys(await specContext(page)))
      .not.toContain("act_1a2b3c4d")
    await expect(page.getByTestId("field-idempotency_key-summary")).toContainText("Automatic")
    // Little words stay little (never "Check IF instance can BE restarted").
    await page.getByTestId("node-name").fill("Check if it can be restarted")
    await expect(page.getByTestId("action-saved")).toHaveText(
      "Saved for later steps as “Check if it can be restarted”.",
    )
    await page.screenshot({ path: `${SHOTS}-action-named.png` })

    // A wait's time from Settings reads by its name in words, never `restart_wait`.
    await openNode(page, "wait_for_update")
    const panel = page.getByTestId("node-panel")

    await expect(panel).toContainText("3 days: “Restart wait”, set in Settings")
    await expect(panel).not.toContainText("restart_wait")
    expect(errors).toEqual([])
  })

  test("the split reads in plain words on the canvas and panel; conditions read forwards", async ({
    page,
  }) => {
    const errors: string[] = []

    page.on("pageerror", (e) => errors.push(e.message))
    await open(page, WORDS, 7)
    // The step: "Split by <field>" as its name, never "Decides by".
    const split = card(page, "route_status")

    await expect(split.locator(".name .full")).toHaveText("Split by Restart update › Status")
    await expect(split).not.toContainText("Decides by")
    // A condition and the "run only if" way out, in the fields' words.
    await shape(page, "route_opt_in").click()
    await expect(await panelOf(page)).toContainText("Opted in")
    await shape(page, "tell").click()
    await expect(await panelOf(page)).toContainText("Opted in")
    // The wait's way out says what the panel says.
    await shape(page, "wait_for_update").click()
    await expect((await panelOf(page)).getByTestId("exit-row-timeout")).toContainText(
      "If no update arrives in time",
    )

    // Panel: the other ways out are plain rows with the shared picker.
    await openNode(page, "route_status")
    const panel = page.getByTestId("node-panel")
    const others = page.getByTestId("branch-other-exits")

    await expect(others).not.toContainText("Other exits")
    await expect(panel).not.toContainText("error:")
    await expect(panel).not.toContainText("+ exit")
    await expect(others.getByTestId("exit-row-error")).toContainText("If something goes wrong")
    await expect(selectedValue(others.getByTestId("edge-error-target-0"))).toHaveValue("done")
    // Adding one: "+ another way out…" by its words, then the step.
    await pickOption(others.getByTestId("exit-add-label"), {
      label: "If information it needs is missing",
    })
    await pickOption(others.getByTestId("exit-add-target"), "done")
    await others.getByTestId("exit-add-apply").click()
    await expect(others.getByTestId("exit-row-unknown")).toContainText(
      "If information it needs is missing",
    )
    await expect
      .poll(async () => {
        const edges = (await specNode(page, "route_status"))?.edges

        return edges === undefined ? undefined : objectAt(edges, "route_status.edges").unknown
      })
      .toBe("done")
    await page.screenshot({ path: `${SHOTS}-split-panel.png` })
    expect(errors).toEqual([])
  })
})
