/**
 * The views bar, search, the diff overlay and Fit at the real canvas size on the flow
 * canvas, through real gestures:
 *
 * - "Show a path ▾": a test's path lights its steps and lines and dims the rest; the step strip
 *   opens a step; Esc clears; Fit keeps the flow clear of the strip; a picked route grows;
 * - the outline, grouped by the canvas's stages; a line opens its step; "Copy as text";
 * - "Open stages on the path": off, a collapsed stage's card is lit; on, the path opens it;
 * - search finds a step inside a collapsed stage, opens that stage and brings the step into view;
 * - "The last test chat": a test chat of a small draft, then its path on the canvas;
 * - the diff page: added, removed and changed marks on steps and lines, the change list opens a
 *   step, a click on a step selects its change (the draft side is served by the test, so no
 *   draft of others is written);
 * - restart instance Fits at ≥ 35% on the draft, version and diff pages at 1600×1000, and the layout
 *   follows a resize, while a drawing placed by hand is never laid out again.
 *
 * Writes only to its own throwaway graphs (`e2e_flow_views*`), which it deletes with their test chats;
 * `afterAll` checks every other draft is as it was.
 */
import { expect, test, type Locator, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { objectAt, objectsAt, readJsonBody, textAt } from "../unit/support/json"
import { API } from "./support/backend"
import { openStagesOnPath, showPath, shownPath, stagesAction } from "./support/canvasBar"
import {
  call,
  callDraft,
  parseVersion,
  sortKeys,
  type Draft,
  type Json,
  type Version,
} from "./support/throwaway"

const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }
const BIG = "e2e_flow_views"
const CHAT = "e2e_flow_views_chat"
const HAPPY_PATH = "One instance is restarted and the update arrives"
const SHOTS = "test-results/shots/flow-views"

async function discard(graphId: string): Promise<void> {
  const response = await fetch(`${API}/drafts/${graphId}`, { method: "DELETE", headers: WRITE })

  if (!response.ok && response.status !== 404)
    throw new Error(`DELETE draft: HTTP ${response.status}`)
}

async function seed(
  graphId: string,
  spec: Json,
  scenarios: Json[] = [],
  layout: Json | null = null,
): Promise<Draft> {
  await discard(graphId)
  const created = await callDraft("POST", "/drafts", {
    graph_id: graphId,
    kind: "ROOT",
    from_version: null,
  })

  return callDraft(
    "PUT",
    `/drafts/${graphId}`,
    { spec, layout, scenarios },
    { "If-Match": `"${created.revision}"` },
  )
}

let v1: Version | null = null
const restartInstance = async (): Promise<Version> =>
  (v1 ??= parseVersion(await call("GET", "/graphs/restart_instance/versions/1")))

/** A 61-step copy of restart instance v1 with its tests, under the throwaway id. */
async function seedBig(layout: Json | null = null): Promise<Draft> {
  const v = await restartInstance()
  // A title of its own: a copy still called "Restart an instance" would be a second graph of that name for
  // the journey spec to trip on whenever one is left behind.
  const graph = { ...objectAt(v.spec.graph, "spec.graph"), id: BIG, title: "Flow views big (e2e)" }

  return seed(BIG, { ...v.spec, graph }, v.scenarios, layout)
}

/** The test chat's previews of this spec's graphs (never anyone else's). */
async function endOwnPreviews(): Promise<void> {
  const listed = await fetch(`${API}/previews`)

  if (!listed.ok) return

  const items = objectsAt(objectAt(await readJsonBody(listed), "previews").items, "previews.items")
  const own = items.filter((i) =>
    textAt(objectAt(i.target, "preview.target").graph_id, "preview.target.graph_id").startsWith(
      "e2e_flow_views",
    ),
  )

  for (const item of own)
    await fetch(`${API}/previews/${textAt(item.preview_id, "preview_id")}`, {
      method: "DELETE",
      headers: WRITE,
    })
}

const canonical = (v: unknown): string => JSON.stringify(sortKeys(v))

/** Every draft that is not this spec's, as it is now (spec, layout, scenarios, revision). */
async function othersNow(): Promise<Map<string, string>> {
  const graphs = objectsAt(await call("GET", "/graphs"), "graphs")
  const out = new Map<string, string>()

  for (const g of graphs) {
    const graphId = textAt(g.graph_id, "graph_id")

    if (g.draft_revision === null || graphId.startsWith("e2e_flow_views")) continue

    const d = await callDraft("GET", `/drafts/${graphId}`)

    out.set(graphId, canonical({ r: d.revision, s: d.spec, l: d.layout, c: d.scenarios }))
  }

  return out
}

const node = (canvas: Locator, id: string) => canvas.locator(`.react-flow__node[data-id="${id}"]`)
const shape = (canvas: Locator, id: string) => node(canvas, id).locator(".shape")
const fnode = (canvas: Locator, id: string) => node(canvas, id).locator(".fnode")

async function settledZoom(canvas: Locator): Promise<number> {
  const now = () =>
    canvas
      .locator(".react-flow__viewport")
      .evaluate((el) => new DOMMatrix(getComputedStyle(el).transform).a)
  let last = await now()

  for (;;) {
    await canvas.page().waitForTimeout(150)
    const next = await now()

    if (Math.abs(next - last) < 1e-6) return next

    last = next
  }
}

async function openDraft(page: Page, graphId = BIG): Promise<Locator> {
  await page.goto(`/graphs/${graphId}/draft`)
  const canvas = page.getByTestId("flow-canvas")

  await expect(canvas).toHaveAttribute("data-editable", "true")
  await expect(canvas).toHaveAttribute("data-fit-zoom", /\d/)

  return canvas
}

test.describe.configure({ mode: "serial" })

let others = new Map<string, string>()

test.beforeAll(async () => {
  others = await othersNow()
})
test.afterAll(async () => {
  await endOwnPreviews()
  await discard(BIG)
  await discard(CHAT)
  const after = await othersNow()

  expect([...after.keys()].toSorted()).toEqual([...others.keys()].toSorted())

  for (const [id, before] of others) expect(after.get(id), `${id} draft changed`).toBe(before)
})

test.describe("the views bar on the flow canvas", () => {
  test.beforeAll(async () => {
    await seedBig()
  })

  test("a test's path lights its steps, dims the rest; the strip opens a step; Fit keeps clear of it", async ({
    page,
  }) => {
    const errors: string[] = []

    page.on("pageerror", (e) => errors.push(e.message))
    const canvas = await openDraft(page)

    // One control for a shown path: the views bar's, not a second picker on the canvas.
    await expect(canvas.getByLabel("Show a run")).toHaveCount(0)
    await showPath(page, { label: HAPPY_PATH })

    const strip = page.getByTestId("path-strip")

    await expect(strip).toBeVisible()
    await expect(strip).toContainText(HAPPY_PATH)
    // The strip is drawn over the canvas, not over the side column.
    await expect(canvas.locator('.flow-stage [data-testid="path-strip"]')).toHaveCount(1)
    const steps = strip.getByTestId("path-step")

    expect(await steps.count()).toBeGreaterThan(15)
    await expect(steps.first()).toHaveText(/^1\. /)
    await expect(strip).not.toContainText("send_restart")
    await expect(page.getByTestId("path-approximate")).toHaveCount(0)

    // On the path: lit; off it: dimmed. A line on the path is lit too.
    await expect(fnode(canvas, "send_restart")).toHaveClass(/is-run/)
    await expect(fnode(canvas, "handoff_unavailable")).toHaveClass(/is-dim/)
    await expect(canvas.locator(".react-flow__edge path.line.is-run").first()).toBeAttached()
    await expect(canvas.locator(".react-flow__edge path.line.is-dim").first()).toBeAttached()
    await page.screenshot({ path: `${SHOTS}/flow-views-path.png` })

    // Fit, with the strip shown, frames the flow clear of it.
    await canvas.getByTestId("flow-fit").click()
    await settledZoom(canvas)
    const shown = defined(await strip.boundingBox(), "strip box")
    const right = await canvas
      .locator(".react-flow__node .fnode")
      .evaluateAll((els) => Math.max(...els.map((el) => el.getBoundingClientRect().right)))

    expect(right).toBeLessThanOrEqual(shown.x + 1)

    // A listed step opens it (the side column) and brings it into view; the path stays shown.
    await strip.locator('[data-testid="path-step"][data-node="check_result"]').click()
    await expect(canvas.getByTestId("flow-side")).toHaveAttribute("data-step", "check_result")
    await expect(shape(canvas, "check_result")).toBeInViewport()
    await expect(fnode(canvas, "handoff_unavailable")).toHaveClass(/is-dim/)

    // Esc clears the path (the canvas first, so the key is not typed into the panel).
    await canvas.locator(".react-flow__pane").click({ position: { x: 8, y: 8 } })
    await page.keyboard.press("Escape")
    await expect(strip).toBeHidden()
    await expect(fnode(canvas, "handoff_unavailable")).not.toHaveClass(/is-dim/)
    await expect(shownPath(page)).toHaveAttribute("data-value", "")
    expect(errors).toEqual([])
  })

  test("a picked route grows one way out at a time", async ({ page }) => {
    const canvas = await openDraft(page)

    await showPath(page, { label: "Pick a route" })
    const strip = page.getByTestId("path-strip")

    await expect(strip.getByTestId("path-step")).toHaveCount(1)
    await strip.getByTestId("route-exit").first().click()
    await expect(strip.getByTestId("path-step")).toHaveCount(2)
    const second = defined(
      await strip.getByTestId("path-step").nth(1).getAttribute("data-node"),
      "second path step node",
    )

    await expect(fnode(canvas, second)).toHaveClass(/is-run/)
    await strip.getByRole("button", { name: "← Undo the last step" }).click()
    await expect(strip.getByTestId("path-step")).toHaveCount(1)
    await page.getByTestId("clear-path").click()
    await expect(strip).toBeHidden()
  })

  test("the outline is grouped by the stages, a line opens its step, and copies as text", async ({
    page,
    context,
  }) => {
    await context.grantPermissions(["clipboard-read", "clipboard-write"])
    const canvas = await openDraft(page)
    const stages = Number(await canvas.getAttribute("data-stages"))

    expect(stages).toBeGreaterThanOrEqual(2)
    const firstTitle = (await canvas.getByTestId("stage-title").first().inputValue()).trim()

    await page.getByTestId("view-outline").click()
    const outline = page.getByTestId("outline")

    await expect(outline).toBeVisible()
    await expect(outline.getByTestId("outline-line").first()).toHaveText(
      /^When a customer says “restart my instance”/,
    )
    const headings = outline.locator(".outline-stage")

    expect(await headings.count()).toBeGreaterThanOrEqual(stages)
    await expect(headings.first()).toHaveText(`Stage 1 · ${firstTitle}`)
    await expect(outline.getByTestId("outline-step").first()).toHaveText(/^1\. /)
    await expect(outline).toContainText("How it ends")
    await expect(outline).not.toContainText("check_result")
    await page.screenshot({ path: `${SHOTS}/flow-views-outline.png` })

    await outline.getByTestId("outline-copy").click()
    await expect(outline.getByTestId("outline-copied")).toContainText("Copied")
    const copied = await page.evaluate(() => navigator.clipboard.readText())

    expect(copied).toMatch(/\n1\. /)

    await outline.locator('[data-testid="outline-step"][data-node="check_result"]').click()
    await expect(outline).toBeHidden()
    await expect(canvas.getByTestId("flow-side")).toHaveAttribute("data-step", "check_result")
    await expect(shape(canvas, "check_result")).toBeInViewport()
  })

  test("a path lights a collapsed stage, and can open the stages it passes through", async ({
    page,
  }) => {
    const canvas = await openDraft(page)
    const stages = Number(await canvas.getAttribute("data-stages"))

    await openStagesOnPath(page, false)
    await stagesAction(page, "flow-collapse-all")
    await expect(canvas).toHaveAttribute("data-collapsed", String(stages))
    await showPath(page, { label: HAPPY_PATH })
    await expect(canvas.locator('[data-testid="stage-card"][data-path="on"]').first()).toBeVisible()
    await expect(canvas).toHaveAttribute("data-collapsed", String(stages))
    await page.keyboard.press("Escape")
    await expect(page.getByTestId("path-strip")).toBeHidden()

    // With the option on (remembered per viewer), showing the path opens the stages it passes.
    await openStagesOnPath(page, true)
    await showPath(page, { label: HAPPY_PATH })
    await expect
      .poll(async () => Number(await canvas.getAttribute("data-collapsed")))
      .toBeLessThan(stages)
    await expect(canvas.locator('[data-testid="stage-card"][data-path="on"]')).toHaveCount(0)
    await expect(fnode(canvas, "send_restart")).toHaveClass(/is-run/)
  })

  test("search finds a step inside a collapsed stage: the stage opens and the step is in view", async ({
    page,
  }) => {
    const canvas = await openDraft(page)
    const stages = Number(await canvas.getAttribute("data-stages"))

    await stagesAction(page, "flow-collapse-all")
    await expect(canvas).toHaveAttribute("data-collapsed", String(stages))
    await expect(node(canvas, "tell_started")).toHaveCount(0)
    // Ctrl/⌘ F goes to the search box.
    await canvas.locator(".react-flow__pane").click({ position: { x: 8, y: 8 } })
    await page.keyboard.press("ControlOrMeta+f")
    const search = canvas.getByTestId("flow-search")

    await expect(search).toBeFocused()
    await page.keyboard.type("has begun")
    await expect(canvas.getByTestId("flow-search-count")).toHaveText("1 found")
    await search.press("Enter")
    await expect(canvas.getByTestId("flow-search-count")).toHaveText("1 of 1")
    await expect(canvas).toHaveAttribute("data-collapsed", String(stages - 1))
    await expect(shape(canvas, "tell_started")).toBeInViewport()
    await expect(fnode(canvas, "tell_started")).toHaveClass(/is-match/)
    await expect(canvas.getByTestId("flow-side")).toHaveAttribute("data-step", "tell_started")
    await page.screenshot({ path: `${SHOTS}/flow-views-search.png` })
    // Nothing found says so; Escape clears the box.
    await search.fill("no such words anywhere")
    await expect(canvas.getByTestId("flow-search-count")).toHaveText("none")
    await search.press("Escape")
    await expect(search).toHaveValue("")
    await expect(canvas.locator(".fnode.is-match")).toHaveCount(0)
  })

  test("Escape in the search box clears the box and keeps a shown path", async ({ page }) => {
    const canvas = await openDraft(page)

    await showPath(page, { label: HAPPY_PATH })
    const strip = page.getByTestId("path-strip")

    await expect(strip).toBeVisible()
    const search = canvas.getByTestId("flow-search")

    await search.click()
    await page.keyboard.type("has begun")
    await expect(canvas.getByTestId("flow-search-count")).toHaveText("1 found")
    await search.press("Escape")
    await expect(search).toHaveValue("")
    await expect(strip).toBeVisible()
    await expect(fnode(canvas, "handoff_unavailable")).toHaveClass(/is-dim/)
    await expect(shownPath(page)).not.toHaveAttribute("data-value", "")
    // Escape on the canvas still clears the path.
    await canvas.locator(".react-flow__pane").click({ position: { x: 8, y: 8 } })
    await page.keyboard.press("Escape")
    await expect(strip).toBeHidden()
  })

  test("the version viewer offers both views, read-only", async ({ page }) => {
    const calls: string[] = []

    page.on("request", (r) => {
      if (new URL(r.url()).pathname.startsWith("/v1/") && r.method() !== "GET")
        calls.push(r.method())
    })
    await page.goto("/graphs/restart_instance/v/1")
    const canvas = page.getByTestId("flow-canvas")

    await expect(canvas).toHaveAttribute("data-fit-zoom", /\d/)
    await expect(page.getByTestId("view-status")).toContainText("read-only")
    await page.getByTestId("view-outline").click()
    await expect(page.getByTestId("outline")).toContainText("How it ends")
    await page.getByTestId("view-canvas").click()
    await expect(page.getByTestId("outline")).toBeHidden()
    await showPath(page, { label: HAPPY_PATH })
    await expect(fnode(canvas, "send_restart")).toHaveClass(/is-run/)
    await expect(fnode(canvas, "handoff_unavailable")).toHaveClass(/is-dim/)
    await page.keyboard.press("Escape")
    await expect(page.getByTestId("path-strip")).toBeHidden()
    await expect(fnode(canvas, "handoff_unavailable")).not.toHaveClass(/is-dim/)
    expect(calls).toEqual([])
  })
})

const T = (text: string) => ({ mode: "TEMPLATE", text: { en: { default: text } } })

test("the last test chat is a path on the canvas", async ({ page }) => {
  test.setTimeout(150_000)

  await endOwnPreviews()
  await seed(CHAT, {
    graph: {
      id: CHAT,
      version: 1,
      kind: "ROOT",
      title: "Flow views chat (e2e)",
      description: "throwaway",
    },
    entry: "greet",
    intents: [
      {
        id: "FLOW_VIEWS_CHAT",
        description: "Customer asks for the flow views check of the e2e tests",
        examples: {
          en: ["flow views check please", "run the flow views check", "flow views check"],
        },
        // In the menu, so the test chat starts it with a tap: no AI has to read the phrase.
        buttons: ["menu.flow_views_check"],
        menu_label: { en: "Flow views check" },
      },
    ],
    defaults: { prompt_ttl: "24h", on_prompt_expired: "done" },
    nodes: {
      greet: { type: "INFORM", title: "Greet", message: "m_hi", edges: { next: "ask_ok" } },
      ask_ok: {
        type: "CONFIRM",
        title: "Ask all good",
        prompt: "q_ok",
        edges: { yes: "tell_good", no: "done" },
      },
      tell_good: {
        type: "RESPOND",
        title: "Tell good",
        message: "m_good",
        edges: { next: "done" },
      },
      done: { type: "COMPLETE", title: "Done", outcome: "DONE" },
    },
    responses: { m_hi: T("Hello."), q_ok: T("All good?"), m_good: T("Great.") },
  })
  const canvas = await openDraft(page, CHAT)

  await page.getByTestId("show-path").click()
  await expect(
    page.getByRole("menuitem", { name: "The last test chat (none yet)" }),
  ).toHaveAttribute("aria-disabled", "true")
  await page.keyboard.press("Escape")

  // A test chat of the draft, in the same page (the last run is kept for the page's life).
  await page.getByTestId("draft-chat").click()
  await expect(page).toHaveURL(/\/chat\?/)
  // "Test chat" starts it at once, opening with one of the workflow's phrases.
  await expect(page.getByTestId("chat-messages")).toContainText("All good?", { timeout: 90_000 })
  await page
    .getByTestId("chat-messages")
    .getByRole("button", { name: "Yes", exact: true })
    .last()
    .click()
  await expect(page.getByTestId("chat-messages")).toContainText("Great.", { timeout: 60_000 })
  await expect(page.getByTestId("chat-end")).toContainText("Finished", { timeout: 60_000 })

  await page.goBack()
  await expect(canvas).toHaveAttribute("data-fit-zoom", /\d/)
  await showPath(page, { label: "The last test chat" })
  const strip = page.getByTestId("path-strip")

  await expect(strip).toContainText("The last test chat")
  await expect(strip.getByTestId("path-step")).toHaveText([
    /^1\. .*Greet/,
    /^2\. .*Ask all good/,
    /^3\. .*Tell good/,
    /^4\. /,
  ])
  await expect(fnode(canvas, "ask_ok")).toHaveClass(/is-run/)
})

/** v1 with a step removed, one added, a note changed and a line moved: the draft side of the diff. */
async function changedDraft(): Promise<{
  draft: Json
  removed: string
  sourcesOfRemoved: string[]
}> {
  const v = await restartInstance()
  const spec = structuredClone(v.spec)
  const nodes = objectAt(spec.nodes, "spec.nodes")
  const removed = "show_health"
  const after = textAt(
    objectAt(objectAt(nodes[removed], `nodes.${removed}`).edges, `${removed}.edges`).next,
    `${removed}.edges.next`,
  )
  const sourcesOfRemoved: string[] = []

  for (const [id, raw] of Object.entries(nodes)) {
    const edges = objectAt(objectAt(raw, `nodes.${id}`).edges ?? {}, `${id}.edges`)

    for (const [label, to] of Object.entries(edges))
      if (to === removed) {
        edges[label] = after
        sourcesOfRemoved.push(id)
      }
  }

  delete nodes[removed]
  nodes.say_thanks = {
    type: "RESPOND",
    title: "Say thanks",
    message: "restart_started",
    edges: { next: "await_restart" },
  }
  objectAt(objectAt(nodes.tell_started, "nodes.tell_started").edges, "tell_started.edges").next =
    "say_thanks"
  nodes.send_restart = {
    ...objectAt(nodes.send_restart, "nodes.send_restart"),
    description: "Sends the restart (changed for the diff test)",
  }
  const draft = {
    graph_id: "restart_instance",
    kind: "ROOT",
    revision: 2,
    base_version: 1,
    spec,
    layout: null,
    scenarios: v.scenarios,
    created_at: "2026-10-19T00:00:00Z",
    created_by: "e2e",
    updated_at: "2026-10-19T00:00:00Z",
    updated_by: "e2e",
  }

  return { draft, removed, sourcesOfRemoved }
}

test.describe("the diff page on the flow canvas", () => {
  test("marks on steps and lines, the change list opens a step, a click selects its change", async ({
    page,
  }) => {
    const errors: string[] = []

    page.on("pageerror", (e) => errors.push(e.message))
    const writes: string[] = []

    page.on("request", (r) => {
      if (r.method() !== "GET" && r.url().includes("/v1/builder"))
        writes.push(`${r.method()} ${r.url()}`)
    })
    const { draft, removed, sourcesOfRemoved } = await changedDraft()

    // The draft side is served here: a restart_instance draft of others is never read or written.
    await page.route("**/v1/builder/drafts/restart_instance", (route) =>
      route.request().method() === "GET"
        ? route.fulfill({ json: draft, headers: { ETag: '"2"' } })
        : route.abort(),
    )
    await page.goto("/graphs/restart_instance/diff?a=1&b=draft")
    const canvas = page.getByTestId("flow-canvas")

    await expect(canvas).toHaveAttribute("data-fit-zoom", /\d/)
    // 61 steps in v1, one removed and one added: the union has 62, the removed one still drawn.
    await expect(canvas).toHaveAttribute("data-steps", "62")
    await expect(fnode(canvas, removed)).toHaveClass(/is-removed/)
    await expect(fnode(canvas, removed)).toHaveAttribute("data-diff", "removed")
    await expect(fnode(canvas, "say_thanks")).toHaveAttribute("data-diff", "added")
    await expect(fnode(canvas, "send_restart")).toHaveAttribute("data-diff", "changed")
    await expect(fnode(canvas, "tell_started")).toHaveAttribute("data-diff", "changed")
    await expect(fnode(canvas, "check_result")).not.toHaveAttribute("data-diff", /.*/)
    await expect(fnode(canvas, "send_restart")).toHaveAttribute("title", /Changed: .*description/)
    // Lines: the new one added, the moved one changed, the old one removed (dashed).
    await expect(canvas.locator('path.line[data-edges~="say_thanks--next--0"]')).toHaveAttribute(
      "data-diff",
      "added",
    )
    await expect(canvas.locator('path.line[data-edges~="tell_started--next--0"]')).toHaveAttribute(
      "data-diff",
      "changed",
    )
    const intoRemoved = canvas.locator(`path.line[data-edges~="${sourcesOfRemoved[0]}--next--0"]`)

    await expect(intoRemoved.first()).toBeAttached()
    expect(await canvas.locator("path.line.is-removed").count()).toBeGreaterThan(0)
    await page.screenshot({ path: `${SHOTS}/flow-views-diff.png` })

    // The change list opens a step on the canvas (in view, its details shown).
    const panel = page.getByTestId("change-list")

    await panel
      .getByTestId("plain-change")
      .filter({ hasText: "Added ‘Say thanks’" })
      .getByRole("button")
      .click()
    await expect(shape(canvas, "say_thanks")).toBeInViewport()
    await expect(
      page.getByRole("complementary", { name: "Step details" }).locator("h2"),
    ).toContainText("Say thanks")
    // A click on a step selects its change in the list.
    await canvas.locator(".react-flow__pane").click({ position: { x: 8, y: 8 } })
    await canvas.getByTestId("flow-fit").click()
    await settledZoom(canvas)
    await shape(canvas, "send_restart").click()
    await panel.getByTestId("diff-details").locator("summary").click()
    await expect(page.getByTestId("selected-change")).toContainText(
      "Sends the restart (changed for the diff test)",
    )
    expect(writes).toEqual([])
    expect(errors).toEqual([])
  })

  test("v1 against v1: no marks", async ({ page }) => {
    await page.goto("/graphs/restart_instance/diff?a=1&b=1")
    const canvas = page.getByTestId("flow-canvas")

    await expect(canvas).toHaveAttribute("data-steps", "61")
    await expect(page.getByTestId("no-changes")).toBeVisible()
    await expect(canvas.locator(".fnode[data-diff]")).toHaveCount(0)
    await expect(canvas.locator("path.line[data-diff]")).toHaveCount(0)
  })
})

test.describe("Fit on the real canvas size", () => {
  test.beforeAll(async () => {
    await seedBig()
  })

  for (const [where, url] of [
    ["draft", `/graphs/${BIG}/draft`],
    ["version", "/graphs/restart_instance/v/1"],
    ["diff", "/graphs/restart_instance/diff?a=1&b=1"],
  ] as const) {
    test(`restart instance Fits at ≥ 35% on the ${where} page at 1600×1000, laid out for the canvas measured`, async ({
      page,
    }) => {
      await page.goto(url)
      const canvas = page.getByTestId("flow-canvas")

      await expect(canvas).toHaveAttribute("data-steps", "61")
      await expect(canvas).toHaveAttribute("data-fit-zoom", /\d/)
      const zoom = await settledZoom(canvas)

      expect(zoom).toBeGreaterThanOrEqual(0.35)
      expect(Number(await canvas.getAttribute("data-fit-zoom"))).toBeCloseTo(zoom, 3)
      // Laid out for the canvas as it is on this page (the side panel and palette left out).
      const stage = defined(await canvas.locator(".flow-stage").boundingBox(), "flow-stage box")
      const room = defined(await canvas.getAttribute("data-room"), "canvas room size")
      const [width] = room.split("x").map(Number)

      expect(Math.abs(defined(width, "room width") - stage.width)).toBeLessThanOrEqual(20)
      // Every step is inside the canvas at Fit.
      const outside = await canvas
        .locator(".react-flow__node .fnode")
        .evaluateAll(
          (els, box) =>
            els
              .map((el) => el.getBoundingClientRect())
              .filter(
                (r) =>
                  r.left < box.x - 1 ||
                  r.right > box.x + box.width + 1 ||
                  r.bottom > box.y + box.height + 1,
              ).length,
          stage,
        )

      expect(outside).toBe(0)
    })
  }

  test("a resize lays the automatic layout out again for the new size; a hand-placed one stays", async ({
    page,
  }) => {
    await page.goto("/graphs/restart_instance/v/1")
    const canvas = page.getByTestId("flow-canvas")

    await expect(canvas).toHaveAttribute("data-fit-zoom", /\d/)
    const before = await canvas.getAttribute("data-room")

    await page.setViewportSize({ width: 1200, height: 900 })
    await expect.poll(() => canvas.getAttribute("data-room")).not.toBe(before)
    await expect(canvas).toHaveAttribute("data-fit-zoom", /\d/)
    const zoom = await settledZoom(canvas)

    expect(Number(await canvas.getAttribute("data-fit-zoom"))).toBeCloseTo(zoom, 3)
    const stage = defined(await canvas.locator(".flow-stage").boundingBox(), "flow-stage box")
    const [width] = defined(await canvas.getAttribute("data-room"), "canvas room size")
      .split("x")
      .map(Number)

    expect(Math.abs(defined(width, "room width") - stage.width)).toBeLessThanOrEqual(20)

    // Placed by hand: a resize keeps every step where it was put.
    await page.setViewportSize({ width: 1600, height: 1000 })
    const v = await restartInstance()
    const flow: Json = {}

    Object.keys(objectAt(v.spec.nodes, "spec.nodes")).forEach(
      (id, i) => (flow[id] = { flow: { x: (i % 10) * 200, y: Math.floor(i / 10) * 160 } }),
    )
    await seedBig({ format: "workflowbuilder-sdk/1", direction: "DOWN", nodes: flow })
    const placed = await openDraft(page)

    await expect(placed).toHaveAttribute("data-room", "placed")
    const at = () =>
      shape(placed, "send_restart").evaluate((el) => {
        const drawn = el.closest(".react-flow__node")

        if (!(drawn instanceof HTMLElement)) throw new Error("send_restart is not in a node")

        return drawn.style.transform
      })
    const where = await at()

    await page.setViewportSize({ width: 1200, height: 900 })
    await page.waitForTimeout(600)
    expect(await at()).toBe(where)
    await expect(placed).toHaveAttribute("data-room", "placed")
  })
})
