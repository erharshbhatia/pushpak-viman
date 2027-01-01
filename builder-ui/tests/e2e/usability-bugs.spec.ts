/**
 * Usability of the editor, in the browser, against the throwaway backend
 * (scripts/dev-backend.sh; E2E_ENGINE_API names it).
 *
 * 1. A new workflow starts blank from its name (no node id or type asked); palette drops
 *    start without a description, do not pile up, and the status line recounts; the first one
 *    dropped is the start; no "Templates" button.
 * 2. Deleting a node says which edges point to it, then marks the nodes that lost one.
 * 3. Settings: a number param saves a number; renaming or removing a policy output follows in
 *    the rules; a stray `then` key shows in red and can be removed; clicking an Interface
 *    heading adds nothing.
 * 4. Publish: a subgraph offers neither "Activate" nor a target environment, and says why.
 */
import { expect, test, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { objectAt, objectMapAt, objectsAt } from "../unit/support/json"
import {
  discardDraft,
  discardGenerated,
  draftIdOfUrl,
  freshDraft,
  getDraft,
  saveDraft,
} from "./support/backend"
import { focusNode } from "./support/canvasHook"
import { pickOption, selectedValue } from "./support/select"
import { openAdvanced } from "./support/settingsNav"

const NEW_ROOT = "e2e_new_root"
const SUBGRAPH = "handoff"

/** A drawn node: its id and the description its properties hold. */
interface CanvasNodeOut {
  id: string
  description: string | undefined
}

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

const canvasNodes = (page: Page): Promise<CanvasNodeOut[]> =>
  page.evaluate(() => {
    const { __builderCanvas: hook } = window

    return (hook?.nodes() ?? []).map((n) => {
      if (
        typeof n !== "object" ||
        n === null ||
        !("id" in n) ||
        typeof n.id !== "string" ||
        !("data" in n) ||
        typeof n.data !== "object" ||
        n.data === null ||
        !("properties" in n.data) ||
        typeof n.data.properties !== "object" ||
        n.data.properties === null
      )
        throw new Error("a drawn node without an id and properties")

      const { properties } = n.data
      const description = "description" in properties ? properties.description : undefined

      if (description !== undefined && description !== null && typeof description !== "string")
        throw new Error(`node ${n.id}: its description is not text`)

      return { id: n.id, description: description ?? undefined }
    })
  })

async function openPalette(page: Page): Promise<void> {
  await expect(page.getByTestId("flow-canvas").getByTestId("flow-palette")).toBeVisible()
}

/** Drop a palette item on the pane at a fraction of its size; returns the new node's id. */
async function drop(page: Page, type: string, at: { x: number; y: number }): Promise<string> {
  const before = new Set((await canvasNodes(page)).map((n) => n.id))
  const canvas = page.getByTestId("flow-canvas")
  const pane = canvas.locator(".react-flow__pane")
  const box = defined(await pane.boundingBox(), "pane box")

  await canvas.getByTestId(`palette-${type}`).dragTo(pane, {
    targetPosition: { x: Math.round(box.width * at.x), y: Math.round(box.height * at.y) },
  })
  let added: string | undefined

  await expect
    .poll(async () => {
      added = (await canvasNodes(page)).find((n) => !before.has(n.id))?.id

      return added
    })
    .toBeDefined()

  return defined(added, `step added from the ${type} palette`)
}

/** Where a step is drawn now (screen px of its shape). */
async function drawnAt(page: Page, id: string): Promise<{ x: number; y: number }> {
  const box = defined(
    await page
      .getByTestId("flow-canvas")
      .locator(`.react-flow__node[data-id="${id}"] .shape`)
      .boundingBox(),
    `shape box of ${id}`,
  )

  return { x: box.x, y: box.y }
}

test.beforeAll(async () => {
  await Promise.all([discardGenerated(NEW_ROOT), discardDraft(SUBGRAPH)])
})
test.afterAll(async () => {
  await Promise.all([discardDraft(NEW_ROOT), discardDraft(SUBGRAPH)])
})

/** Delete step sits under the side column's More options: open it, then delete. */
async function deleteOpenStep(page: Page): Promise<void> {
  const more = page.getByTestId("more-options")

  if (
    !(await more.evaluate((el) => {
      if (!(el instanceof HTMLDetailsElement)) throw new Error("more-options is not a details")

      return el.open
    }))
  )
    await more.locator(":scope > summary").click()

  await page.getByTestId("node-delete").click()
}

test("a new workflow from its name; palette drops start clean, apart, and are counted", async ({
  page,
}) => {
  const errors = collectErrors(page)

  await page.goto("/new")
  await page.getByTestId("new-graph-name").fill("E2E new root")
  await expect(page.getByTestId("new-graph-starter-customers")).toBeChecked()
  await page.getByTestId("new-graph-phrases").fill("something is wrong")
  await page.getByTestId("new-graph-create").click()
  await expect(page.getByTestId("draft-status")).toContainText("E2E new root")
  expect(draftIdOfUrl(page.url())).toBe(NEW_ROOT)

  // Stored: no nodes and no entry yet; the skeleton's placeholders are gone.
  const created = await getDraft(NEW_ROOT)

  expect(created.spec.entry).toBeUndefined()
  expect(created.spec.nodes).toEqual({})
  expect(created.spec).not.toHaveProperty("responses")
  expect(objectAt(created.spec.defaults, "spec.defaults").on_prompt_expired).toBeUndefined()

  await openPalette(page)
  // Nothing on the canvas wipes the graph without asking.
  await expect(page.getByRole("button", { name: "Templates" })).toHaveCount(0)
  // Palette captions are tooltips (after the friendly purpose); a SUBGRAPH is not called a sink.
  const subgraphCard = page.getByTestId("flow-canvas").getByTestId("palette-SUBGRAPH")

  await expect(subgraphCard).toHaveAttribute(
    "title",
    /^SUBGRAPH.*\nedges: one per outcome of the graph it calls$/s,
  )
  await expect(subgraphCard).not.toContainText("edges:")

  // Two drops on the same spot: neither keeps the caption, and they do not overlap.
  const first = await drop(page, "SET", { x: 0.6, y: 0.5 })

  await page.getByTestId("field-description").waitFor({ state: "attached" })
  await expect(page.getByTestId("field-description")).toHaveValue("")
  const second = await drop(page, "SET", { x: 0.6, y: 0.5 })
  const nodes = await canvasNodes(page)
  const a = defined(
    nodes.find((n) => n.id === first),
    `node ${first}`,
  )
  const b = defined(
    nodes.find((n) => n.id === second),
    `node ${second}`,
  )

  expect(a.description ?? "").toBe("")
  expect(b.description ?? "").toBe("")
  // Drawn apart (the flow canvas's steps are 64 px shapes with their names below).
  const [pa, pb] = [await drawnAt(page, first), await drawnAt(page, second)]
  const apart = Math.abs(pa.x - pb.x) >= 40 || Math.abs(pa.y - pb.y) >= 60

  expect(apart).toBe(true)
  // The status line follows the edits.
  // The first step brought the closing cards a question's expiry needs (no V017).
  await expect(page.getByTestId("canvas-status")).toContainText("4 step")
  await expect(page.getByTestId("canvas-status")).toHaveAttribute("data-edges", "1")
  await expect(page.getByTestId("canvas-status")).toContainText("unsaved changes")

  // Saved: no node carries a palette caption.
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  const saved = await getDraft(NEW_ROOT)

  // The first node dropped is the start, and no dropped node is invalid.
  const savedNodes = objectMapAt(saved.spec.nodes, "spec.nodes")

  expect(Object.keys(savedNodes)).toHaveLength(4)
  expect(objectAt(saved.spec.defaults, "spec.defaults").on_prompt_expired).toBe(
    "when_the_customer_stops_replying",
  )
  expect(saved.spec.entry).toBe(Object.keys(savedNodes)[0])

  for (const node of Object.values(savedNodes)) {
    expect(node.description ?? null).toBeNull()
  }

  expect(errors).toEqual([])
})

test("deleting a node names the edges into it, then marks the nodes that lost one", async ({
  page,
}) => {
  const errors = collectErrors(page)

  await freshDraft(SUBGRAPH)
  await page.goto(`/graphs/${SUBGRAPH}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText("6 steps")

  await focusNode(page, "done_with_engineer")
  await deleteOpenStep(page)
  // The reconnect dialog replaced the plain warning; leaving the edges unconnected is the old path.
  const confirm = page.getByTestId("delete-reconnect")

  await expect(confirm).toContainText("2 steps lead here")
  await expect(confirm).not.toContainText("tell_delay")
  // Cancel keeps everything.
  await confirm.getByRole("button", { name: "Cancel" }).click()
  await expect(confirm).toHaveCount(0)
  expect((await canvasNodes(page)).some((n) => n.id === "done_with_engineer")).toBe(true)

  await focusNode(page, "done_with_engineer")
  await deleteOpenStep(page)
  await page.getByTestId("delete-unconnected").click()
  await expect(page.getByTestId("canvas-status")).toContainText("5 steps")
  await expect(
    page.locator(
      '[data-testid="flow-canvas"] .react-flow__node .fnode[data-step="bring_engineer"][data-broken]',
    ),
  ).toHaveAttribute("data-broken", "release")
  await expect(
    page.locator(
      '[data-testid="flow-canvas"] .react-flow__node .fnode[data-step="tell_delay"][data-broken]',
    ),
  ).toHaveAttribute("data-broken", "next")
  await expect(
    page.locator(
      '[data-testid="flow-canvas"] .react-flow__node .fnode[data-step="tell_stay"][data-broken]',
    ),
  ).toHaveCount(0)

  // A node with no edges into it is deleted at once.
  await focusNode(page, "ask_engineer")
  await deleteOpenStep(page)
  await expect(page.getByTestId("canvas-status")).toContainText("4 steps")
  await expect(page.getByTestId("delete-reconnect")).toHaveCount(0)
  expect(errors).toEqual([])
})

test("settings: typed params, policy outputs that rules follow, no phantom interface fields", async ({
  page,
}) => {
  const errors = collectErrors(page)
  const draft = await freshDraft(SUBGRAPH)

  // A policy whose rule sets a key no output declares (as the old "Add policy" left behind).
  await saveDraft(SUBGRAPH, draft, {
    spec: {
      ...draft.spec,
      policies: {
        stray: {
          output: { route: { type: "string", required: true } },
          rules: [{ id: "R1", when: "true", then: { route: "'a'", result: true } }],
          on_unknown: null,
        },
      },
    },
  })
  await page.goto(`/graphs/${SUBGRAPH}/draft/settings`)
  await expect(page.getByTestId("settings-status")).toHaveAttribute("data-revision", "2")

  // Params: choosing "number" before typing keeps the param a number.
  await openAdvanced(page, "Params")
  await page.getByRole("button", { name: "Add param" }).click()
  await pickOption(page.getByLabel("param kind"), "number")
  await expect(selectedValue(page.getByLabel("param kind"))).toHaveValue("number")
  // A number input now (a spinbutton), not text.
  await page.getByRole("spinbutton", { name: "param value" }).fill("3")
  await expect(selectedValue(page.getByLabel("param kind"))).toHaveValue("number")

  // Policies: the stray key shows in red with "remove".
  await openAdvanced(page, "Policies")
  await expect(page.getByTestId("undeclared-result")).toContainText("not an output field")
  await page.getByRole("button", { name: "remove result from every rule" }).click()
  await expect(page.getByTestId("undeclared-result")).toHaveCount(0)

  // A new policy: rename its output, then the rules follow.
  await page.getByRole("button", { name: "Add policy" }).click()
  const card = page.getByTestId("policy-policy")
  const name = card.getByLabel("field name")

  await name.fill("locked")
  await name.press("Enter")
  await expect(
    card.getByTestId("policy-table-policy").getByRole("columnheader", { name: "then locked" }),
  ).toBeVisible()
  await expect(card.getByTestId("undeclared-result")).toHaveCount(0)
  await expect(card.getByLabel("rule R1 locked", { exact: true })).toBeChecked()

  // Interface: clicking the "Outputs" heading text adds no field.
  await openAdvanced(page, "Interface")
  const outputs = page
    .locator(".settings-field")
    .filter({ has: page.locator(".settings-label", { hasText: /^Outputs/ }) })
  const rows = await outputs.locator("tbody tr").count()

  await outputs.locator(".settings-label").click({ position: { x: 4, y: 6 } })
  await expect(outputs.locator("tbody tr")).toHaveCount(rows)
  // It is a group named by its heading, not a <label> around the table's buttons.
  await expect(page.getByRole("group", { name: "Outputs" })).toBeVisible()

  await page.getByTestId("settings-save").click()
  await expect(page.getByTestId("settings-status")).toHaveAttribute("data-revision", "3")
  const saved = await getDraft(SUBGRAPH)

  expect(objectAt(saved.spec.params, "spec.params").param).toBe(3)
  const policies = objectMapAt(saved.spec.policies, "spec.policies")

  expect(
    defined(
      objectsAt(defined(policies.stray, "stray policy").rules, "stray.rules")[0],
      "first rule of the stray policy",
    ).then,
  ).toEqual({ route: "'a'" })
  expect(
    Object.keys(objectAt(defined(policies.policy, "policy named policy").output, "policy.output")),
  ).toEqual(["locked"])
  expect(
    defined(
      objectsAt(defined(policies.policy, "policy named policy").rules, "policy.rules")[0],
      "first rule of the policy",
    ).then,
  ).toEqual({ locked: true })
  expect(errors).toEqual([])
})

test("publishing a subgraph offers no activation or target, and says why", async ({ page }) => {
  const errors = collectErrors(page)

  await freshDraft(SUBGRAPH)
  await page.goto(`/graphs/${SUBGRAPH}/draft/publish`)
  await expect(page.getByTestId("publish-gate")).toBeVisible()
  await expect(page.getByTestId("publish-subgraph-note")).toContainText(
    "A subgraph is never live by itself",
  )
  await expect(page.getByRole("checkbox")).toHaveCount(0)
  await expect(page.getByLabel("target environment")).toHaveCount(0)
  await expect(
    page.getByRole("heading", { name: /Make available to other workflows/ }),
  ).toBeVisible()
  await expect(page.getByTestId("go-live")).toHaveText("Make available…")
  await expect(page.getByTestId("save-ready")).toHaveCount(0)
  expect(errors).toEqual([])
})
