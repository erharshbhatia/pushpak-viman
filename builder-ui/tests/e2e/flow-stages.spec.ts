/**
 * Stages on the flow canvas, through real
 * gestures, on a throwaway 61-step copy of restart_instance this spec makes and deletes (never
 * another graph or draft):
 *
 * - the suggestion shows framed, one band per stage, and is not an edit;
 * - "Collapse all" draws one card per stage and Fits (never an edit); "Expand all" opens them;
 * - rename in place, merge with the next stage, "Start a new stage at", "Move to stage…" in the
 *   drawer, a step dragged into another stage's frame, "Re-suggest stages", undo and redo;
 * - the stage view (zoomed out): tiles and the Endings tile; a tile opens its stage;
 * - a step asked for inside a collapsed stage opens that stage; a shown path lights stage cards;
 * - the version viewer shows stages read-only.
 *
 * Each edit is saved through the UI and read back from the API: `layout.stages` changes, the spec
 * never does (so neither does its checksum), and the layout's notes and sections stay as seeded.
 */
import { expect, test, type Locator, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"
import { asObject } from "@/shared/lib/json"

import { listAt, objectAt, objectsAt, readJsonBody, textAt } from "../unit/support/json"
import { API } from "./support/backend"
import { objectIn } from "./support/builder-readers"
import { openStagesOnPath, showPath, stagesAction, stagesItem } from "./support/canvasBar"
import { pickOption } from "./support/select"
import {
  callDraft,
  parseDraft,
  sortKeys,
  version,
  type Draft,
  type Json,
  type Version,
} from "./support/throwaway"

const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }
const GRAPH = "e2e_flow_stages"
const SHOTS = "test-results/shots/flow-stages"

interface SavedStage {
  id: string
  title: string
  nodes: string[]
}

const canonical = (v: unknown): string => JSON.stringify(sortKeys(v))

/** Review aids another canvas wrote: the flow canvas must keep them as they are. */
const AIDS = {
  notes: [{ id: "note_1", text: "Kept as it is", x: 10, y: 20 }],
  sections: [
    {
      id: "section_1",
      title: "Kept too",
      x: 0,
      y: 0,
      width: 400,
      height: 300,
      collapsed: false,
      nodes: ["x"],
    },
  ],
}

async function discard(): Promise<void> {
  const response = await fetch(`${API}/drafts/${GRAPH}`, { method: "DELETE", headers: WRITE })

  if (!response.ok && response.status !== 404)
    throw new Error(`DELETE draft: HTTP ${response.status}`)
}

let v1: Version | null = null

/** A fresh throwaway draft: restart_instance v1's spec and scenarios, a layout with only notes and sections. */
async function seed(): Promise<Draft> {
  v1 ??= await version("restart_instance")
  await discard()
  const created = await callDraft("POST", "/drafts", {
    graph_id: GRAPH,
    kind: "ROOT",
    from_version: null,
  })
  const spec = { ...v1.spec, graph: { ...objectAt(v1.spec.graph, "spec.graph"), id: GRAPH } }

  return callDraft(
    "PUT",
    `/drafts/${GRAPH}`,
    { spec, layout: { ...AIDS }, scenarios: v1.scenarios },
    { "If-Match": `"${created.revision}"` },
  )
}

const draft = () => callDraft("GET", `/drafts/${GRAPH}`)
const stagesOf = (d: Draft): SavedStage[] | null => {
  const stages = d.layout?.stages

  if (stages === undefined || stages === null) return null

  return objectsAt(stages, "layout.stages").map((stage, i) => ({
    id: textAt(stage.id, `layout.stages[${i}].id`),
    title: textAt(stage.title, `layout.stages[${i}].title`),
    nodes: listAt(stage.nodes, `layout.stages[${i}].nodes`).map((n) => textAt(n, "stage node")),
  }))
}

/** How many stages the canvas suggests for the seeded copy, read by `open`. */
let suggested = 0

async function open(page: Page): Promise<Locator> {
  await page.goto(`/graphs/${GRAPH}/draft`)
  const canvas = page.getByTestId("flow-canvas")

  await expect(canvas).toHaveAttribute("data-editable", "true")
  await expect(canvas).toHaveAttribute("data-steps", "61")
  await expect(canvas).toHaveAttribute("data-fit-zoom", /\d/)
  await expect(canvas).toHaveAttribute("data-stages", /\d/)
  suggested = Number(await canvas.getAttribute("data-stages"))
  // The tests below name stages up to the fifth.
  expect(suggested).toBeGreaterThanOrEqual(5)

  return canvas
}

/** Save through the UI and read the draft back; the spec is never changed by a stage edit. */
async function save(page: Page, before: Draft): Promise<Draft> {
  await page.getByTestId("save-draft").click()
  await expect.poll(async () => (await draft()).revision).toBeGreaterThan(before.revision)
  const after = await draft()

  expect(canonical(after.spec)).toBe(canonical(before.spec))
  expect(canonical({ notes: after.layout?.notes, sections: after.layout?.sections })).toBe(
    canonical(AIDS),
  )

  return after
}

const frame = (canvas: Locator, stageId: string) =>
  canvas.locator(`[data-testid="stage-frame"][data-stage="${stageId}"][data-part="0"]`)
const shape = (canvas: Locator, id: string) =>
  canvas.locator(`.react-flow__node[data-id="${id}"] .shape`)

async function centreOf(target: Locator): Promise<{ x: number; y: number }> {
  const box = defined(await target.boundingBox(), "target box")

  return { x: box.x + box.width / 2, y: box.y + box.height / 2 }
}

async function drag(
  page: Page,
  from: { x: number; y: number },
  to: { x: number; y: number },
): Promise<void> {
  await page.mouse.move(from.x, from.y)
  await page.mouse.down()
  await page.mouse.move(from.x + (to.x - from.x) / 3, from.y + (to.y - from.y) / 3, { steps: 5 })
  await page.mouse.move(to.x, to.y, { steps: 10 })
  await page.mouse.up()
}

/**
 * Waits until Fit's animation ends: a press on a step mid-animation can land on the empty canvas,
 * and dragging from there pans the view instead of moving the step.
 */
async function viewSettled(canvas: Locator): Promise<void> {
  const viewport = canvas.locator(".react-flow__viewport")
  let last = ""

  await expect
    .poll(
      async () => {
        const now = await viewport.evaluate((el) => getComputedStyle(el).transform)
        const same = now === last

        last = now

        return same
      },
      { intervals: [100] },
    )
    .toBe(true)
}

/** The steps drawn inside a stage's first frame (by where they are on screen). */
async function stepsIn(canvas: Locator, stageId: string): Promise<string[]> {
  const box = defined(await frame(canvas, stageId).boundingBox(), "stage frame box")
  const out: string[] = []

  for (const el of await canvas.locator(".react-flow__node .fnode.k-step").all()) {
    const b = await el.boundingBox()

    if (!b) continue

    const cx = b.x + b.width / 2
    const cy = b.y + b.height / 2

    if (cx > box.x && cx < box.x + box.width && cy > box.y && cy < box.y + box.height)
      out.push(defined(await el.getAttribute("data-step"), "step id"))
  }

  return out
}

/** The node ids a node's edges lead to (any shape of `edges`). */
function targetsOf(spec: Json, id: string): string[] {
  const nodes = objectAt(spec.nodes, "spec.nodes")
  const out: string[] = []
  const walk = (v: unknown) => {
    if (typeof v === "string" && v in nodes) out.push(v)
    else if (Array.isArray(v)) v.forEach(walk)
    else if (v && typeof v === "object") Object.values(v).forEach(walk)
  }

  walk(asObject(nodes[id]).edges)

  return out
}

const zoomOf = async (canvas: Locator) => Number(await canvas.getAttribute("data-fit-zoom"))

test.describe.configure({ mode: "serial" })

/** Drafts of others this spec must never touch (spec, layout, scenarios), read at the start. */
const WATCHED = ["restart_instance", "usage_and_cost"]
const watched = new Map<string, string>()
const watchedNow = async (id: string) => {
  const response = await fetch(`${API}/drafts/${id}`)

  if (response.status === 404) return "none"

  const d = parseDraft(await readJsonBody(response))

  return canonical({ spec: d.spec, layout: d.layout, scenarios: d.scenarios })
}

test.describe("stages on the flow canvas", () => {
  test.beforeAll(async () => {
    for (const id of WATCHED) watched.set(id, await watchedNow(id))
  })
  test.afterAll(async () => {
    await discard()

    for (const id of WATCHED)
      expect(await watchedNow(id), `${id} draft changed`).toBe(watched.get(id))
  })

  test("the suggestion shows framed, one band per stage, Fit ≥ 35%, and is not an edit", async ({
    page,
  }) => {
    await seed()
    const canvas = await open(page)

    // Every stage has a frame with its name and step count; a long stage wraps over rows.
    await expect(canvas.locator('[data-testid="stage-frame"][data-part="0"]')).toHaveCount(
      suggested,
    )
    await expect(frame(canvas, "stage_1").getByTestId("stage-count")).toHaveText(/^\d+ steps?$/)
    expect(await zoomOf(canvas)).toBeGreaterThanOrEqual(0.35)
    await expect(canvas.getByTestId("flow-undo")).toBeDisabled()
    await expect(await stagesItem(page, "flow-resuggest")).toHaveAttribute("aria-disabled", "true")
    await page.keyboard.press("Escape")
    await expect(page.getByTestId("canvas-status")).not.toContainText("unsaved")
    await page.screenshot({ path: `${SHOTS}/flow-stages-expanded-fit.png` })
  })

  test("Collapse all: one card per stage at Fit; Expand all; neither is an edit", async ({
    page,
  }) => {
    await seed()
    const canvas = await open(page)
    const expanded = await zoomOf(canvas)

    await stagesAction(page, "flow-collapse-all")
    await expect(canvas).toHaveAttribute("data-collapsed", String(suggested))
    await expect(canvas.getByTestId("stage-card")).toHaveCount(suggested)
    await expect(canvas.locator(".react-flow__node .fnode.k-step")).toHaveCount(0)
    await expect(canvas.getByTestId("stage-frame")).toHaveCount(0)
    await expect.poll(() => zoomOf(canvas)).toBeGreaterThan(expanded)
    expect(await zoomOf(canvas)).toBeGreaterThanOrEqual(0.6)
    // A card names its ways out; lines join the cards along the main path.
    await expect(canvas.getByTestId("stage-card-exits").first()).toContainText("→")
    expect(await canvas.locator(".react-flow__edge").count()).toBeGreaterThan(3)
    await expect(canvas.getByTestId("flow-undo")).toBeDisabled()
    await expect(page.getByTestId("canvas-status")).not.toContainText("unsaved")
    await page.screenshot({ path: `${SHOTS}/flow-stages-collapsed-fit.png` })

    // One card opens with ▸; Expand all opens the rest, and Fit comes back.
    await canvas
      .locator('[data-testid="stage-card"][data-stage="stage_2"]')
      .getByTestId("stage-expand")
      .click()
    await expect(canvas).toHaveAttribute("data-collapsed", String(suggested - 1))
    await expect(frame(canvas, "stage_2")).toBeVisible()
    await stagesAction(page, "flow-expand-all")
    await expect(canvas).toHaveAttribute("data-collapsed", "0")
    await expect(canvas.getByTestId("stage-card")).toHaveCount(0)
    await expect.poll(() => zoomOf(canvas)).toBeCloseTo(expanded, 3)
    const d = await draft()

    expect(stagesOf(d)).toBeNull()
  })

  test("rename in place, with undo and redo; saved in layout.stages only", async ({ page }) => {
    const before = await seed()
    const canvas = await open(page)
    const title = frame(canvas, "stage_2").getByTestId("stage-title")
    const old = await title.inputValue()

    await title.fill("Check the cooldown first")
    await title.press("Enter")
    await expect(title).toHaveValue("Check the cooldown first")
    await expect(page.getByTestId("canvas-status")).toContainText("unsaved")
    await canvas.getByTestId("flow-undo").click()
    await expect(title).toHaveValue(old)
    await page.keyboard.press("ControlOrMeta+Shift+z")
    await expect(title).toHaveValue("Check the cooldown first")
    // Escape leaves the name as it was.
    await title.fill("Not this")
    await title.press("Escape")
    await expect(title).toHaveValue("Check the cooldown first")
    const after = await save(page, before)
    const saved = defined(stagesOf(after), "saved stages")

    expect(saved).toHaveLength(suggested)
    expect(defined(saved[1], "second saved stage").title).toBe("Check the cooldown first")
    // Kept after a reload, and the re-suggest is offered now.
    await page.reload()
    await expect(frame(canvas, "stage_2").getByTestId("stage-title")).toHaveValue(
      "Check the cooldown first",
    )
    await expect(await stagesItem(page, "flow-resuggest")).not.toHaveAttribute(
      "aria-disabled",
      "true",
    )
    await page.keyboard.press("Escape")
  })

  test("merge with the next stage, then start a new stage at a step; undo each", async ({
    page,
  }) => {
    const before = await seed()
    const canvas = await open(page)
    const first = await frame(canvas, "stage_1").getByTestId("stage-title").inputValue()

    await frame(canvas, "stage_1").getByTestId("stage-menu").click()
    await frame(canvas, "stage_1").getByTestId("stage-merge").click()
    await expect(canvas).toHaveAttribute("data-stages", String(suggested - 1))
    await canvas.getByTestId("flow-undo").click()
    await expect(canvas).toHaveAttribute("data-stages", String(suggested))
    await canvas.getByTestId("flow-redo").click()
    await expect(canvas).toHaveAttribute("data-stages", String(suggested - 1))
    let after = await save(page, before)

    expect(stagesOf(after)).toHaveLength(suggested - 1)
    // The first keeps its name and takes the second's steps.
    expect(defined(defined(stagesOf(after), "saved stages")[0], "first stage").title).toBe(first)

    // "Start a new stage at": the third stage splits in two.
    const third = frame(canvas, "stage_3")

    await third.getByTestId("stage-menu").click()
    const options = third.getByTestId("stage-split").locator("option")
    const at = defined(await options.nth(2).getAttribute("value"), "stage option value")
    // The step listed before it (in reading order) stays in the old stage.
    const before2 = defined(await options.nth(1).getAttribute("value"), "stage option value")

    await third.getByTestId("stage-split").selectOption(at)
    await expect(canvas).toHaveAttribute("data-stages", String(suggested))
    const merged = after

    after = await save(page, merged)
    const saved = defined(stagesOf(after), "saved stages")

    expect(saved).toHaveLength(suggested)
    // The new stage holds the step picked (and those after it as drawn), not the one before it.
    const split = defined(
      saved.find((s) => s.title.endsWith("(2)")),
      "copied stage (2)",
    )

    expect(split.nodes).toContain(at)
    expect(split.nodes).not.toContain(before2)
  })

  test("Move to stage… in the drawer, and a step dragged into another stage’s frame", async ({
    page,
  }) => {
    const before = await seed()
    const canvas = await open(page)
    const inThird = await stepsIn(canvas, "stage_3")
    const step = defined(inThird[inThird.length - 1], "last step in the third stage")

    await shape(canvas, step).click()
    const more = page.getByTestId("more-options")

    const expanded = await more.evaluate((el) => {
      if (!(el instanceof HTMLDetailsElement)) throw new Error("more options is not a details")

      return el.open
    })

    if (!expanded) await more.locator(":scope > summary").click()

    await pickOption(page.getByTestId("drawer-stage"), "stage_4")
    let after = await save(page, before)

    expect(
      defined(
        defined(stagesOf(after), "saved stages").find((s) => s.id === "stage_4"),
        "stage stage_4",
      ).nodes,
    ).toContain(step)
    expect(
      defined(
        defined(stagesOf(after), "saved stages").find((s) => s.id === "stage_3"),
        "stage stage_3",
      ).nodes,
    ).not.toContain(step)
    await page.getByTestId("node-panel").getByRole("button", { name: "Close editor" }).click()

    // Drag: a step of the third stage dropped inside the fifth stage's frame joins it.
    const moved = defined((await stepsIn(canvas, "stage_3"))[1], "second step in stage_3")

    await canvas.getByTestId("flow-fit").click()
    await viewSettled(canvas)
    await drag(page, await centreOf(shape(canvas, moved)), await centreOf(frame(canvas, "stage_5")))
    await expect(canvas).toHaveAttribute("data-placed", /\d/)
    const placed = after

    after = await save(page, placed)
    expect(
      defined(
        defined(stagesOf(after), "saved stages").find((s) => s.id === "stage_5"),
        "stage stage_5",
      ).nodes,
    ).toContain(moved)
    // The drop is one undo step: the move and the stage go back together.
    await canvas.getByTestId("flow-undo").click()
    await expect(canvas).not.toHaveAttribute("data-placed", /\d/)
    await page.screenshot({ path: `${SHOTS}/flow-stages-moved.png` })
  })

  test("Re-suggest stages forgets the author’s; undo brings them back", async ({ page }) => {
    const before = await seed()
    const canvas = await open(page)
    const title = frame(canvas, "stage_1").getByTestId("stage-title")

    await title.fill("Mine")
    await title.press("Enter")
    let after = await save(page, before)

    expect(defined(defined(stagesOf(after), "saved stages")[0], "first stage").title).toBe("Mine")
    await stagesAction(page, "flow-resuggest")
    await expect(title).not.toHaveValue("Mine")
    await expect(await stagesItem(page, "flow-resuggest")).toHaveAttribute("aria-disabled", "true")
    await page.keyboard.press("Escape")
    const renamed = after

    after = await save(page, renamed)
    expect(stagesOf(after)).toBeNull()
    await canvas.getByTestId("flow-undo").click()
    await expect(title).toHaveValue("Mine")
  })

  test("the stage view: zoomed out, a tile per stage and the endings; a tile opens its stage", async ({
    page,
  }) => {
    await seed()
    const canvas = await open(page)
    const pane = canvas.locator(".react-flow__pane")
    const at = await centreOf(pane)

    await page.mouse.move(at.x, at.y)

    for (let i = 0; i < 8 && (await canvas.getAttribute("data-stage-view")) !== "true"; i++)
      await page.mouse.wheel(0, 400)

    await expect(canvas).toHaveAttribute("data-stage-view", "true")
    await expect(canvas.getByTestId("stage-tile").first()).toBeVisible()
    expect(
      new Set(
        await canvas
          .getByTestId("stage-tile")
          .evaluateAll((els) => els.map((e) => e.dataset.stage)),
      ).size,
    ).toBe(suggested)
    // A wrapped stage has a frame per row, and a tile over each.
    expect(await canvas.getByTestId("stage-tile").count()).toBe(
      await canvas.getByTestId("stage-frame").count(),
    )
    await expect(canvas.getByTestId("endings-tile")).toContainText("endings")
    await page.screenshot({ path: `${SHOTS}/flow-stages-stage-view.png` })
    await canvas.locator('[data-testid="stage-tile"][data-stage="stage_3"]').first().click()
    await expect(canvas).not.toHaveAttribute("data-stage-view", "true")
    await expect(frame(canvas, "stage_3")).toBeInViewport()
  })

  test('"N problems inside" on the frame, the card and the tile of the stage with a finding', async ({
    page,
  }) => {
    const seeded = await seed()
    // One step says a message that does not exist: a finding on that step after validation.
    const spec = structuredClone(seeded.spec)

    objectIn(spec, "nodes", "tell_started").message = "no_such_message"
    const before = await callDraft(
      "PUT",
      `/drafts/${GRAPH}`,
      { spec, layout: seeded.layout, scenarios: seeded.scenarios },
      { "If-Match": `"${seeded.revision}"` },
    )
    const canvas = await open(page)

    await expect(canvas.getByTestId("stage-problems")).toHaveCount(0)
    // The stage whose frame (any row of it) holds the step.
    const stepAt = await centreOf(shape(canvas, "tell_started"))
    const stageId = await canvas.locator('[data-testid="stage-frame"]').evaluateAll(
      (els, p) =>
        els
          .find((el) => {
            const r = el.getBoundingClientRect()

            return p.x > r.left && p.x < r.right && p.y > r.top && p.y < r.bottom
          })
          ?.getAttribute("data-stage") ?? "",
      stepAt,
    )

    expect(stageId).not.toBe("")
    await page.getByRole("button", { name: "Run validation" }).click()
    await expect(page.getByTestId("validation")).toContainText(/to fix/)
    await page.getByTestId("validation").locator("summary").click()
    // The frame says it.
    await expect(frame(canvas, stageId).getByTestId("stage-problems")).toHaveText(
      /^\d+ problems? inside$/,
    )
    const said = defined(
      await frame(canvas, stageId).getByTestId("stage-problems").textContent(),
      "stage-problems text",
    )

    // Collapsed, its card says it.
    await frame(canvas, stageId).getByTestId("stage-toggle").click()
    const card = canvas.locator(`[data-testid="stage-card"][data-stage="${stageId}"]`)

    await expect(card.getByTestId("stage-problems")).toContainText(said)
    // Zoomed out to the stage view, its tile says it.
    const pane = canvas.locator(".react-flow__pane")
    const at = await centreOf(pane)

    await page.mouse.move(at.x, at.y)

    for (let i = 0; i < 8 && (await canvas.getAttribute("data-stage-view")) !== "true"; i++)
      await page.mouse.wheel(0, 400)

    await expect(canvas).toHaveAttribute("data-stage-view", "true")
    await expect(
      canvas.locator(`[data-testid="stage-tile"][data-stage="${stageId}"]`).first(),
    ).toContainText(/\d+ problems?/)
    // Reading problems, collapsing and zooming are not edits.
    await expect(page.getByTestId("canvas-status")).not.toContainText("unsaved")
    expect((await draft()).revision).toBe(before.revision)
  })

  test("a step asked for inside a collapsed stage opens it; a shown path lights the stage cards", async ({
    page,
  }) => {
    await seed()
    const canvas = await open(page)
    // Names as the canvas shows them, before anything is hidden.
    const names = new Map<string, string>()

    for (const el of await canvas.locator(".react-flow__node .fnode.k-step").all())
      names.set(
        defined(await el.getAttribute("data-step"), "step id"),
        ((await el.getAttribute("title")) ?? "").replace(/^[^:]+: /, ""),
      )

    const second = await stepsIn(canvas, "stage_2")
    const third = await stepsIn(canvas, "stage_3")

    await frame(canvas, "stage_2").getByTestId("stage-toggle").click()
    await expect(canvas.locator('[data-testid="stage-card"][data-stage="stage_2"]')).toBeVisible()

    for (const id of second) await expect(shape(canvas, id)).toHaveCount(0)

    // A line from the step before the stage now ends at its card.
    expect(
      await canvas.locator('.react-flow__edge[data-id$="->stage:stage_2"]').count(),
    ).toBeGreaterThan(0)
    // The panel's "Reached from" names a hidden step: following it opens the stage.
    const { spec } = defined(v1, "restart_instance v1")
    const into = defined(
      third.find((id) => second.some((h) => targetsOf(spec, h).includes(id))),
      "third-stage step reached from the second stage",
    )
    const hidden = defined(
      second.find((h) => targetsOf(spec, h).includes(into)),
      `second-stage step that leads to ${into}`,
    )

    await shape(canvas, into).click()
    const reached = page.getByTestId("reached-from")

    await reached.locator("summary").click()
    await reached
      .getByRole("button", { name: defined(names.get(hidden), `name of ${hidden}`), exact: true })
      .first()
      .click()
    await expect(canvas.locator('[data-testid="stage-card"][data-stage="stage_2"]')).toHaveCount(0)
    await expect(frame(canvas, "stage_2")).toBeVisible()
    await expect(page.getByTestId("node-panel")).toHaveAttribute(
      "aria-label",
      `Step ${defined(names.get(hidden), `name of ${hidden}`)}`,
    )

    // A shown path (the views bar's "Show a path"): with every stage collapsed and the
    // stages left closed, the cards it passes through light up.
    await stagesAction(page, "flow-collapse-all")
    await openStagesOnPath(page, false)
    await showPath(page, "scenario:0")
    await expect(canvas.locator('[data-testid="stage-card"][data-path="on"]').first()).toBeVisible()
  })
})

test("version viewer: stages drawn read-only, they collapse, nothing is written", async ({
  page,
}) => {
  const writes: string[] = []

  page.on("request", (r) => {
    if (new URL(r.url()).pathname.startsWith("/v1/") && r.method() !== "GET") writes.push(r.url())
  })
  await page.goto(`/graphs/restart_instance/v/1`)
  const canvas = page.getByTestId("flow-canvas")

  await expect(canvas).toHaveAttribute("data-stages", /\d/)
  const stages = Number(await canvas.getAttribute("data-stages"))

  expect(stages).toBeGreaterThanOrEqual(5)
  await expect(canvas.getByTestId("stage-title").first()).toBeDisabled()
  await expect(canvas.getByTestId("stage-menu")).toHaveCount(0)
  await expect(await stagesItem(page, "flow-resuggest")).toHaveCount(0)
  await page.keyboard.press("Escape")
  await expect(page.getByRole("menu")).toHaveCount(0)
  await stagesAction(page, "flow-collapse-all")
  await expect(canvas.getByTestId("stage-card")).toHaveCount(stages)
  expect(writes).toEqual([])
})
