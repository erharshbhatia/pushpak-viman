/**
 * Editors and data flow, against the throwaway backend.
 *
 * 1. After "Find the account" the account ID fills itself again (a ready-made flow's outputs
 *    count as saved on its outcome paths), with no "not saved before this step".
 * 2. An extra button left open and a detail nothing fills are plain
 *    validation problems; "End the conversation" wires the button and a closing reply with no
 *    Finish card to add; "Add a lookup before it" puts a lookup in front of the question; a new
 *    message is not "also used by" its own step; the card names the detail (‹Account ID›).
 * 3. A status shown as a code says so, and "Say it in words" writes the catalog's labels.
 * 4. The test chat's stop reason names the detail (“Account ID”), never the slot.
 *
 * Screenshots go to E2E_SHOTS when it is set .
 */
import { expect, test, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"
import { parseJson, type JsonObject } from "@/shared/lib/json"

import { objectAt, objectsAt, readJsonBody, textAt } from "../unit/support/json"
import {
  API,
  discardDraft,
  getDraft,
  parseDraftOut,
  saveDraft,
  type DraftOut,
} from "./support/backend"
import { openNode } from "./support/canvasHook"
import { pickOption } from "./support/select"

const FLOW = "e2e_data_flow"
const TALK = "e2e_data_talk"
const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }
const SHOTS = process.env.E2E_SHOTS

type Json = JsonObject

async function shot(page: Page, name: string): Promise<void> {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: false })
}

/** The shared "Conversation ended" ending, drawn (a step, or markers beside the steps that end there). */
const endingDrawn = (page: Page) =>
  page.locator(
    '[data-testid="flow-canvas"] .react-flow__node-step .fnode[data-step="conversation_ended"]',
    {
      hasText: "Conversation ended",
    },
  )
/** How many "Conversation ended" endings the working document holds (one, shared). */
const conversationEndings = (page: Page) =>
  page
    .evaluate(() => {
      const { __builderCanvas: hook } = window

      if (!hook) throw new Error("the canvas test hook is not installed")

      return JSON.stringify(hook.snapshot())
    })
    .then((text) => {
      // The flow canvas's snapshot is the working document, whose spec holds the nodes.
      const snapshot = objectAt(parseJson(text), "snapshot")
      const nodes = objectAt(objectAt(snapshot.spec, "snapshot.spec").nodes, "snapshot.spec.nodes")

      return objectsAt(Object.values(nodes), "snapshot.spec.nodes").filter(
        (n) => n.outcome === "CONVERSATION_ENDED",
      ).length
    })

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

const text = (t: string) => ({
  mode: "TEMPLATE",
  text: { en: { default: t } },
  evidence: [],
  fallback: null,
  instructions: null,
})

async function create(graphId: string, build: (draft: DraftOut) => Json): Promise<DraftOut> {
  await discardDraft(graphId)
  const created = await fetch(`${API}/drafts`, {
    method: "POST",
    headers: WRITE,
    body: JSON.stringify({ graph_id: graphId, kind: "ROOT" }),
  })

  if (!created.ok) throw new Error(`create draft: HTTP ${created.status}`)

  const draft = parseDraftOut(await readJsonBody(created))

  return saveDraft(graphId, draft, { spec: build(draft) })
}

/** Find the account, then restart an instance (no action picked yet). */
function seedFlow(): Promise<DraftOut> {
  return create(FLOW, (draft) => ({
    ...draft.spec,
    graph: {
      ...objectAt(draft.spec.graph, "spec.graph"),
      title: "Find, then restart",
      connectors: ["gpucloud"],
    },
    entry: "find_customer",
    context: {
      account: { type: "gpucloud.Account", source: "ENTERPRISE" },
      checked: { type: "enum[NONE, KNOWN_CONTACT, GIVEN_ID]", source: "COMPUTED" },
    },
    nodes: {
      find_customer: {
        type: "SUBGRAPH",
        graph: "find_account@1",
        input: { purpose: "'RESTART'" },
        save_as: "ctx",
        edges: { FOUND: "restart", NOT_FOUND: "done" },
      },
      restart: { type: "ACT", edges: { confirmed: "done" } },
      done: { type: "COMPLETE", outcome: "DONE" },
    },
    responses: {},
  }))
}

/** A question with a "Main menu" button, then "is this the right account?". */
function seedTalk(): Promise<DraftOut> {
  return create(TALK, (draft) => ({
    ...draft.spec,
    graph: { ...objectAt(draft.spec.graph, "spec.graph"), title: "Report a problem" },
    intents: [
      {
        id: "E2E_LIGHT_REPORT",
        description: "Customer reports a flickering status light for the data-flow test",
        examples: { en: ["the status light on my rack keeps flickering"] },
        // In the menu, so the test chat starts it with a tap: no AI has to read the phrase.
        buttons: ["menu.status_light"],
        menu_label: { en: "Status light" },
      },
    ],
    entry: "ask_issue",
    context: {
      ask_issue: {
        type: "enum[gpu_error, slow_job]",
        source: "CUSTOMER",
        freshness: null,
        pii: false,
      },
      account_id: { type: "string", source: "COMPUTED", freshness: null, pii: false },
      update: {
        type: "gpucloud.InstanceOperationEvent",
        source: "ENTERPRISE",
        freshness: null,
        pii: false,
      },
    },
    responses: {
      ask_issue_prompt: text("Is it a GPU error, or a slow job?"),
      ask_issue_answers: text(
        "{% if item == 'gpu_error' %}GPU error{% elif item == 'slow_job' %}Slow job{% else %}{{ item }}{% endif %}",
      ),
      ask_issue_main_menu_button: text("Main menu"),
      right_one: text(
        "We found account {{ ctx.account_id }} from your last chat. Is this the right one?",
      ),
      status_update: text("Update on your restart: {{ ctx.update.status }}"),
    },
    nodes: {
      ask_issue: {
        type: "CHOOSE",
        prompt: "ask_issue_prompt",
        choices: ["gpu_error", "slow_job"],
        choice_labels: "ask_issue_answers",
        save_as: "ctx.ask_issue",
        extra_options: [{ id: "main_menu", label: "ask_issue_main_menu_button" }],
        edges: { "choice.gpu_error": "right_one", "choice.slow_job": "right_one" },
      },
      right_one: {
        type: "CONFIRM",
        prompt: "right_one",
        edges: { yes: "tell_update", no: "done" },
      },
      tell_update: {
        type: "RESPOND",
        title: "Tell the update",
        message: "status_update",
        edges: { next: "done" },
      },
      done: { type: "COMPLETE", outcome: "DONE" },
      expired: { type: "COMPLETE", outcome: "EXPIRED" },
    },
    defaults: { prompt_ttl: "24h", on_prompt_expired: "expired" },
  }))
}

async function endAllPreviews(): Promise<void> {
  const response = await fetch(`${API}/previews`)

  if (!response.ok) return

  const items = objectsAt(
    objectAt(await readJsonBody(response), "previews").items,
    "previews.items",
  )

  for (const item of items)
    await fetch(`${API}/previews/${textAt(item.preview_id, "preview_id")}`, {
      method: "DELETE",
      headers: { "X-Builder-Client": "e2e" },
    })
}

test.afterAll(async () => {
  await Promise.all([discardDraft(FLOW), discardDraft(TALK), endAllPreviews()])
})

test('The account ID fills itself again after "Find the account"', async ({ page }) => {
  const errors = collectErrors(page)

  await seedFlow()
  await page.goto(`/graphs/${FLOW}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText("3 steps")
  await openNode(page, "restart")
  const tool = page.getByTestId("field-tool")

  await tool.click()
  await tool.fill("restart instance")
  await expect(page.getByTestId("field-tool-option")).toHaveCount(1)
  await tool.press("Enter")
  await expect(tool).toHaveAttribute("data-value", "instances.restart")
  // The found account's ID, filled by itself, never "not saved before this step".
  await expect(page.getByTestId("field-input-chip-account_id")).toContainText("(automatic)")
  await expect(page.getByTestId("field-input-chip-account_id")).toContainText("Account ID")
  await expect(page.getByTestId("node-panel")).not.toContainText("not saved before this step")
  await shot(page, "data-flow-01-autofill")
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  const nodes = objectAt((await getDraft(FLOW)).spec.nodes, "spec.nodes")

  expect(objectAt(objectAt(nodes.restart, "restart").input, "restart.input").account_id).toBe(
    "ctx.account.account_id",
  )
  expect(errors).toEqual([])
})

test("an open button and an unfilled detail are plain problems; End the conversation; Add a lookup before it", async ({
  page,
}) => {
  test.setTimeout(180_000)
  const errors = collectErrors(page)

  await seedTalk()
  await page.goto(`/graphs/${TALK}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText("5 steps")

  // The step names no detail by its code (the flow canvas shows names; the message and its
  // ‹Account ID› chip are in the panel, checked below).
  const card = page.locator('[data-testid="flow-canvas"] .react-flow__node[data-id="right_one"]')

  await expect(card.locator(".name .full")).toHaveText("Ask: Is this the right one?")
  await expect(card).not.toContainText("account_id")

  // Validation: both problems, in plain words, by name.
  await page.getByRole("button", { name: "Run validation" }).click()
  const validation = page.getByTestId("validation")

  await expect(validation).toContainText(
    "The “Main menu” button goes nowhere: say where it goes (another step, or “End the conversation”).",
  )
  await expect(validation).toContainText(
    "“Account ID” is used here, but no step before this one fills it: add a lookup before it.",
  )
  await expect(page.getByTestId("validation-group-right_one")).toContainText(
    "Ask: Is this the right one?",
  )
  await expect(validation).not.toContainText("ctx.")
  await expect(validation).not.toContainText("B10")
  // One count: the builder's own problems are in the verdict, the group headings and
  // the canvas badge, the same number everywhere.
  const verdict = (await validation.textContent()) ?? ""
  const total = Number(/✗ (\d+) things? to fix/.exec(verdict)?.[1] ?? 0)

  expect(total).toBeGreaterThanOrEqual(2)
  const groups = await validation.getByTestId("validation-group-count").allTextContents()
  const grouped = groups.reduce((n, g) => n + Number(/(\d+) things? to fix/.exec(g)?.[1] ?? 0), 0)

  expect(grouped).toBe(total)
  await expect(
    page.getByTestId("validation-group-right_one").getByTestId("validation-group-count"),
  ).toContainText("1 thing to fix")
  await expect(page.getByTestId("flow-problems")).toContainText(`${total} to fix`)
  await shot(page, "data-flow-02-validation-problems")

  // The extra button: not connected yet, then "End the conversation".
  await openNode(page, "ask_issue")
  const row = page.getByTestId("exit-row-option.main_menu")

  await expect(row).toContainText("not connected yet")
  await pickOption(row.getByRole("combobox").first(), { label: "End the conversation" })
  await expect(endingDrawn(page)).not.toHaveCount(0)
  await expect.poll(() => conversationEndings(page)).toBe(1)
  await expect(page.getByTestId("canvas-status")).toContainText("6 steps")
  await shot(page, "data-flow-03-end-the-conversation")

  // The question reading the account ID: a warning chip, the line, and "Add a lookup before it".
  await openNode(page, "right_one")
  const prompt = page.getByTestId("field-prompt-editor-text")

  await expect(prompt.locator('[data-testid="detail-chip"].missing')).toHaveText("Account ID")
  const unfilled = page.getByTestId("field-prompt-unfilled")

  await expect(unfilled).toContainText("“Account ID” is not filled by any step before this one")
  await shot(page, "data-flow-04-unfilled-detail")
  await page.getByTestId("field-prompt-unfilled-add-lookup").click()
  await expect(page.getByTestId("node-panel")).toHaveAttribute("data-node-id", "look_up_account_id")
  await expect(page.getByTestId("canvas-status")).toContainText("7 steps")
  await shot(page, "data-flow-05-lookup-added")

  // A new reply from the palette: its message is not "also used by" itself, and its
  // "Then" ends the conversation through the same ending.
  // The validation list floats over the top of the canvas: fold it before dropping.
  if ((await validation.getAttribute("open")) !== null) await validation.locator("summary").click()

  await expect(validation).not.toHaveAttribute("open", "")
  const flow = page.getByTestId("flow-canvas")
  const pane = flow.locator(".react-flow__pane")
  const box = defined(await pane.boundingBox(), "pane box")

  await flow
    .getByTestId("palette-RESPOND")
    .dragTo(pane, { targetPosition: { x: Math.round(box.width * 0.7), y: 160 } })
  await expect(page.getByTestId("canvas-status")).toContainText("8 steps")
  await expect(page.getByTestId("node-panel")).toBeVisible()
  await page
    .getByTestId("field-message-editor-text")
    .fill("For a slow job please read the help pages first.")
  await page.getByTestId("node-panel").getByText("What happens next").click()
  await expect(page.getByTestId("field-message-shared")).toHaveCount(0)
  await pickOption(page.getByTestId("edge-next-target-0"), { label: "End the conversation" })
  await expect(endingDrawn(page)).not.toHaveCount(0)
  await expect.poll(() => conversationEndings(page)).toBe(1)
  await shot(page, "data-flow-06-reply-ends")

  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  const saved = await getDraft(TALK)
  const nodes = objectAt(saved.spec.nodes, "spec.nodes")
  const askIssueEdges = objectAt(objectAt(nodes.ask_issue, "ask_issue").edges, "ask_issue.edges")

  expect(nodes.conversation_ended).toMatchObject({
    type: "COMPLETE",
    outcome: "CONVERSATION_ENDED",
  })
  expect(askIssueEdges["option.main_menu"]).toBe("conversation_ended")
  expect(nodes.look_up_account_id).toMatchObject({ type: "FETCH", edges: { next: "right_one" } })
  expect(askIssueEdges["choice.gpu_error"]).toBe("look_up_account_id")
  const reply = defined(
    objectsAt(Object.values(nodes), "spec.nodes").find(
      (n) => n.type === "RESPOND" && n !== nodes.tell_update,
    ),
    "another RESPOND node",
  )

  expect(objectAt(reply.edges, "reply.edges").next).toBe("conversation_ended")

  // Validation again: the button problem is gone (the new lookup still needs its action).
  await page.getByRole("button", { name: "Run validation" }).click()
  await expect(validation).not.toContainText("goes nowhere")
  await expect(validation).not.toContainText("never reaches a finish")
  expect(errors).toEqual([])
})

test("a status shown as a code says so, and Say it in words uses the catalog's labels", async ({
  page,
}) => {
  const errors = collectErrors(page)

  await seedTalk()
  await page.goto(`/graphs/${TALK}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText("5 steps")
  await openNode(page, "tell_update")
  const coded = page.getByTestId("field-message-coded")

  await expect(coded).toContainText("“Update › Status” shows customers a code (like IN_PROGRESS)")
  // The Insert menu offers the words first.
  await page.getByTestId("insert-detail-open").click()
  const items = page.getByTestId("insert-detail-item").filter({ hasText: "Update › Status" })

  await expect(items.first()).toHaveText("Update › Status (in words)")
  await expect(items.nth(1)).toHaveText("Update › Status (as a code)")
  // (Escape would also close the panel.)
  await page.getByTestId("insert-detail-open").click()
  await shot(page, "data-flow-07-status-as-code")
  await page.getByTestId("field-message-say-in-words").click()
  await expect(page.getByTestId("field-message-editor-text").getByTestId("detail-chip")).toHaveText(
    ["Update › Status (in words)"],
  )
  await expect(coded).toHaveCount(0)
  await shot(page, "data-flow-08-status-in-words")
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  const responses = objectAt((await getDraft(TALK)).spec.responses, "spec.responses")
  const said = textAt(
    objectAt(
      objectAt(objectAt(responses.status_update, "status_update").text, "status_update.text").en,
      "status_update.text.en",
    ).default,
    "status_update.text.en.default",
  )

  expect(said).toContain("ctx.update.status == 'SUCCEEDED' %}Finished")
  // The engine accepts the template as it is (no new filter needed).
  const checked = await fetch(`${API}/drafts/${TALK}/validate`, {
    method: "POST",
    headers: WRITE,
    body: "{}",
  })
  const found = objectsAt(
    objectAt(await readJsonBody(checked), "validation").diagnostics,
    "diagnostics",
  )

  expect(
    found.filter((d) => textAt(d.yaml_path, "yaml_path").startsWith("responses.status_update")),
  ).toEqual([])
  expect(said).toContain("{% else %}{{ ctx.update.status }}{% endif %}")
  expect(errors).toEqual([])
})

test("the test chat names the detail it could not read", async ({ page }) => {
  test.setTimeout(180_000)
  const errors = collectErrors(page)
  const draft = await seedTalk()
  // Wire the button so the first question is complete; the account ID is still filled by nothing.
  const nodes = objectAt(draft.spec.nodes, "spec.nodes")
  const askIssue = objectAt(nodes.ask_issue, "ask_issue")

  await saveDraft(TALK, draft, {
    spec: {
      ...draft.spec,
      nodes: {
        ...nodes,
        ask_issue: {
          ...askIssue,
          edges: { ...objectAt(askIssue.edges, "ask_issue.edges"), "option.main_menu": "done" },
        },
      },
    },
  })
  await endAllPreviews()
  await page.goto(`/chat?target=draft&graph=${TALK}`)
  await pickOption(page.getByLabel("Customer opens with"), "E2E_LIGHT_REPORT")
  await page.getByRole("button", { name: "Start the test chat" }).click()
  const out = page.getByTestId("chat-out").last()

  await expect(out).toContainText("Is it a GPU error", { timeout: 60_000 })
  await out.getByRole("button", { name: "GPU error" }).click()
  const failure = page.getByTestId("chat-failure")

  await expect(failure).toContainText("“Account ID”", { timeout: 60_000 })
  await expect(failure).not.toContainText("“account_id”")
  await expect(failure).not.toContainText(" node")
  await shot(page, "data-flow-09-chat-names-detail")
  await endAllPreviews()
  expect(errors).toEqual([])
})
