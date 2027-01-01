/**
 * Status-update wiring the system works out. Against the throwaway backend,
 * the author builds "restart an instance → wait for its update → tell the customer" with
 * names and choices only, and never types a key:
 *
 * 1. the restart says its updates are linked automatically (the connector declares them);
 * 2. the wait picks what it waits for from the restart and has no key field;
 * 3. the saved document has no `correlate` and no wait `key`;
 * 4. a test chat of the draft reaches the wait, an update is simulated with no key, and the
 *    customer gets the status message.
 *
 * Needs RE_BUILDER__PREVIEW_WORLDS and a model key (the customer's opening words are
 * understood by the binding agent).
 */
import { expect, test } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { objectAt, objectMapAt, readJsonBody } from "../unit/support/json"
import { API, discardDraft, getDraft, saveDraft, parseDraftOut } from "./support/backend"
import { customerOptionLabel, previewIdsAt } from "./support/builder-readers"
import { openNode } from "./support/canvasHook"
import { pickOption, selectedValue } from "./support/select"

/** The same editors on both canvases (the flow canvas opens them in its side column). */
const GRAPH = "e2e_derived_waits"
const INTENT = "E2E_DERIVED_CABINET_CHECK"
const FIXTURE = "healthy"
const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }

/** A new draft: the intent, and an action with nothing set yet before the end. */
async function seed(): Promise<void> {
  await discardDraft(GRAPH)
  const created = await fetch(`${API}/drafts`, {
    method: "POST",
    headers: WRITE,
    body: JSON.stringify({ graph_id: GRAPH, kind: "ROOT" }),
  })

  if (!created.ok) throw new Error(`create draft: HTTP ${created.status}`)

  const draft = parseDraftOut(await readJsonBody(created))

  await saveDraft(GRAPH, draft, {
    spec: {
      ...draft.spec,
      graph: {
        ...objectAt(draft.spec.graph, "spec.graph"),
        title: "Restart and tell (derived waits)",
        connectors: ["gpucloud"],
      },
      intents: [
        {
          id: INTENT,
          // Words of its own: loop.spec leaves a live restart workflow with the usual phrases.
          description: "Customer wants to log a cabinet door check for the derived-waits test",
          examples: {
            en: [
              "log a cabinet door check",
              "the cabinet door in my cage is loose",
              "cabinet door check report",
            ],
          },
          // In the menu, so the test chat starts it with a tap: no AI has to read the phrase.
          buttons: ["menu.cabinet_door_check"],
          menu_label: { en: "Cabinet door check" },
        },
      ],
      entry: "restart_it",
      nodes: { restart_it: { type: "ACT" }, done: { type: "COMPLETE", outcome: "DONE" } },
      responses: {},
    },
  })
}

async function endAllPreviews(): Promise<void> {
  const listed = await fetch(`${API}/previews`)

  if (!listed.ok) return

  for (const previewId of previewIdsAt(await readJsonBody(listed)))
    await fetch(`${API}/previews/${previewId}`, { method: "DELETE", headers: WRITE })
}

async function customerLabel(): Promise<string> {
  const response = await fetch(`${API}/previews/options`)

  return customerOptionLabel(await readJsonBody(response), FIXTURE)
}

test.beforeEach(async () => {
  await endAllPreviews()
  await seed()
})
test.afterEach(endAllPreviews)
test.afterAll(() => discardDraft(GRAPH))

test(`restart → wait with no keys typed; a simulated update reaches the customer`, async ({
  page,
}) => {
  test.setTimeout(300_000)
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))
  /** "＋ new step here…" from a target picker: the kind and a name, nothing else. */
  const newStep = async (picker: string, kind: string, name: string) => {
    // The step made is opened (one gesture); come back to the step being edited afterwards.
    const source = (await page.getByTestId("node-panel").getAttribute("data-node-id")) ?? ""

    await pickOption(page.getByTestId(picker), { label: "＋ new step of another kind…" })
    await pickOption(page.getByTestId(`${picker}-new-type`), kind)
    await page.getByTestId(`${picker}-new-id`).fill(name)
    await page.getByTestId(`${picker}-new-create`).click()
    await openNode(page, source)
  }

  await page.goto(`/graphs/${GRAPH}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText("2 steps")
  const panel = page.getByTestId("node-panel")

  // 1. The restart: what to do and what to send; the updates are linked by the system.
  await openNode(page, "restart_it")
  // The action is picked by its catalog title; typing alone never stores a tool.
  const tool = page.getByTestId("field-tool")

  await tool.click()
  await tool.fill("restart instance")
  await expect(page.getByTestId("field-tool-option")).toHaveCount(1)
  await tool.press("Enter")
  await expect(tool).toHaveAttribute("data-value", "instances.restart")
  await page.getByTestId("field-input-value-account_id").fill("AK-1001")
  await page.getByTestId("field-input-value-instance_id").fill("gpu-nil-01")
  await page.getByTestId("field-input-value-reason").fill("Restart asked for in chat")
  await expect(page.getByTestId("action-updates")).toContainText(
    "Restart updates from the data centre are linked automatically",
  )
  await expect(panel).not.toContainText("Which reference in the result")
  await newStep("edge-confirmed-target-0", "WAIT_EVENT", "Wait for update")
  await pickOption(page.getByTestId("edge-failed-target-0"), "done")
  await pickOption(page.getByTestId("edge-unknown-target-0"), "done")

  // 2. The wait: its source comes from the restart; a time limit and where to go, no key.
  await openNode(page, "wait_for_update")
  await expect(selectedValue(page.getByTestId("field-source"))).toHaveValue("instance_operation")
  // The untitled restart goes by what it does, the catalog title.
  await expect(page.getByTestId("wait-linked")).toContainText("Restart an instance")
  await expect(panel).not.toContainText("Which request")
  await page.getByTestId("field-timeout").fill("1")
  await pickOption(page.getByTestId("field-timeout-unit"), "d")
  await newStep("edge-next-target-0", "RESPOND", "Tell update")
  await pickOption(page.getByTestId("edge-timeout-target-0"), "done")

  // 3. The status message, then validate and save.
  await openNode(page, "tell_update")
  // The message box is the detail-chip box, not a template textarea.
  await page
    .getByTestId("field-message-editor-text")
    .fill("There is news about your restart: the instance is back.")
  await pickOption(page.getByTestId("edge-next-target-0"), "done")
  await page.getByRole("button", { name: "Run validation" }).click()
  await expect(page.getByTestId("validation")).toContainText("✓ Ready")
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")

  const nodes = objectMapAt((await getDraft(GRAPH)).spec.nodes, "spec.nodes")

  expect(nodes.restart_it).toMatchObject({
    tool: "instances.restart",
    save_as: "ctx.restart_it",
  })
  expect(defined(nodes.restart_it, "node restart_it").correlate ?? null).toBeNull()
  expect(nodes.wait_for_update).toMatchObject({
    source: "instance_operation",
    edges: { next: "tell_update" },
  })
  // The builder wrote the key: the operation the restart returned.
  expect(defined(nodes.wait_for_update, "node wait_for_update").key).toBe(
    "ctx.restart_it.operation_id",
  )

  // 4. Try it: the chat waits for the update; simulate one (no key) and see the message.
  const label = await customerLabel()

  await page.goto(`/chat?target=draft&graph=${GRAPH}`)
  await pickOption(page.getByLabel("Test customer"), { label })
  await page.getByRole("button", { name: "Start the test chat" }).click()
  await expect(page.getByTestId("chat-status")).toContainText("Waiting for a system update (", {
    timeout: 90_000,
  })
  const simulate = page.getByTestId("simulate-waiting")

  await expect(simulate).toContainText("Send a system update (")
  await expect(page.getByLabel("Event key")).toHaveCount(0)
  await simulate.getByRole("button", { name: /finished/i }).click()
  await expect(page.getByTestId("chat-messages")).toContainText(
    "There is news about your restart",
    {
      timeout: 30_000,
    },
  )
  await expect(page.getByTestId("chat-end")).toContainText("Finished")
  expect(errors).toEqual([])
})
