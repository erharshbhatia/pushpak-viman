/**
 * On every stored graph, each kind of canvas edit,
 * made with real gestures on the flow canvas and saved through the UI to the real draft API,
 * changes only what it is for:
 *
 * - move, stage edit and collapse never change the spec or the scenarios, so neither the graph
 *   checksum (`spec_checksum`) nor the check's key (`candidate_checksum`); they write only
 *   `layout.nodes.<id>.flow` (move) or `layout.stages` (stage edit), and collapse writes nothing;
 * - connect and reconnect change only the source node; delete only the deleted node and the nodes
 *   that led to it (and the start, when it was the start); add only the new node;
 * - the review aids another canvas wrote (`layout.notes`, `layout.sections`) are kept as they are.
 *
 * The checksums are the engine's: the first test checks `checksum.ts` against the `checksum` the
 * API returns for every published version. Each graph is copied to a throwaway draft
 * (`e2e_rt_<graph>`, its spec, scenarios and kind; the layout holds only review aids), which this
 * spec deletes; every other draft is checked unchanged at the end.
 */
import { expect, test, type Locator, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { listAt, objectAt, objectMapAt, objectsAt, textAt } from "../unit/support/json"
import { stagesAction } from "./support/canvasBar"
import { candidateChecksum, changedPaths, specChecksum } from "./support/checksum"
import {
  call,
  discard,
  draftOf as draftById,
  otherDrafts,
  seedCopy,
  version,
  type Draft,
  type Json,
} from "./support/throwaway"

const PREFIX = "e2e_rt_"
/** The stored graphs (tests/fixtures/graphs): every published graph of the test backend. */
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
/** The ones big enough for suggested stages: the stage edits run on these. */
const STAGED = new Set([
  "check_slowdown",
  "diagnose_gpu_issue",
  "restart_instance",
  "usage_and_cost",
])
/** Review aids another canvas wrote: kept as they are by every edit. */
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
      nodes: [],
    },
  ],
}
const LAYOUT = { format: "workflowbuilder-sdk/1", direction: "DOWN", nodes: {}, ...AIDS }

/** A throwaway draft holding `graphId` v1's spec (under the throwaway id), scenarios and kind. */
const seed = (graphId: string) => seedCopy(PREFIX + graphId, graphId, LAYOUT)
const draftOf = (graphId: string) => draftById(PREFIX + graphId)

async function open(page: Page, graphId: string): Promise<Locator> {
  await page.goto(`/graphs/${PREFIX}${graphId}/draft`)
  const canvas = page.getByTestId("flow-canvas")

  await expect(canvas).toHaveAttribute("data-editable", "true")
  await expect(canvas).toHaveAttribute("data-fit-zoom", /\d/)
  await expect(page.getByTestId("canvas-status")).toContainText("steps")

  return canvas
}

async function save(page: Page, graphId: string, before: Draft): Promise<Draft> {
  await page.getByTestId("save-draft").click()
  await expect.poll(async () => (await draftOf(graphId)).revision).toBeGreaterThan(before.revision)

  return draftOf(graphId)
}

/** A step's drawing: its own node, or its ending marker when it is drawn only as one. */
const node = (canvas: Locator, id: string) =>
  canvas
    .locator(
      `.react-flow__node[data-id="${id}"], .react-flow__node:has(.fnode.k-end[data-step="${id}"])`,
    )
    .first()
const shape = (canvas: Locator, id: string) => node(canvas, id).locator(".shape")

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
 * The steps drawn as nodes (not folded into an ending marker), in document order. A graph so small
 * that only one step is not an ending counts its ending markers too: a line can go to them.
 */
async function drawnSteps(canvas: Locator, spec: Json): Promise<string[]> {
  const idsOf = (selector: string) =>
    canvas.locator(`.react-flow__node ${selector}`).evaluateAll((els) =>
      els.map((el) => {
        const id = el.getAttribute("data-step")

        if (id === null) throw new Error("Missing a drawn node's step")

        return id
      }),
    )
  const steps = await idsOf(".fnode.k-step[data-step]")
  const drawn = new Set(steps.length > 1 ? steps : [...steps, ...(await idsOf(".fnode.k-end"))])

  return Object.keys(objectAt(spec.nodes, "spec.nodes")).filter((id) => drawn.has(id))
}

/** The node ids `id`'s edges lead to (any shape of `edges`). */
function targetsOf(spec: Json, id: string): string[] {
  const nodes = objectAt(spec.nodes, "spec.nodes")
  const out: string[] = []
  const walk = (v: unknown) => {
    if (typeof v === "string" && v in nodes) out.push(v)
    else if (Array.isArray(v)) v.forEach(walk)
    else if (v && typeof v === "object") Object.values(v).forEach(walk)
  }

  const step = nodes[id]

  walk(step === undefined ? undefined : objectAt(step, `nodes.${id}`).edges)

  return out
}

const isFinish = (spec: Json, id: string) =>
  objectAt(objectAt(spec.nodes, "spec.nodes")[id], `nodes.${id}`).type === "COMPLETE"

/** What changed, as paths of the spec, the layout and the scenarios; and both checksums. */
function changes(before: Draft, after: Draft) {
  return {
    spec: changedPaths(before.spec, after.spec),
    layout: changedPaths(before.layout, after.layout),
    scenarios: changedPaths(before.scenarios, after.scenarios),
    sameChecksum: specChecksum(before.spec) === specChecksum(after.spec),
    sameCandidate:
      candidateChecksum(before.spec, before.scenarios) ===
      candidateChecksum(after.spec, after.scenarios),
  }
}

function expectAidsKept(after: Draft): void {
  expect(after.layout?.notes).toEqual(AIDS.notes)
  expect(after.layout?.sections).toEqual(AIDS.sections)
}

const only = (paths: string[], allowed: RegExp) => paths.filter((p) => !allowed.test(p))

/** Another drawn step `id` does not lead to yet. */
const unlinkedFrom = (spec: Json, steps: readonly string[], id: string): string | undefined =>
  steps.find((other) => other !== id && !targetsOf(spec, id).includes(other))

test.describe.configure({ mode: "serial" })

const others = new Map<string, string>()

test.beforeAll(async () => {
  for (const [id, value] of await otherDrafts(PREFIX)) others.set(id, value)
})
test.afterAll(async () => {
  for (const graphId of STORED) await discard(PREFIX + graphId)

  const now = await otherDrafts(PREFIX)

  expect([...now.keys()].toSorted()).toEqual([...others.keys()].toSorted())

  for (const [id, value] of others) expect(now.get(id), `${id} draft changed`).toBe(value)
})

test("the checksum here is the engine’s: it matches the API on every published version", async () => {
  const graphs = objectsAt(await call("GET", "/graphs"), "graphs")
  const published = graphs
    .filter((g) => listAt(g.versions, "graph.versions").length > 0)
    .map((g) => textAt(g.graph_id, "graph.graph_id"))

  expect(published).toEqual(expect.arrayContaining(STORED))

  for (const graphId of STORED) {
    const v = await version(graphId)

    expect(specChecksum(v.spec), graphId).toBe(v.checksum)
  }
})

for (const graphId of STORED) {
  test.describe(graphId, () => {
    let errors: string[] = []

    test.beforeEach(({ page }) => {
      errors = []
      page.on("pageerror", (e) => errors.push(e.message))
    })
    test.afterEach(() => expect(errors).toEqual([]))

    test("move: only layout.nodes.<id>.flow; the spec, scenarios and checksums unchanged", async ({
      page,
    }) => {
      const before = await seed(graphId)
      const canvas = await open(page, graphId)
      const [id] = await drawnSteps(canvas, before.spec)
      const from = await centreOf(shape(canvas, defined(id, "first drawn step")))

      await drag(page, from, { x: from.x + 24, y: from.y + 18 })
      await expect(canvas).toHaveAttribute("data-placed", /\d/)
      const after = await save(page, graphId, before)
      const c = changes(before, after)

      expect(c.spec).toEqual([])
      expect(c.scenarios).toEqual([])
      expect(c.sameChecksum).toBe(true)
      expect(c.sameCandidate).toBe(true)
      expect(c.layout.length).toBeGreaterThan(0)
      expect(only(c.layout, /^nodes\.[^.]+$/)).toEqual([])
      const placed = objectMapAt(objectAt(after.layout, "layout").nodes, "layout.nodes")

      for (const key of Object.keys(placed))
        expect(Object.keys(defined(placed[key], `placed position of ${key}`)), key).toEqual([
          "flow",
        ])

      expect(Object.keys(placed)).toContain(id)
      expectAidsKept(after)
    })

    if (STAGED.has(graphId)) {
      test("stage edit: only layout.stages; the spec, scenarios and checksums unchanged", async ({
        page,
      }) => {
        const before = await seed(graphId)
        const canvas = await open(page, graphId)

        const title = canvas
          .locator('[data-testid="stage-frame"][data-part="0"]')
          .first()
          .getByTestId("stage-title")

        await title.fill("Renamed by the round trip")
        await title.press("Enter")
        await expect(page.getByTestId("canvas-status")).toContainText("unsaved")
        const after = await save(page, graphId, before)
        const c = changes(before, after)

        expect(c.spec).toEqual([])
        expect(c.scenarios).toEqual([])
        expect(c.sameChecksum).toBe(true)
        expect(c.sameCandidate).toBe(true)
        expect(c.layout).toEqual(["stages"])
        const stages = objectsAt(objectAt(after.layout, "layout").stages, "layout.stages")

        expect(defined(stages[0], "first stage").title).toBe("Renamed by the round trip")
        // Every node is in exactly one saved stage.
        const members = stages
          .flatMap((s) => listAt(s.nodes, "stage.nodes").map((n) => textAt(n, "stage node")))
          .toSorted()

        expect(members).toEqual([...new Set(members)])
        expectAidsKept(after)
      })

      test("collapse: nothing written; saved with a stage edit, only layout.stages", async ({
        page,
      }) => {
        const before = await seed(graphId)
        const canvas = await open(page, graphId)
        const puts: string[] = []

        page.on("request", (r) => {
          if (r.method() !== "GET" && new URL(r.url()).pathname.includes("/drafts/"))
            puts.push(r.method())
        })
        const frames = canvas.locator('[data-testid="stage-frame"][data-part="0"]')
        const count = await frames.count()

        expect(count).toBeGreaterThan(1)
        await stagesAction(page, "flow-collapse-all")
        await expect(canvas).toHaveAttribute("data-collapsed", String(count))
        await expect(page.getByTestId("canvas-status")).not.toContainText("unsaved")
        await expect(canvas.getByTestId("flow-undo")).toBeDisabled()
        // Open one stage again; the others stay collapsed while a stage is renamed and saved.
        await canvas.getByTestId("stage-card").first().getByTestId("stage-expand").click()
        await expect(canvas).toHaveAttribute("data-collapsed", String(count - 1))
        await expect(page.getByTestId("canvas-status")).not.toContainText("unsaved")
        expect(puts).toEqual([])
        expect((await draftOf(graphId)).revision).toBe(before.revision)
        const title = frames.first().getByTestId("stage-title")

        await title.fill("Renamed while others are collapsed")
        await title.press("Enter")
        const after = await save(page, graphId, before)
        const c = changes(before, after)

        expect(c.spec).toEqual([])
        expect(c.scenarios).toEqual([])
        expect(c.sameChecksum).toBe(true)
        expect(c.sameCandidate).toBe(true)
        expect(c.layout).toEqual(["stages"])
        expectAidsKept(after)
      })
    } else
      test("no stages are suggested (fewer than two), and opening it writes nothing", async ({
        page,
      }) => {
        const before = await seed(graphId)
        const canvas = await open(page, graphId)

        await expect(canvas.getByTestId("stage-frame")).toHaveCount(0)
        expect(await canvas.getAttribute("data-stages")).toBeFalsy()
        await expect(page.getByTestId("canvas-status")).not.toContainText("unsaved")
        expect((await draftOf(graphId)).revision).toBe(before.revision)
      })

    test("connect: only the source node changes, and never into two plain targets", async ({
      page,
    }) => {
      const before = await seed(graphId)
      const canvas = await open(page, graphId)
      const steps = await drawnSteps(canvas, before.spec)
      let from = ""

      let to = ""

      for (const id of steps) {
        if (from || (await node(canvas, id).locator(".new-exit").count()) === 0) continue

        to = unlinkedFrom(before.spec, steps, id) ?? ""

        if (to) from = id
      }

      expect(from).not.toBe("")

      await shape(canvas, from).hover()
      await drag(
        page,
        await centreOf(node(canvas, from).locator(".new-exit")),
        await centreOf(shape(canvas, to)),
      )
      // Which way out (when there is a choice), then replace a used one.
      const picker = page.getByTestId("exit-picker")
      const ask = page.getByTestId("connect-choice")

      await expect(picker.or(ask)).toBeVisible()

      if (await picker.isVisible())
        await picker.locator('[data-testid^="exit-choice-"]').first().click()

      const unsaved = page.getByTestId("canvas-status").filter({ hasText: "unsaved" })

      await expect(ask.or(unsaved)).toBeVisible()

      if (await ask.isVisible()) await page.getByTestId("connect-replace").click()

      await expect(page.getByTestId("canvas-status")).toContainText("unsaved")
      const after = await save(page, graphId, before)
      const c = changes(before, after)

      expect(c.spec.length).toBeGreaterThan(0)
      expect(only(c.spec, new RegExp(`^nodes\\.${from}\\.edges(\\.|$)`))).toEqual([])
      expect(targetsOf(after.spec, from)).toContain(to)
      expect(c.scenarios).toEqual([])
      expect(c.layout).toEqual([])
      const edges = JSON.stringify(
        objectAt(objectAt(after.spec.nodes, "spec.nodes")[from], `nodes.${from}`).edges,
      )

      expect(edges).not.toMatch(/\[\{"to":"[^"]+"\},\{"to":"[^"]+"\}\]/)
    })

    test("reconnect: only the source node’s exit changes", async ({ page }) => {
      const before = await seed(graphId)
      const canvas = await open(page, graphId)
      const steps = await drawnSteps(canvas, before.spec)
      let from = ""
      let to = ""
      let handleId = ""

      for (const id of steps) {
        if (from) break

        const handles = node(canvas, id).locator(".react-flow__handle.source:not(.new-exit)")

        to = unlinkedFrom(before.spec, steps, id) ?? ""

        if (to && (await handles.count()) > 0) {
          from = id
          handleId = defined(await handles.first().getAttribute("data-handleid"), "first handle id")
        }
      }

      expect(from).not.toBe("")
      await shape(canvas, from).hover()
      const handle = node(canvas, from).locator(`.react-flow__handle[data-handleid="${handleId}"]`)

      await drag(page, await centreOf(handle), await centreOf(shape(canvas, to)))
      await expect(page.getByTestId("canvas-status")).toContainText("unsaved")
      const after = await save(page, graphId, before)
      const c = changes(before, after)

      expect(c.spec.length).toBeGreaterThan(0)
      expect(only(c.spec, new RegExp(`^nodes\\.${from}\\.edges(\\.|$)`))).toEqual([])
      expect(targetsOf(after.spec, from)).toContain(to)
      expect(c.scenarios).toEqual([])
      expect(c.layout).toEqual([])
    })

    test("delete: only the node, the nodes that led to it and (if it was) the start", async ({
      page,
    }) => {
      const before = await seed(graphId)
      const canvas = await open(page, graphId)
      const steps = await drawnSteps(canvas, before.spec)
      const victim = defined(
        // A finish's outcome is also in what a reusable part declares, so another step goes.
        steps.findLast((id) => id !== before.spec.entry && !isFinish(before.spec, id)),
        "last step other than the entry and the finishes",
      )
      const sources = Object.keys(objectAt(before.spec.nodes, "spec.nodes")).filter((id) =>
        targetsOf(before.spec, id).includes(victim),
      )

      await shape(canvas, victim).click()
      await page.keyboard.press("Delete")
      const dialog = page.getByTestId("delete-dialog")

      if (sources.some((s) => s !== victim)) await dialog.getByTestId("delete-unconnected").click()

      await expect(node(canvas, victim)).toHaveCount(0)
      const after = await save(page, graphId, before)
      const c = changes(before, after)

      expect(c.spec).toContain(`nodes.${victim}`)
      const allowed = [victim, ...sources].map((id) => `nodes\\.${id}(\\.|$)`).join("|")

      expect(only(c.spec, new RegExp(`^(${allowed})`))).toEqual([])
      expect(objectAt(after.spec.nodes, "spec.nodes")[victim]).toBeUndefined()
      expect(c.scenarios).toEqual([])
      expect(only(c.layout, new RegExp(`^nodes\\.${victim}$`))).toEqual([])
    })

    test("add: only the new node; the drawing pinned where it is", async ({ page }) => {
      const before = await seed(graphId)
      const canvas = await open(page, graphId)

      await canvas.getByTestId("palette-INFORM").focus()
      await page.keyboard.press("Enter")
      await expect(page.getByTestId("canvas-status")).toContainText("unsaved")
      const after = await save(page, graphId, before)
      const c = changes(before, after)
      const beforeNodes = objectAt(before.spec.nodes, "spec.nodes")
      const added = Object.keys(objectAt(after.spec.nodes, "spec.nodes")).filter(
        (id) => !(id in beforeNodes),
      )

      expect(added).toHaveLength(1)
      expect(objectAt(after.spec.nodes, "spec.nodes")[defined(added[0], "added step")]).toEqual({
        type: "INFORM",
      })
      expect(c.spec).toEqual([`nodes.${added[0]}`])
      expect(c.scenarios).toEqual([])
      expect(only(c.layout, /^nodes\.[^.]+$/)).toEqual([])
      expectAidsKept(after)
    })
  })
}
