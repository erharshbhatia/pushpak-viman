/**
 * Editing on the flow canvas, through real gestures, on a throwaway graph
 * this spec makes and deletes (never another graph or draft): palette drop, move, connect from a
 * step's "+", reconnect a line, delete a line and a step (with the reconnect question), undo and
 * redo (moves and tidy up included), copy / paste / duplicate, "What happens next?", make this
 * the start, the name, a folded failure exit changed in the drawer, the keys. Each test saves
 * through the UI and reads the draft back from the API: only the intended change is there, and
 * a move never changes the spec (so never the checksum).
 */
import { expect, test, type Locator, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { numberAt, objectAt, readJsonBody, textAt } from "../unit/support/json"
import { API } from "./support/backend"
import { pickOption } from "./support/select"
import {
  callDraft,
  parseDraft,
  sortKeys,
  version,
  type Draft,
  type Json,
} from "./support/throwaway"

const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }
const GRAPH = "e2e_flow_edit"

const T = (text: string) => ({ mode: "TEMPLATE", text: { en: { default: text } } })

/** A small main workflow: ask, two replies, a finish; one folded failure exit. */
function seedSpec(): Json {
  return {
    graph: {
      id: GRAPH,
      version: 1,
      kind: "ROOT",
      title: "Flow edit (e2e)",
      description: "throwaway",
    },
    entry: "ask",
    defaults: { prompt_ttl: "24h", on_prompt_expired: "done" },
    nodes: {
      ask: {
        type: "CONFIRM",
        title: "Ask to go on",
        prompt: "q_go",
        edges: { yes: "tell", no: "bye", exhausted: "done" },
      },
      tell: { type: "RESPOND", title: "Tell the plan", message: "m_plan", edges: { next: "more" } },
      more: { type: "RESPOND", title: "Tell more", message: "m_more", edges: { next: "done" } },
      bye: { type: "RESPOND", title: "Say goodbye", message: "m_bye", edges: { next: "done" } },
      done: { type: "COMPLETE", title: "Done", outcome: "DONE" },
    },
    responses: {
      q_go: T("Shall we go on?"),
      m_plan: T("Here is the plan."),
      m_more: T("More."),
      m_bye: T("Bye."),
    },
  }
}

async function discard(): Promise<void> {
  const response = await fetch(`${API}/drafts/${GRAPH}`, { method: "DELETE", headers: WRITE })

  if (!response.ok && response.status !== 404)
    throw new Error(`DELETE draft: HTTP ${response.status}`)
}

/** A fresh throwaway draft with the seed spec and no layout. */
async function seed(spec: Json = seedSpec()): Promise<Draft> {
  await discard()
  const created = await callDraft("POST", "/drafts", {
    graph_id: GRAPH,
    kind: "ROOT",
    from_version: null,
  })

  return callDraft(
    "PUT",
    `/drafts/${GRAPH}`,
    { spec, layout: null, scenarios: [] },
    { "If-Match": `"${created.revision}"` },
  )
}

const draft = () => callDraft("GET", `/drafts/${GRAPH}`)
const canonical = (v: unknown): string => JSON.stringify(sortKeys(v))

const nodesOf = (d: Draft) => objectAt(d.spec.nodes, "spec.nodes")
const nodeOf = (d: Draft, id: string) => objectAt(nodesOf(d)[id], `spec.nodes.${id}`)

async function open(page: Page): Promise<Locator> {
  await page.goto(`/graphs/${GRAPH}/draft`)
  const canvas = page.getByTestId("flow-canvas")

  await expect(canvas).toHaveAttribute("data-editable", "true")
  await expect(canvas.locator('.react-flow__node[data-id="ask"]')).toBeVisible()

  return canvas
}

/** Save through the UI and read the draft back. */
async function save(page: Page, before: Draft): Promise<Draft> {
  await page.getByTestId("save-draft").click()
  await expect.poll(async () => (await draft()).revision).toBeGreaterThan(before.revision)

  return draft()
}

const node = (canvas: Locator, id: string) => canvas.locator(`.react-flow__node[data-id="${id}"]`)
const shape = (canvas: Locator, id: string) => node(canvas, id).locator(".shape")

async function centreOf(target: Locator): Promise<{ x: number; y: number }> {
  const box = defined(await target.boundingBox(), "target box")

  return { x: box.x + box.width / 2, y: box.y + box.height / 2 }
}

/** Press, move in steps, release: what React Flow needs to see a drag or a connection. */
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

/** The spec without the parts an edit is allowed to change, for "nothing else changed". */
function without(spec: Json, nodeIds: string[]): string {
  const nodes = { ...objectAt(spec.nodes, "spec.nodes") }

  for (const id of nodeIds) delete nodes[id]

  return canonical({ ...spec, nodes })
}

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

test.describe("flow canvas editing", () => {
  test.beforeAll(async () => {
    for (const id of WATCHED) watched.set(id, await watchedNow(id))
  })
  test.afterAll(async () => {
    await discard()

    for (const id of WATCHED)
      expect(await watchedNow(id), `${id} draft changed`).toBe(watched.get(id))
  })

  test("draws the draft editable, with the palette and the edit tools", async ({ page }) => {
    await seed()
    const canvas = await open(page)

    await expect(canvas.getByTestId("flow-palette")).toBeVisible()
    await expect(canvas.getByTestId("flow-undo")).toBeDisabled()
    await expect(canvas.getByTestId("flow-tidy")).toBeDisabled()
    // Out of tries is an ordinary way out: drawn, never folded into a badge.
    await expect(node(canvas, "ask").locator(".fail-badge")).toHaveCount(0)
  })

  test("palette drop: a new step lands where it is dropped, nothing else in the spec changes", async ({
    page,
  }) => {
    const before = await seed()
    const canvas = await open(page)
    const pane = defined(
      await canvas.locator(".react-flow__pane").boundingBox(),
      "react-flow__pane box",
    )
    const steps = canvas.locator(".react-flow__node .fnode.k-step")
    const count = await steps.count()

    await canvas.getByTestId("palette-CHOOSE").dragTo(canvas.locator(".react-flow__pane"), {
      targetPosition: { x: pane.width / 2, y: pane.height - 90 },
    })
    await expect(steps).toHaveCount(count + 1)
    await expect(node(canvas, "choose_1")).toBeVisible()
    await page.screenshot({ path: "test-results/flow-edit-drop.png" })
    // Without a mouse: Enter on a palette item adds it in the middle of the view.
    await canvas.getByTestId("palette-INFORM").focus()
    await page.keyboard.press("Enter")
    await expect(node(canvas, "inform_1")).toBeVisible()
    const after = await save(page, before)

    expect(nodesOf(after).choose_1).toEqual({ type: "CHOOSE" })
    expect(nodesOf(after).inform_1).toEqual({ type: "INFORM" })
    expect(without(after.spec, ["choose_1", "inform_1"])).toBe(without(before.spec, []))
    // The drawing is pinned as it is: every drawn step has a flow position.
    const placed = objectAt(after.layout?.nodes, "layout.nodes")

    for (const id of ["ask", "tell", "choose_1"])
      expect(objectAt(placed[id], `layout.nodes.${id}`).flow, id).toBeTruthy()
  })

  test("move: positions go to the layout only; undo and redo cover moves and tidy up", async ({
    page,
  }) => {
    const before = await seed()
    const canvas = await open(page)

    await expect(canvas).not.toHaveAttribute("data-placed", /\d/)
    const from = await centreOf(shape(canvas, "tell"))

    await drag(page, from, { x: from.x, y: from.y + 160 })
    await expect(canvas).toHaveAttribute("data-placed", /\d/)
    const moved = await centreOf(shape(canvas, "tell"))

    expect(moved.y - from.y).toBeGreaterThan(100)
    // Undo the move: the flow is laid out by itself again; redo puts the step back.
    await canvas.getByTestId("flow-undo").click()
    await expect(canvas).not.toHaveAttribute("data-placed", /\d/)
    await canvas.getByTestId("flow-redo").click()
    await expect(canvas).toHaveAttribute("data-placed", /\d/)
    // Tidy up forgets the positions; undo brings them back.
    await canvas.getByTestId("flow-tidy").click()
    await expect(canvas).not.toHaveAttribute("data-placed", /\d/)
    await page.keyboard.press("ControlOrMeta+z")
    await expect(canvas).toHaveAttribute("data-placed", /\d/)
    const after = await save(page, before)

    // A move never changes the spec, so never its checksum.
    expect(canonical(after.spec)).toBe(canonical(before.spec))
    const placed = objectAt(after.layout?.nodes, "layout.nodes")
    const flowY = (id: string) =>
      numberAt(
        objectAt(objectAt(placed[id], `layout.nodes.${id}`).flow, `${id}.flow`).y,
        `${id}.flow.y`,
      )
    const others = Object.entries(placed).filter(([id]) => id !== "tell")

    expect(others.length).toBeGreaterThan(0)
    // The moved step keeps its dragged place, below the step that leads to it (the drawn
    // "out of tries" line now shapes the rest of the layout, so no other row is assumed).
    expect(flowY("tell")).toBeGreaterThan(flowY("ask"))
  })

  test("connect from a used way out: replace or add a condition, never two plain targets", async ({
    page,
  }) => {
    const before = await seed()
    const canvas = await open(page)

    await shape(canvas, "tell").hover()
    await drag(
      page,
      await centreOf(node(canvas, "tell").locator(".new-exit")),
      await centreOf(shape(canvas, "bye")),
    )
    await expect(page.getByTestId("connect-choice")).toBeVisible()
    await page.getByTestId("connect-condition").click()
    let after = await save(page, before)

    expect(nodeOf(after, "tell").edges).toEqual({
      next: [{ to: "bye", when: "" }, { to: "more" }],
    })
    expect(without(after.spec, ["tell"])).toBe(without(before.spec, ["tell"]))

    const second = after

    await shape(canvas, "ask").hover()
    await drag(
      page,
      await centreOf(node(canvas, "ask").locator(".new-exit")),
      await centreOf(shape(canvas, "tell")),
    )
    // Every way out is offered, the folded failure ones too.
    await expect(page.getByTestId("exit-picker")).toBeVisible()
    await page.getByTestId("exit-choice-more").click()
    await page.getByTestId("exit-choice-error").click()
    after = await save(page, second)
    expect(nodeOf(after, "ask").edges).toEqual({
      yes: "tell",
      no: "bye",
      exhausted: "done",
      error: "tell",
    })
  })

  test("reconnect: a line dragged from its start goes to the step it is dropped on", async ({
    page,
  }) => {
    const before = await seed()
    const canvas = await open(page)
    const handle = node(canvas, "ask").locator('.react-flow__handle[data-handleid="ask->tell"]')

    await shape(canvas, "ask").hover()
    await drag(page, await centreOf(handle), await centreOf(shape(canvas, "more")))
    const after = await save(page, before)

    expect(nodeOf(after, "ask").edges).toEqual({
      yes: "more",
      no: "bye",
      exhausted: "done",
    })
    expect(without(after.spec, ["ask"])).toBe(without(before.spec, ["ask"]))
  })

  test("delete: a line, then a step others lead to (asked first), undo and redo with the keys", async ({
    page,
  }) => {
    const before = await seed()
    const canvas = await open(page)

    // A line: click it, Delete.
    await canvas.locator('.react-flow__edge[data-id="ask->tell"] .line-hit').click({ force: true })
    await page.keyboard.press("Delete")
    await expect(canvas.locator('.react-flow__edge[data-id="ask->tell"]')).toHaveCount(0)
    await page.keyboard.press("ControlOrMeta+z")
    await expect(canvas.locator('.react-flow__edge[data-id="ask->tell"]')).toHaveCount(1)

    // A step another leads to: the question names it; left unconnected, the source is marked.
    await shape(canvas, "tell").click()
    await page.keyboard.press("Delete")
    const dialog = page.getByTestId("delete-dialog")

    await expect(dialog).toContainText("Ask to go on")
    await dialog.getByTestId("delete-unconnected").click()
    await expect(node(canvas, "tell")).toHaveCount(0)
    await expect(node(canvas, "ask").locator(".fnode")).toHaveAttribute("data-broken", "yes")
    await page.keyboard.press("ControlOrMeta+z")
    await expect(node(canvas, "tell")).toHaveCount(1)
    await page.keyboard.press("ControlOrMeta+Shift+z")
    await expect(node(canvas, "tell")).toHaveCount(0)
    let after = await save(page, before)

    expect(nodesOf(after).tell).toBeUndefined()
    expect(nodeOf(after, "ask").edges).toEqual({ no: "bye", exhausted: "done" })
    expect(without(after.spec, ["ask", "tell"])).toBe(without(before.spec, ["ask", "tell"]))

    // With reconnect: the way into the deleted step goes to the chosen one.
    const second = await seed()

    await page.reload()
    await expect(node(canvas, "more")).toBeVisible()
    await shape(canvas, "tell").click()
    // The side column's node panel deletes: it asks the same question in place.
    await page.getByTestId("more-options").locator(":scope > summary").click()
    await page.getByTestId("node-panel").getByTestId("node-delete").click()
    await pickOption(page.getByTestId("delete-reconnect-target"), "more")
    await page.getByTestId("delete-reconnect-apply").click()
    after = await save(page, second)
    expect(nodeOf(after, "ask").edges).toEqual({
      yes: "more",
      no: "bye",
      exhausted: "done",
    })
  })

  test("copy, paste and duplicate: a named copy without exits, never on another step", async ({
    page,
  }) => {
    const before = await seed()
    const canvas = await open(page)

    await shape(canvas, "tell").click()
    await page.keyboard.press("ControlOrMeta+c")
    await page.keyboard.press("ControlOrMeta+v")
    await expect(node(canvas, "tell_the_plan_copy")).toBeVisible()
    await canvas.getByTestId("flow-duplicate-menu").click()
    await page.getByRole("menu").getByTestId("flow-duplicate").click()
    await expect(node(canvas, "tell_the_plan_copy_2")).toBeVisible()
    const boxes = await Promise.all(
      ["tell", "tell_the_plan_copy", "tell_the_plan_copy_2"].map(async (id) =>
        defined(await shape(canvas, id).boundingBox(), "shape box"),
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

        expect(apart, `${i} and ${j} overlap`).toBe(true)
      }

    const after = await save(page, before)

    expect(nodesOf(after).tell_the_plan_copy).toEqual({
      type: "RESPOND",
      title: "Tell the plan (copy)",
      message: "m_plan",
    })
    expect(nodesOf(after).tell_the_plan_copy_2).toEqual({
      type: "RESPOND",
      title: "Tell the plan (copy 2)",
      message: "m_plan",
    })
    expect(without(after.spec, ["tell_the_plan_copy", "tell_the_plan_copy_2"])).toBe(
      without(before.spec, []),
    )
  })

  test("What happens next?: a new step on a way out, or the shared ending", async ({ page }) => {
    const before = await seed()
    const canvas = await open(page)

    await shape(canvas, "more").hover()
    const pane = defined(
      await canvas.locator(".react-flow__pane").boundingBox(),
      "react-flow__pane box",
    )
    const start = await centreOf(shape(canvas, "tell"))

    await shape(canvas, "tell").hover()
    await drag(page, await centreOf(node(canvas, "tell").locator(".new-exit")), {
      x: start.x + 60,
      y: pane.y + pane.height - 120,
    })
    // `next` already goes on: the author decides before the new step is made.
    await page.getByTestId("connect-replace").click()
    await page.getByTestId("next-step-picker").getByTestId("next-step-INFORM").click()
    await expect(node(canvas, "inform_1")).toBeVisible()
    let after = await save(page, before)

    expect(nodeOf(after, "tell").edges).toEqual({ next: "inform_1" })
    expect(nodesOf(after).inform_1).toEqual({ type: "INFORM" })

    // From the panel: a free way out of the question goes to an existing step.
    const second = after

    await shape(canvas, "ask").click()
    const add = page.getByTestId("node-panel").getByTestId("exit-add")

    await pickOption(add.getByTestId("exit-add-label"), { label: "If something goes wrong" })
    await pickOption(add.getByTestId("exit-add-target"), "done")
    await add.getByTestId("exit-add-apply").click()
    after = await save(page, second)
    expect(nodeOf(after, "ask").edges).toEqual({
      yes: "tell",
      no: "bye",
      exhausted: "done",
      error: "done",
    })
  })

  test("drawer: name, make this the start, and a folded failure exit sent elsewhere", async ({
    page,
  }) => {
    const before = await seed()
    const canvas = await open(page)

    await shape(canvas, "tell").click()
    // One panel: the name, then "Make this the start" under More options.
    const panel = page.getByTestId("node-panel")

    await panel.getByTestId("node-name").fill("Explain the plan")
    const more = panel.getByTestId("more-options")

    if (
      !(await more.evaluate((el) => {
        if (!(el instanceof HTMLDetailsElement)) throw new Error("not a details")

        return el.open
      }))
    )
      await more.locator(":scope > summary").click()

    await panel.getByTestId("drawer-make-start").click()
    await expect(panel.getByTestId("drawer-is-start")).toBeVisible()
    await shape(canvas, "ask").click()
    await pickOption(panel.getByTestId("edge-exhausted-target-0"), "more")
    // Keys typed inside the panel stay with its fields; Escape closes it from the canvas.
    await panel.getByTestId("edge-exhausted-target-0").blur()
    await page.keyboard.press("Escape")
    await expect(panel).toBeHidden()
    const after = await save(page, before)

    expect(after.spec.entry).toBe("tell")
    expect(nodeOf(after, "tell").title).toBe("Explain the plan")
    expect(nodeOf(after, "ask").edges).toEqual({
      yes: "tell",
      no: "bye",
      exhausted: "more",
    })
    expect(without({ ...after.spec, entry: "ask" }, ["ask", "tell"])).toBe(
      without(before.spec, ["ask", "tell"]),
    )
  })

  test("an empty workflow: the first step dropped is the start, with the closing cards", async ({
    page,
  }) => {
    const spec = seedSpec()
    const before = await seed({
      graph: objectAt(spec.graph, "spec.graph"),
      nodes: {},
      responses: {},
    })

    await page.goto(`/graphs/${GRAPH}/draft`)
    const canvas = page.getByTestId("flow-canvas")

    await expect(canvas.getByTestId("canvas-start-here")).toBeVisible()
    await canvas.getByTestId("palette-COLLECT").dragTo(canvas.locator(".react-flow__pane"))
    await expect(node(canvas, "collect_1")).toBeVisible()
    const after = await save(page, before)

    expect(after.spec.entry).toBe("collect_1")
    expect(Object.keys(nodesOf(after)).toSorted()).toEqual(
      ["closed_no_reply", "collect_1", "when_the_customer_stops_replying"].toSorted(),
    )
    // One undo takes back the step and the closing cards.
    await page.keyboard.press("ControlOrMeta+z")
    await expect(canvas.getByTestId("canvas-start-here")).toBeVisible()
  })

  test("multi-select: Shift-click picks several steps; they move together and Delete removes them", async ({
    page,
  }) => {
    const before = await seed()
    const canvas = await open(page)

    await shape(canvas, "ask").click()
    await shape(canvas, "tell").click({ modifiers: ["Shift"] })
    await expect(canvas.locator(".react-flow__node.selected")).toHaveCount(2)
    const ask = await centreOf(shape(canvas, "ask"))
    const tell = await centreOf(shape(canvas, "tell"))

    await drag(page, tell, { x: tell.x, y: tell.y + 120 })
    const askAfter = await centreOf(shape(canvas, "ask"))

    expect(askAfter.y - ask.y).toBeGreaterThan(80)
    await expect(canvas.locator(".react-flow__node.selected")).toHaveCount(2)
    await page.keyboard.press("Delete")
    await expect(node(canvas, "ask")).toHaveCount(0)
    await expect(node(canvas, "tell")).toHaveCount(0)
    const after = await save(page, before)

    expect(Object.keys(nodesOf(after)).toSorted()).toEqual(["bye", "done", "more"])
  })

  test("Escape closes a question before anything else", async ({ page }) => {
    await seed()
    const canvas = await open(page)

    await shape(canvas, "more").hover()
    await drag(
      page,
      await centreOf(node(canvas, "ask").locator(".new-exit")),
      await centreOf(shape(canvas, "more")),
    )
    await expect(page.getByTestId("exit-picker")).toBeVisible()
    await page.keyboard.press("Escape")
    await expect(page.getByTestId("exit-picker")).toBeHidden()
  })

  test("everyday edits: untouched is clean, a free step deletes at once, copies by shown name", async ({
    page,
  }) => {
    const spec = seedSpec()

    // A step nothing leads to, with no name of its own.
    objectAt(spec.nodes, "spec.nodes").spare = {
      type: "RESPOND",
      message: "m_more",
      edges: { next: "done" },
    }
    const before = await seed(spec)
    const canvas = await open(page)

    // Opening, selecting and validating an untouched draft is not an unsaved change.
    await shape(canvas, "tell").click()
    await page.keyboard.press("Escape")
    await page.getByRole("button", { name: "Run validation" }).click()
    await expect(page.getByTestId("validation")).toBeVisible()
    await expect(page.getByTestId("canvas-status")).not.toContainText("unsaved")
    await expect(canvas.getByTestId("flow-undo")).toBeDisabled()

    // Copy and paste a step with no name: the copy is named "<the name it shows> (copy)".
    const shown = defined(
      await node(canvas, "spare").locator(".name .full").textContent(),
      "name of the spare step",
    ).trim()

    expect(shown.length).toBeGreaterThan(0)
    const drawn = await canvas.locator(".react-flow__node .fnode[data-step]").count()

    await shape(canvas, "spare").click()
    await page.keyboard.press("ControlOrMeta+c")
    await page.keyboard.press("ControlOrMeta+v")
    await expect(canvas.locator(".react-flow__node .fnode[data-step]")).toHaveCount(drawn + 1)

    // Delete on a step nothing leads to: gone at once, no question; the status recounts; undo
    // and redo with the keys and the buttons.
    await shape(canvas, "spare").click()
    await page.keyboard.press("Delete")
    await expect(page.getByTestId("delete-dialog")).toHaveCount(0)
    await expect(node(canvas, "spare")).toHaveCount(0)
    await expect(page.getByTestId("canvas-status")).toContainText("6 steps")
    await page.keyboard.press("ControlOrMeta+z")
    await expect(node(canvas, "spare")).toHaveCount(1)
    await page.keyboard.press("ControlOrMeta+Shift+z")
    await expect(node(canvas, "spare")).toHaveCount(0)
    await canvas.getByTestId("flow-undo").click()
    await expect(node(canvas, "spare")).toHaveCount(1)
    await expect(page.getByTestId("canvas-status")).toContainText("7 steps")

    const after = await save(page, before)
    const copies = Object.entries(nodesOf(after)).filter(([id]) => !(id in nodesOf(before)))

    expect(copies).toHaveLength(1)
    expect(defined(copies[0], "first copy")[1]).toEqual({
      type: "RESPOND",
      title: `${shown} (copy)`,
      message: "m_more",
    })
    expect(nodesOf(after).spare).toEqual(nodesOf(before).spare)
  })

  test("a second line from a used way out adds a condition, undone in one step; the shared ending is made once", async ({
    page,
  }) => {
    // "Tell more" goes on to "Say goodbye" (so it is a step with a "+", not a reply that only finishes).
    const spec = seedSpec()

    objectAt(objectAt(objectAt(spec.nodes, "spec.nodes").more, "more").edges, "more.edges").next =
      "bye"
    const before = await seed(spec)
    const canvas = await open(page)

    // A second line from "tell" (already → more) onto "bye": a condition, never two plain targets.
    // "Say goodbye" is a reply that only finishes: an ending, drawn beside each step that leads to it
    // (`bye~ask`, `bye~more`), never under its own id. Any of its drawings takes the line.
    await shape(canvas, "tell").hover()
    const bye = canvas.locator('.react-flow__node .fnode[data-step="bye"] .shape').first()

    await drag(page, await centreOf(node(canvas, "tell").locator(".new-exit")), await centreOf(bye))
    await page.getByTestId("connect-condition").click()
    await expect(page.getByTestId("canvas-status")).toContainText("unsaved")
    await canvas.locator(".react-flow__pane").click({ position: { x: 5, y: 5 } })
    await page.keyboard.press("Escape")
    await page.keyboard.press("ControlOrMeta+z")
    await expect(page.getByTestId("canvas-status")).not.toContainText("unsaved")

    // Two ways out to empty canvas, each to "End the conversation": one shared ending.
    const pane = defined(
      await canvas.locator(".react-flow__pane").boundingBox(),
      "react-flow__pane box",
    )

    for (const from of ["tell", "more"]) {
      await shape(canvas, from).hover()
      const start = await centreOf(shape(canvas, from))

      await drag(page, await centreOf(node(canvas, from).locator(".new-exit")), {
        x: start.x + 40,
        y: pane.y + pane.height - 60,
      })
      await page.getByTestId("connect-replace").click()
      await page.getByTestId("next-step-end").click()
      await expect(page.getByTestId("next-step-picker")).toBeHidden()
    }

    const after = await save(page, before)
    const endings = Object.entries(nodesOf(after)).filter(
      ([id, n]) => objectAt(n, `spec.nodes.${id}`).outcome === "CONVERSATION_ENDED",
    )

    expect(endings.map(([id]) => id)).toEqual(["conversation_ended"])
    expect(nodeOf(after, "tell").edges).toEqual({ next: "conversation_ended" })
    expect(nodeOf(after, "more").edges).toEqual({ next: "conversation_ended" })
    expect(without(after.spec, ["tell", "more", "conversation_ended"])).toBe(
      without(before.spec, ["tell", "more", "conversation_ended"]),
    )
  })

  test("a 61-step copy of restart_instance: a move keeps the spec, the view and the other steps", async ({
    page,
  }) => {
    // Every error the window sees while steps are dragged: Chrome's
    // "ResizeObserver loop completed with undelivered notifications" is harmless (the browser
    // delivers the notifications in the next frame; React Flow measures nodes while they move), so
    // it is the one message left out; any other error fails the test.
    await page.addInitScript(() => {
      const seen: string[] = []

      Object.assign(window, { e2eWindowErrors: seen })
      window.addEventListener("error", (e) => seen.push(e.message), true)
    })
    const v1 = await version("restart_instance")
    const spec: Json = {
      ...v1.spec,
      graph: { ...objectAt(v1.spec.graph, "spec.graph"), id: GRAPH },
    }
    const before = await seed(spec)

    await page.goto(`/graphs/${GRAPH}/draft`)
    const canvas = page.getByTestId("flow-canvas")

    await expect(canvas).toHaveAttribute("data-steps", "61")
    const entry = textAt(spec.entry, "spec.entry")

    await expect(shape(canvas, entry)).toBeVisible()
    const viewport = canvas.locator(".react-flow__viewport")
    const view = await viewport.evaluate((el) => getComputedStyle(el).transform)
    const other = defined(
      await canvas.locator(".react-flow__node .fnode.k-step").nth(10).getAttribute("data-step"),
      "eleventh step id",
    )
    const otherAt = await centreOf(shape(canvas, other))
    const from = await centreOf(shape(canvas, entry))
    const started = Date.now()

    await drag(page, from, { x: from.x + 30, y: from.y + 60 })
    await expect(canvas).toHaveAttribute("data-placed", /\d/)
    expect(Date.now() - started).toBeLessThan(5000)
    // The view stays where it was, and the other steps stay put.
    expect(await viewport.evaluate((el) => getComputedStyle(el).transform)).toBe(view)
    const otherNow = await centreOf(shape(canvas, other))

    expect(Math.abs(otherNow.x - otherAt.x) + Math.abs(otherNow.y - otherAt.y)).toBeLessThan(2)

    // More moves, then a resize: the window saw no error but the harmless ResizeObserver note.
    for (const id of [other, entry]) {
      const at = await centreOf(shape(canvas, id))

      await drag(page, at, { x: at.x + 40, y: at.y + 20 })
    }

    await page.setViewportSize({ width: 1200, height: 800 })
    await page.setViewportSize({ width: 1600, height: 1000 })
    await page.waitForTimeout(300)
    const windowErrors = await page.evaluate(() => {
      const seen = "e2eWindowErrors" in window ? window.e2eWindowErrors : undefined

      if (!Array.isArray(seen)) throw new Error("the init script did not set e2eWindowErrors")

      return seen.map((m) => {
        if (typeof m !== "string") throw new Error("a window error that is not text")

        return m
      })
    })

    expect(windowErrors.filter((m) => !m.startsWith("ResizeObserver loop"))).toEqual([])
    const after = await save(page, before)

    expect(canonical(after.spec)).toBe(canonical(before.spec))
  })
})
