/**
 * Draft lifecycle, node editors and edge conditions, against the throwaway backend
 * (scripts/dev-backend.sh; E2E_ENGINE_API names it):
 *
 * 1. Start a draft of restart_instance from v1; edit nodes of several kinds through their editors
 *    (ACT idempotency key with live expression checks, CHOOSE, WAIT_TIMER, HANDOFF, INFORM
 *    guard + skip); add a guarded branch; validate; save; reload and see the edits; a stale
 *    If-Match is a conflict (reload theirs, or overwrite with mine); discard.
 * 2. A new subgraph, and an imported document checked with POST /validate before its draft.
 * 3. A canvas edit survives a save from the Settings tab (one save path).
 *
 * On the flow canvas (the default). Exits are counted through the test hook (the old
 * status line's `data-edges`), lines by the exits they draw (`data-edges`), and a guarded list's
 * ways out in the step's read-out (the old compact card's ports).
 */
import { expect, test, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"
import { type JsonObject, type JsonValue } from "@/shared/lib/json"

import { objectAt, objectMapAt, readJsonBody } from "../unit/support/json"
import { parseDraftOut } from "./support/backend"
import { openNode } from "./support/canvasHook"
import { pickOption, selectedValue } from "./support/select"

const API = `${process.env.E2E_ENGINE_API ?? "http://127.0.0.1:18110"}/v1/builder`
const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }
const GRAPH = "restart_instance"
const NEW_GRAPH = "e2e_new_subgraph"
const NEW_NAME = "E2E new subgraph"
const IMPORTED = "e2e_imported"

type Json = JsonObject
interface StoredDraft {
  revision: number
  spec: { nodes: Record<string, Json>; graph: Json } & Json
  layout: Json | null
  scenarios: Json[]
}

/** A draft as the builder API returns it, its nodes and graph header read as objects. */
function parseStoredDraft(value: JsonValue): StoredDraft {
  const draft = parseDraftOut(value)

  return {
    ...draft,
    spec: {
      ...draft.spec,
      nodes: objectMapAt(draft.spec.nodes, "spec.nodes"),
      graph: objectAt(draft.spec.graph, "spec.graph"),
    },
  }
}

async function discard(graphId: string): Promise<void> {
  const response = await fetch(`${API}/drafts/${graphId}`, { method: "DELETE", headers: WRITE })

  if (!response.ok && response.status !== 404)
    throw new Error(`DELETE draft ${graphId}: ${response.status}`)
}

async function stored(graphId: string): Promise<StoredDraft> {
  const response = await fetch(`${API}/drafts/${graphId}`)

  if (!response.ok) throw new Error(`GET draft ${graphId}: ${response.status}`)

  return parseStoredDraft(await readJsonBody(response))
}

/** Someone else saves the draft (another tab, another author): the revision moves on. */
async function saveElsewhere(graphId: string, edit: (draft: StoredDraft) => void): Promise<number> {
  const draft = await stored(graphId)

  edit(draft)
  const response = await fetch(`${API}/drafts/${graphId}`, {
    method: "PUT",
    headers: { ...WRITE, "If-Match": `"${draft.revision}"` },
    body: JSON.stringify({ spec: draft.spec, layout: draft.layout, scenarios: draft.scenarios }),
  })

  if (!response.ok) throw new Error(`PUT draft: ${response.status} ${await response.text()}`)

  return parseDraftOut(await readJsonBody(response)).revision
}

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

async function startDraft(page: Page): Promise<void> {
  await page.goto(`/graphs/${GRAPH}/draft`)
  await expect(page.getByTestId("no-draft")).toBeVisible()
  await pickOption(page.getByTestId("from-version"), "1")
  await page.getByRole("button", { name: "Start a draft from v1" }).click()
  await expect(page.getByTestId("draft-status")).toHaveAttribute("data-revision", "1")
  await expect(page.getByTestId("canvas-status")).toContainText("61 step")
  await expect.poll(() => edgeCount(page)).toBe(102)
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
}

/** The exits of the working document, as the canvas reads them (the test hook). */
const edgeCount = (page: Page) =>
  page.evaluate(() => {
    const { __builderCanvas: hook } = window

    return (hook?.edges() ?? []).length
  })

test.beforeAll(async () => {
  await Promise.all([discard(GRAPH), discard(NEW_GRAPH), discard(IMPORTED)])
})
test.afterAll(async () => {
  await Promise.all([discard(GRAPH), discard(NEW_GRAPH), discard(IMPORTED)])
})

test("draft lifecycle: edit nodes and edges, validate, save, reload, conflicts, discard", async ({
  page,
}) => {
  const errors = collectErrors(page)

  await startDraft(page)

  // Every line is drawn on the first paint,
  // without clicking a node first.
  expect(
    await page.locator('[data-testid="flow-canvas"] .react-flow__edge path.line').count(),
  ).toBeGreaterThan(50)

  // ACT: the idempotency key, checked live against the working document.
  await openNode(page, "send_restart")
  await expect(page.getByTestId("editor-ACT")).toBeVisible()
  // The action shows by its title; the stored tool rides on the picker.
  await expect(page.getByTestId("field-tool")).toHaveValue("Restart an instance")
  await expect(page.getByTestId("field-tool")).toHaveAttribute("data-value", "instances.restart")
  // The rule is folded behind "Show formula" (ops never see a formula by default).
  const key = page.getByTestId("field-idempotency_key")

  await expect(key).toHaveCount(0)
  await page.getByTestId("field-idempotency_key-show-formula").click()
  await key.fill("ctx.nope +")
  await expect(page.getByTestId("check-field-idempotency_key")).toHaveAttribute(
    "data-check",
    "invalid",
  )
  await key.fill("ctx.account.account_id + ':' + traversal.id")
  await expect(page.getByTestId("check-field-idempotency_key")).toHaveAttribute("data-check", "ok")
  await expect(page.getByTestId("dirty-state")).toHaveText("● Unsaved changes")

  // CHOOSE: a note for the team (under More options) and its per-item label response is template-checked.
  await openNode(page, "choose_instance")
  await page.getByTestId("more-options").evaluate((d) => {
    if (!(d instanceof HTMLDetailsElement)) throw new Error("more options is not a details")

    d.open = true
  })
  await page.getByTestId("field-description").fill("Pick the instance to restart")
  await expect(page.getByTestId("check-field-option_label")).toHaveAttribute("data-check", "ok")

  // WAIT_TIMER: a fixed time (number + unit) instead of the parameter.
  await openNode(page, "wait_to_poll")
  await pickOption(page.getByTestId("field-duration-mode"), "amount")
  await page.getByTestId("field-duration").fill("3")
  await expect(page.getByTestId("field-duration-echo")).toHaveText("waits 3 minutes")

  // HANDOFF: the SLA.
  await openNode(page, "handoff_unavailable")
  await page.getByTestId("field-sla").fill("20")

  // INFORM: a node guard ("Only run this step if… otherwise go to", under More options) needs a skip edge.
  await openNode(page, "tell_started")
  await page.getByTestId("more-options").evaluate((d) => {
    if (!(d instanceof HTMLDetailsElement)) throw new Error("more options is not a details")

    d.open = true
  })
  await page.getByTestId("field-guard-add-first").click()
  await pickOption(page.getByTestId("field-guard-rule-0-field"), "ctx.operation")
  await expect(selectedValue(page.getByTestId("field-guard-rule-0-op"))).toHaveValue("exists")
  await expect(page.getByTestId("field-guard-preview")).toHaveText("runs only if Operation exists")
  await expect(page.getByTestId("check-field-guard")).toHaveAttribute("data-check", "ok")
  const skip = page.getByTestId("skip-missing")

  await expect(skip).toBeVisible()
  await pickOption(page.getByTestId("skip-target-select"), "tell_not_sent")
  await expect(page.getByTestId("skip-target")).toBeVisible()
  // The step grew a skip exit: its line is drawn at once, not only on reload.
  await expect(
    page.locator('[data-testid="flow-canvas"] path.line[data-edges~="tell_started--skip--0"]'),
  ).toHaveCount(1)

  // SET: a guarded branch on a plain edge; the old target becomes the else branch.
  await openNode(page, "use_only_one")
  await page.getByTestId("exit-row-next").getByRole("button", { name: "+ condition" }).click()
  // CEL through "Edit as expression" (the condition builder would write size(), not count()).
  await page.getByTestId("edge-next-when-0-edit-expression").click()
  await page.getByTestId("edge-next-when-0").fill("count(ctx.instances) > 1")
  await pickOption(page.getByTestId("edge-next-target-0"), "done_not_restarted")
  await expect(page.getByTestId("check-edge-next-when-0")).toHaveAttribute("data-check", "ok")
  await expect(page.getByTestId("edge-next-branch-1")).toContainText("else")
  // The condition reads in words; no line on the canvas carries a CEL box.
  const labels = await page.locator('[data-testid="flow-canvas"] .edge-label').allTextContents()

  expect(labels.filter((l) => /count\(|ctx\.|==|>/.test(l))).toEqual([])
  // Each line of the guarded list is its own row in the step's one panel, in words.
  await expect(page.getByTestId("edge-next-branch-0")).toBeVisible()
  await expect(page.getByTestId("edge-next-branch-1")).toContainText("else")

  // Validate the unsaved working copy, then save.
  await page.getByRole("button", { name: "Run validation" }).click()
  await expect(page.getByTestId("validation")).toContainText("your unsaved changes")
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("draft-status")).toHaveAttribute("data-revision", "2")
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")

  const saved = await stored(GRAPH)

  expect(saved.revision).toBe(2)
  expect(defined(saved.spec.nodes.send_restart, "node send_restart").idempotency_key).toBe(
    "ctx.account.account_id + ':' + traversal.id",
  )
  expect(defined(saved.spec.nodes.choose_instance, "node choose_instance").description).toBe(
    "Pick the instance to restart",
  )
  expect(defined(saved.spec.nodes.wait_to_poll, "node wait_to_poll").duration).toBe("3m")
  expect(defined(saved.spec.nodes.handoff_unavailable, "node handoff_unavailable").sla).toBe("20m")
  expect(defined(saved.spec.nodes.tell_started, "node tell_started").guard).toBe(
    "has(ctx.operation)",
  )
  expect(defined(saved.spec.nodes.tell_started, "node tell_started").edges).toEqual({
    next: "await_restart",
    skip: "tell_not_sent",
  })
  expect(defined(saved.spec.nodes.use_only_one, "node use_only_one").edges).toEqual({
    next: [{ when: "count(ctx.instances) > 1", to: "done_not_restarted" }, { to: "read_restarts" }],
  })
  // Untouched fields keep their stored form (null stays null). The flow canvas stores only what
  // the author placed: nothing was moved, so the layout is as the draft started (none).
  expect(defined(saved.spec.nodes.send_restart, "node send_restart").timeout).toBeNull()
  expect(saved.layout).toBeNull()

  // Validate the saved draft (POST /drafts/{id}/validate).
  await page.getByRole("button", { name: "Run validation" }).click()
  await expect(page.getByTestId("validation")).toHaveAttribute("data-revision", "2")

  // Reload: the edits are there.
  await page.reload()
  await expect(page.getByTestId("canvas-status")).toContainText("61 step")
  await expect.poll(() => edgeCount(page)).toBe(104)
  await openNode(page, "send_restart")
  await expect(page.getByTestId("field-idempotency_key")).toHaveValue(
    "ctx.account.account_id + ':' + traversal.id",
  )
  await openNode(page, "use_only_one")
  // The stored condition opens in the condition builder (it is in the builder's subset).
  await expect(page.getByTestId("edge-next-when-0-preview")).toHaveText(
    "when Instances has more than 1 item",
  )
  await page.getByTestId("edge-next-when-0-edit-expression").click()
  await expect(page.getByTestId("edge-next-when-0")).toHaveValue("count(ctx.instances) > 1")

  // Leaving with unsaved changes asks first.
  await openNode(page, "handoff_unavailable")
  await page.getByTestId("field-sla").fill("25")
  await page
    .getByRole("navigation", { name: "Breadcrumbs" })
    .getByRole("link", { name: "Workflows" })
    .click()
  await expect(page.getByTestId("leave-guard")).toBeVisible()
  await page.getByRole("button", { name: "Stay" }).click()
  await expect(page.getByTestId("dirty-state")).toHaveText("● Unsaved changes")

  // Conflict 1: someone else saved revision 3 changing another field; the save merges
  // both changes (a field-level three-way merge) instead of forcing a choice.
  await saveElsewhere(GRAPH, (d) => {
    defined(d.spec.nodes.handoff_unavailable, "node handoff_unavailable").queue = "elsewhere_queue"
  })
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("merged")).toContainText("both changes are kept")
  await expect(page.getByTestId("conflict")).toHaveCount(0)
  await expect(page.getByTestId("draft-status")).toHaveAttribute("data-revision", "4")
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  const merged = await stored(GRAPH)

  expect(defined(merged.spec.nodes.handoff_unavailable, "node handoff_unavailable").sla).toBe("25m")
  expect(defined(merged.spec.nodes.handoff_unavailable, "node handoff_unavailable").queue).toBe(
    "elsewhere_queue",
  )

  // Conflict 2: both changed the same field; only that one asks, and "keep mine" saves the merge.
  await openNode(page, "handoff_unavailable")
  await pickOption(page.getByTestId("field-queue"), "support_desk")
  await expect(selectedValue(page.getByTestId("field-queue"))).toHaveValue("support_desk")
  await saveElsewhere(GRAPH, (d) => {
    defined(d.spec.nodes.handoff_unavailable, "node handoff_unavailable").queue = "second_queue"
    defined(d.spec.nodes.handoff_unavailable, "node handoff_unavailable").sla = "40m"
  })
  await page.getByTestId("save-draft").click()
  const conflict = page.getByTestId("conflict")

  await expect(conflict).toContainText("changed the same thing")
  await expect(conflict).toContainText("Handoff unavailable")
  expect(
    defined((await stored(GRAPH)).spec.nodes.handoff_unavailable, "node handoff_unavailable").queue,
  ).toBe("second_queue")
  await conflict.getByRole("button", { name: "Keep mine for these" }).click()
  await expect(page.getByTestId("draft-status")).toHaveAttribute("data-revision", "6")
  const resolved = await stored(GRAPH)

  expect(defined(resolved.spec.nodes.handoff_unavailable, "node handoff_unavailable").queue).toBe(
    "support_desk",
  )
  expect(defined(resolved.spec.nodes.handoff_unavailable, "node handoff_unavailable").sla).toBe(
    "40m",
  )

  // Discard (DELETE with If-Match): the page offers a new draft again.
  await page.getByRole("button", { name: "Discard draft" }).click()
  await page.getByTestId("discard-confirm").getByRole("button", { name: "Discard" }).click()
  await expect(page.getByTestId("no-draft")).toBeVisible()
  expect((await fetch(`${API}/drafts/${GRAPH}`)).status).toBe(404)
  expect(errors).toEqual([])
})

test("a new subgraph, and an imported document validated before its draft", async ({ page }) => {
  const errors = collectErrors(page)

  await page.goto("/new")
  // A name only: the id is generated from it, and a blank workflow has no nodes yet.
  await page.getByTestId("new-graph-name").fill(NEW_NAME)
  await page.getByTestId("new-graph-starter-workflows").check()
  await page.getByTestId("new-graph-create").click()
  await expect(page.getByTestId("draft-status")).toContainText(NEW_NAME)
  await expect(page.getByTestId("draft-status")).toContainText(/not live yet/i)
  await expect(page).toHaveURL(new RegExp(`/graphs/${NEW_GRAPH}/draft$`))
  expect((await stored(NEW_GRAPH)).spec.graph.kind).toBe("SUBGRAPH")
  expect((await stored(NEW_GRAPH)).spec.nodes).toEqual({})

  await page.goto("/new")
  await page.getByTestId("import-section").locator("summary").click()
  const yaml = [
    "graph:",
    `  id: ${IMPORTED}`,
    "  version: 1",
    "  kind: SUBGRAPH",
    "  title: Imported",
    "interface:",
    "  inputs: {}",
    "  outputs: {}",
    "  outcomes: [DONE]",
    "entry: done",
    "nodes:",
    "  done: {type: COMPLETE, outcome: DONE}",
    "",
  ].join("\n")

  await page.getByTestId("import-text").fill(yaml)
  await page.getByRole("button", { name: "Check document" }).click()
  await expect(page.getByTestId("import-validation")).toContainText("Valid")
  await expect(page.getByTestId("import-graph-id")).toHaveValue(IMPORTED)
  // No draft exists until the author creates it.
  expect((await fetch(`${API}/drafts/${IMPORTED}`)).status).toBe(404)
  await page.getByRole("button", { name: "Create draft from document" }).click()
  await expect(page).toHaveURL(new RegExp(`/graphs/${IMPORTED}/draft$`))
  await expect(page.getByTestId("draft-status")).toContainText("Imported")
  const imported = await stored(IMPORTED)

  expect(imported.revision).toBe(2)
  expect(imported.spec.graph.title).toBe("Imported")
  expect(errors).toEqual([])
})

test("a canvas edit survives a save from the Settings tab (one save path)", async ({ page }) => {
  const errors = collectErrors(page)

  await discard(GRAPH)
  await startDraft(page)
  await openNode(page, "tell_started")
  await page.getByTestId("more-options").evaluate((d) => {
    if (!(d instanceof HTMLDetailsElement)) throw new Error("more options is not a details")

    d.open = true
  })
  await page.getByTestId("field-description").fill("Edited on the canvas")
  await expect(page.getByTestId("dirty-state")).toHaveText("● Unsaved changes")

  await page.getByRole("link", { name: "Settings", exact: true }).click()
  await expect(page.getByTestId("settings-savebar")).toBeVisible()
  await page.getByLabel("workflow name", { exact: true }).fill("Restart an instance (edited)")
  await page.getByTestId("settings-save").click()
  await expect(page.getByTestId("draft-status")).toHaveAttribute("data-revision", "2")

  const saved = await stored(GRAPH)

  expect(saved.spec.graph.title).toBe("Restart an instance (edited)")
  expect(defined(saved.spec.nodes.tell_started, "node tell_started").description).toBe(
    "Edited on the canvas",
  )
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  await page.getByRole("link", { name: "Canvas", exact: true }).click()
  await expect(page.getByTestId("canvas-status")).toContainText("61 steps")
  await openNode(page, "tell_started")
  await expect(page.getByTestId("field-description")).toHaveValue("Edited on the canvas")
  expect(errors).toEqual([])
})
