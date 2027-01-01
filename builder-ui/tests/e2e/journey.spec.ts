/**
 * The author's journey end to end in one
 * flow through the UI against the throwaway backend (scripts/dev-backend.sh with the scenario
 * checker, plus a `rengine worker`):
 *
 *  1. browse the library and restart_instance's detail page;
 *  2. view a subgraph version (find_account@1, from the root version that pins it);
 *  4. create a draft from restart_instance@1;
 *  5. edit a node of each kind (one per node group: effect, ai, data, dialogue, async, sink,
 *     hierarchy); restart_instance has no ai node, so an EXTRACT comes from the palette;
 *  6. add a guarded branch (it is the new EXTRACT's way in);
 *  7. edit a response; the Settings and Scenarios edits are part of the editor's one dirty
 *     state and leave guard;
 *  8. validate; 9. save; 10. reload;
 *  3. diff v1 against the draft (after the edits, so the diff has something to show);
 * 11. check (the scenario checker in the worker; R1 needs one Gemini call, GOOGLE_API_KEY);
 * 12. publish and activate; 13. roll back, from the graph detail page.
 *
 * Re-runnable: every run drafts from v1, and the response and node texts carry a run token, so
 * a check of an earlier run's identical content can never stand in for this one.
 * The version it publishes is retired afterwards, and v1 is active again.
 */
import { expect, test, type Locator, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { objectAt, objectMapAt, textAt } from "../unit/support/json"
import { discardDraft, getDraft, graphs, retire } from "./support/backend"
import { objectIn } from "./support/builder-readers"
import { focusNode } from "./support/canvasHook"
import { pickOption } from "./support/select"
import { openAdvanced } from "./support/settingsNav"

const GRAPH = "restart_instance"
const NEW_NODE = "read_note"
const NEW_PROMPT = "read_note"
const EXPIRED = "template responses.expired.text.en.default"
const EXPIRED_ID = "template-responses.expired.text.en.default"

let published: number | null = null

test.beforeEach(() => discardDraft(GRAPH))
test.afterEach(async () => {
  await discardDraft(GRAPH)

  if (published !== null) {
    const graph = (await graphs()).find((g) => g.graph_id === GRAPH)

    if (graph?.active === published) throw new Error(`${GRAPH}@${published} is still active`)

    if (graph?.versions.find((v) => v.version === published)?.status === "PUBLISHED")
      await retire(GRAPH, published)

    published = null
  }
})

/** Select a node (as a click would), which opens its editor. */
async function openNode(page: Page, canvasId: string, shownAs = canvasId): Promise<void> {
  await focusNode(page, canvasId)
  await expect(page.getByTestId("node-panel")).toHaveAttribute("data-node-id", shownAs)
}

/** Set a range input the way a drag would (Playwright cannot `fill` a slider). */
async function setRange(slider: Locator, value: number): Promise<void> {
  await slider.evaluate((el, v) => {
    if (!(el instanceof HTMLInputElement)) throw new Error("the slider is not an input")

    const valueProperty = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")

    if (valueProperty?.set === undefined) throw new Error("Missing the input value setter")

    valueProperty.set.call(el, String(v))
    el.dispatchEvent(new Event("input", { bubbles: true }))
  }, value)
}

async function expectDirty(page: Page): Promise<void> {
  await expect(page.getByTestId("dirty-state")).toHaveText("● Unsaved changes")
}

test("the author journey: browse, view, draft, edit every kind, validate, save, diff, check, publish, roll back", async ({
  page,
}) => {
  test.setTimeout(240_000)
  const run = Date.now().toString(36)
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))
  const before = defined(
    (await graphs()).find((g) => g.graph_id === GRAPH),
    `graph ${GRAPH}`,
  )
  const active = defined(before.active, "active version before the publish")
  const next = Math.max(...before.versions.map((v) => v.version)) + 1

  // 1. Browse: the library, then the graph's detail page with versions, actions and audit trail.
  await page.goto("/")
  // Every stored graph (the fixtures, plus any later e2e runs added, e.g. loop.spec's).
  await expect(page.getByTestId("graph-row")).toHaveCount((await graphs()).length)
  await page.getByLabel("Search graphs").fill("restart")
  // Graphs are listed by title.
  await page.getByRole("link", { name: "Restart an instance", exact: true }).click()
  await expect(page).toHaveURL(new RegExp(`/graphs/${GRAPH}$`))
  await expect(page.getByTestId(`version-row-${active}`)).toContainText("Live")
  await page.getByTestId("history-section").locator(":scope > summary").click() // History opens on demand
  await expect(page.getByTestId("audit-log").getByTestId("audit-event").first()).toBeVisible()
  await expect(page.getByTestId("draft-section")).toContainText("No changes in progress")

  // 2. View a subgraph version: restart_instance@1 pins find_account@1.
  await page
    .getByTestId("version-row-1")
    .getByRole("link", { name: "Version 1", exact: true })
    .click()
  await expect(page.getByTestId("view-status")).toContainText("read-only")
  // No load toast at all.
  await expect(page.getByTestId("flow-canvas")).toBeVisible()
  await expect(page.getByText("Graph loaded")).toHaveCount(0)
  await expect(page.getByText("Saved data has been restored")).toHaveCount(0)
  await page
    .getByTestId("subgraph-uses")
    .getByRole("link", { name: "find_account@1" })
    .first()
    .click()
  await expect(page).toHaveURL(/\/graphs\/find_account\/v\/1$/)
  await expect(page.getByTestId("version-facts")).toContainText("SUBGRAPH")
  await expect(page.getByTestId("view-status")).toContainText("read-only")

  // 4. Create a draft from restart_instance@1 (the detail page's draft section).
  await page.goto(`/graphs/${GRAPH}`)
  await pickOption(page.getByTestId("work-target"), "1")
  await page.getByRole("button", { name: /^Start changing version/ }).click()
  await expect(page.getByTestId("draft-status")).toHaveAttribute("data-revision", "1")
  await expect(page.getByTestId("canvas-status")).toContainText("61 steps")
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")

  // 7. Edit a response, and add the prompt the new EXTRACT will use (Settings tab).
  await page.getByRole("link", { name: "Settings", exact: true }).click()
  await openAdvanced(page, "Responses")
  const expired = `We closed this request; nothing was restarted (${run}).`

  await page.getByTestId(`${EXPIRED_ID}-source`).click()
  await page.getByLabel(EXPIRED).fill(expired)
  await expect(
    page.getByTestId("template-responses.expired.text.en.default").getByTestId("template-check"),
  ).toContainText("valid")
  await openAdvanced(page, "Prompts")
  await page.getByRole("button", { name: "Add prompt" }).click()
  const promptName = page.getByLabel("prompt name")

  await promptName.fill(NEW_PROMPT)
  await promptName.press("Enter")
  await page
    .getByLabel(`prompt ${NEW_PROMPT}`)
    .fill(`Read the customer's note and fill the cooldown schema (${run}).`)
  // Unsaved settings are the editor's unsaved changes, and they survive a tab switch.
  await expect(page.getByTestId("settings-status")).toHaveText("Unsaved changes")
  await expectDirty(page)
  await page.getByRole("link", { name: "Canvas", exact: true }).click()
  await expectDirty(page)
  await page.getByRole("link", { name: "Settings", exact: true }).click()
  await openAdvanced(page, "Responses")
  await expect(page.getByTestId(`${EXPIRED_ID}-text`)).toHaveText(expired)
  // ...and leaving the editor asks first.
  await page
    .getByRole("navigation", { name: "Breadcrumbs" })
    .getByRole("link", { name: "Workflows" })
    .click()
  await expect(page.getByTestId("leave-guard")).toBeVisible()
  await page.getByRole("button", { name: "Stay" }).click()

  // 5. A node of each kind, through its editor.
  await page.getByRole("link", { name: "Canvas", exact: true }).click()
  await expect(page.getByTestId("canvas-status")).toContainText("61 steps")
  // effect: ACT (the idempotency key is checked live; the stored one is put back).
  await openNode(page, "send_restart")
  await expect(page.getByTestId("editor-ACT")).toBeVisible()
  const key = page.getByTestId("field-idempotency_key")

  await page.getByTestId("field-idempotency_key-show-formula").click() // folded by default
  const storedKey = await key.inputValue()

  await key.fill("ctx.nope +")
  await expect(page.getByTestId("check-field-idempotency_key")).toHaveAttribute(
    "data-check",
    "invalid",
  )
  await key.fill(storedKey)
  await expect(page.getByTestId("check-field-idempotency_key")).toHaveAttribute("data-check", "ok")
  // The note for the team is under More options; it stays open from node to node.
  await page.getByTestId("more-options").evaluate((d) => {
    if (!(d instanceof HTMLDetailsElement)) throw new Error("more options is not a details")

    d.open = true
  })
  await page.getByTestId("field-description").fill(`Send the restart (${run})`)
  // data: FETCH.
  await openNode(page, "load_instances")
  await expect(page.getByTestId("editor-FETCH")).toBeVisible()
  await page.getByTestId("field-description").fill(`The account's instances (${run})`)
  // dialogue: CHOOSE (its per-item label is a response, template-checked).
  await openNode(page, "choose_instance")
  await expect(page.getByTestId("check-field-option_label")).toHaveAttribute("data-check", "ok")
  await page.getByTestId("field-description").fill(`Pick the instance to restart (${run})`)
  // async: HANDOFF and WAIT_TIMER.
  await openNode(page, "handoff_unavailable")
  await page.getByTestId("field-sla").fill("20")
  await openNode(page, "wait_to_poll")
  await pickOption(page.getByTestId("field-duration-mode"), "amount")
  await page.getByTestId("field-duration").fill("3")
  // sink: COMPLETE.
  await openNode(page, "done_no_account")
  await expect(page.getByTestId("editor-COMPLETE")).toBeVisible()
  await page.getByTestId("field-description").fill(`No account (${run})`)
  // hierarchy: SUBGRAPH.
  await openNode(page, "ask_feedback")
  await expect(page.getByTestId("editor-SUBGRAPH")).toBeVisible()
  await page.getByTestId("field-description").fill(`Feedback after a restart (${run})`)
  await expectDirty(page)

  // ai: an EXTRACT from the palette, dropped on the canvas, named and filled in.
  const flow = page.getByTestId("flow-canvas")
  const pane = flow.locator(".react-flow__pane")
  const box = defined(await pane.boundingBox(), "pane box")

  await flow.getByTestId("palette-EXTRACT").dragTo(pane, {
    targetPosition: { x: Math.round(box.width * 0.7), y: Math.round(box.height * 0.5) },
  })
  const extractId = () =>
    page.evaluate(() => {
      const { __builderCanvas: hook } = window

      if (hook === undefined) throw new Error("Missing the builder canvas hook")

      for (const n of hook.nodes()) {
        if (typeof n !== "object" || n === null || !("id" in n) || !("data" in n)) continue

        const { id, data } = n

        if (typeof id !== "string" || typeof data !== "object" || data === null) continue

        if ("type" in data && data.type === "EXTRACT") return id
      }

      return null
    })

  await expect.poll(extractId).not.toBeNull()
  const added = defined(await extractId(), "added EXTRACT step id")

  await focusNode(page, added)
  await expect(page.getByTestId("editor-EXTRACT")).toBeVisible()
  await page.getByTestId("node-name").fill(NEW_NODE)
  await page.getByTestId("field-description").fill(`Read a note (${run})`)
  await page.getByTestId("field-from-show-formula").click() // folded by default
  await page.getByTestId("field-from").fill("'no note'")
  await expect(page.getByTestId("check-field-from")).toHaveAttribute("data-check", "ok")
  await page.getByTestId("field-prompt").fill(NEW_PROMPT)
  await page.getByTestId("field-schema").fill("local.Cooldown")
  await setRange(page.getByTestId("field-min_confidence"), 60)
  await expect(page.getByTestId("field-min_confidence-percent")).toHaveText("60%")
  // Saved automatically under the step's name; the advanced save target (More options) still works.
  await page.getByTestId("field-save_as").fill("ctx.cooldown")
  // Its ways out are fixed plain rows: the ones not connected yet say so.
  await expect(page.getByTestId("exit-row-low_confidence")).toHaveClass(/exit-row-open/)

  for (const [label, to] of [
    ["next", "done_not_restarted"],
    ["low_confidence", "handoff_unavailable"],
  ] as const) {
    await pickOption(page.getByTestId(`edge-${label}-target-0`), to)
  }

  await expect(page.getByTestId("node-exits").locator(".exit-row-open")).toHaveCount(0)

  // 6. A guarded branch into it: use_only_one (SET) goes there when there is more than one instance.
  await openNode(page, "use_only_one")
  await page.getByTestId("exit-row-next").getByRole("button", { name: "+ condition" }).click()
  // CEL through "Edit as expression" (the condition builder would write size(), not count()).
  await page.getByTestId("edge-next-when-0-edit-expression").click()
  await page.getByTestId("edge-next-when-0").fill("count(ctx.instances) > 1")
  await pickOption(page.getByTestId("edge-next-target-0"), added)
  await expect(page.getByTestId("check-edge-next-when-0")).toHaveAttribute("data-check", "ok")
  await expect(page.getByTestId("edge-next-branch-1")).toContainText("else")

  // Scenarios: keep R1 (the others are removed in the tab; part of the same working copy).
  await page.getByRole("link", { name: "Tests", exact: true }).click()
  const cards = page.getByTestId("scenario-card")
  const total = 8 // restart_instance@1's scenarios (tests.yaml of the fixture graph)

  await expect(cards).toHaveCount(total)

  // Saved tests show as one line: open the second, then remove it.
  for (let i = 1; i < total; i++) {
    await page.getByTestId("scenario-slot").nth(1).getByTestId("scenario-edit").click()
    // Delete asks first; with other edits unsaved it goes on save.
    await page.getByRole("button", { name: "Delete test 2", exact: true }).click()
    await page.getByTestId("delete-test-yes").click()
  }

  await expect(cards).toHaveCount(1)
  // The run below talks to the mock systems: give the test a customer they know.
  await page.getByTestId("scenario-slot").first().getByTestId("scenario-edit").click()
  await cards.first().getByTestId("scenario-advanced").locator(":scope > summary").click()
  await pickOption(cards.first().getByLabel("contact mobile"), "5550100001")
  await expect(page.getByTestId("scenarios-status")).toHaveText("Unsaved changes")
  // "Run tests" saves the working copy first, so it stays enabled with unsaved edits.
  await expect(page.getByTestId("run-tests")).toHaveText("Save and run tests")
  await page.getByRole("button", { name: "Check for mistakes", exact: true }).click()
  await expect(page.getByTestId("scenarios-validation")).toHaveAttribute("data-valid", "true")

  // 8. Validate the unsaved working copy (every tab's edits).
  await page.getByRole("button", { name: "Run validation" }).click()
  await expect(page.getByTestId("validation")).toContainText("✓ Ready")
  await expect(page.getByTestId("validation")).toContainText("your unsaved changes")

  // 9. Save: one save stores the canvas, settings and scenarios edits.
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("draft-status")).toHaveAttribute("data-revision", "2")
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  const saved = await getDraft(GRAPH)
  const nodes = objectMapAt(saved.spec.nodes, "spec.nodes")

  expect(saved.revision).toBe(2)
  expect(defined(nodes.send_restart, "node send_restart").description).toBe(
    `Send the restart (${run})`,
  )
  expect(defined(nodes.send_restart, "node send_restart").idempotency_key).toBe(storedKey)
  expect(defined(nodes.load_instances, "node load_instances").description).toBe(
    `The account's instances (${run})`,
  )
  expect(defined(nodes.choose_instance, "node choose_instance").description).toBe(
    `Pick the instance to restart (${run})`,
  )
  expect(defined(nodes.handoff_unavailable, "node handoff_unavailable").sla).toBe("20m")
  expect(defined(nodes.wait_to_poll, "node wait_to_poll").duration).toBe("3m")
  expect(defined(nodes.done_no_account, "node done_no_account").description).toBe(
    `No account (${run})`,
  )
  expect(defined(nodes.ask_feedback, "node ask_feedback").description).toBe(
    `Feedback after a restart (${run})`,
  )
  expect(nodes[NEW_NODE]).toMatchObject({
    type: "EXTRACT",
    from: "'no note'",
    prompt: NEW_PROMPT,
    schema: "local.Cooldown",
    min_confidence: 0.6,
    save_as: "ctx.cooldown",
    edges: { next: "done_not_restarted", low_confidence: "handoff_unavailable" },
  })
  expect(defined(nodes.use_only_one, "node use_only_one").edges).toEqual({
    next: [{ when: "count(ctx.instances) > 1", to: NEW_NODE }, { to: "read_restarts" }],
  })
  expect(objectAt(saved.spec.prompts, "spec.prompts")[NEW_PROMPT]).toContain(run)
  const expiredText = objectIn(saved.spec, "responses", "expired", "text", "en").default

  expect(textAt(expiredText, "responses.expired.text.en.default")).toBe(expired)
  expect(saved.scenarios.map((s) => s.id)).toEqual(["R1"])

  // 10. Reload: the saved draft comes back as it was saved.
  await page.reload()
  await expect(page.getByTestId("scenario-card")).toHaveCount(1)
  await page.getByRole("link", { name: "Settings", exact: true }).click()
  await openAdvanced(page, "Responses")
  await expect(page.getByTestId(`${EXPIRED_ID}-text`)).toHaveText(expired)
  await page.getByRole("link", { name: "Canvas", exact: true }).click()
  await expect(page.getByTestId("canvas-status")).toContainText("62 steps")
  await openNode(page, NEW_NODE)
  await expect(page.getByTestId("field-schema")).toHaveValue("local.Cooldown")
  await openNode(page, "use_only_one")
  await expect(page.getByTestId("edge-next-when-0-preview")).toHaveText(
    "when Instances has more than 1 item",
  )
  await page.getByTestId("edge-next-when-0-edit-expression").click()
  await expect(page.getByTestId("edge-next-when-0")).toHaveValue("count(ctx.instances) > 1")

  // 3. Diff v1 against the draft: the new node, the changed ones, and the changed sections.
  await page.goto(`/graphs/${GRAPH}`)
  await expect(page.getByTestId("draft-section")).toContainText("Changes to version 1")
  await page.getByRole("link", { name: "See what changed since version 1" }).click()
  await expect(page).toHaveURL(new RegExp(`/graphs/${GRAPH}/diff\\?a=1&b=draft$`))
  await expect(page.getByTestId("diff-counts")).toContainText("Nodes +1 −0")
  const node = (id: string) =>
    page.locator(`[data-testid="flow-canvas"] .react-flow__node .fnode[data-step="${id}"]`).first()

  await expect(node(NEW_NODE)).toHaveAttribute("data-diff", "added")
  await expect(node("handoff_unavailable")).toHaveAttribute("data-diff", "changed")
  const changes = page.getByTestId("change-list")

  await expect(
    changes.getByTestId("section-change").filter({ hasText: "responses" }),
  ).toContainText("responses.expired.text.en.default")
  await expect(changes.getByTestId("section-change").filter({ hasText: "prompts" })).toHaveCount(1)

  // 11. Check the saved draft (Scenarios tab) and wait for its report.
  await page.goto(`/graphs/${GRAPH}/draft/scenarios`)
  await expect(page.getByTestId("no-check")).toBeVisible()
  await page.getByTestId("run-tests").click()
  const checkRun = page.getByTestId("check-run")

  await expect(checkRun).toHaveAttribute("data-status", "PASSED", { timeout: 150_000 })
  await expect(checkRun.getByTestId("check-details")).toContainText("of revision 2")
  await expect(page.getByTestId("scenario-result")).toHaveAttribute("data-status", "PASSED")

  // 12. Go live: the checklist, a change note, a confirmation.
  await page.getByRole("link", { name: "Go live", exact: true }).click()
  const gate = page.getByTestId("publish-gate")

  await expect(gate.getByTestId("gate-problems")).toContainText("No problems found")
  await expect(gate.getByTestId("gate-tests")).toContainText("Works in tests: 1 test pass")
  await page.getByLabel("What changed").fill("Journey: one more choice step")
  await page.getByTestId("go-live").click()
  await page.getByTestId("go-live-confirm-yes").click()
  await expect(page.getByTestId("publish-result")).toContainText(`is live (version ${next})`)
  published = next
  await expect(page.getByTestId(`version-row-${next}`)).toContainText("Live")

  // 13. Go back to the version live before, from the graph detail page, confirmed.
  await page
    .getByTestId(`version-row-${active}`)
    .getByRole("button", { name: `Go back to version ${active}…` })
    .click()
  await page.getByTestId("activate-confirm-yes").click()
  await expect(page.getByTestId("activate-result")).toContainText(
    `Version ${active} is live (it was version ${next})`,
  )
  await expect(page.getByTestId(`version-row-${active}`)).toContainText("Live")
  const events = page.getByTestId("audit-log").getByTestId("audit-event")

  await expect(events.first()).toHaveAttribute("data-kind", "ACTIVATED")
  await expect(page.getByTestId("audit-log")).toContainText(`Version ${next} was saved`)

  const after = defined(
    (await graphs()).find((g) => g.graph_id === GRAPH),
    `graph ${GRAPH}`,
  )

  expect(after.active).toBe(active)
  expect(after.versions.find((v) => v.version === next)?.status).toBe("PUBLISHED")
  expect(errors).toEqual([])
})
