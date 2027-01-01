/**
 * Conversation polish, against the throwaway backend.
 *
 * 1. A brand-new workflow starts valid: its first step brings the closing cards (no V017), the
 *    builder's own message ids have no spaces (no V030), and Settings → Where and when offers the
 *    plain choice.
 * 2. Details as chips: "Insert detail" by friendly name and "Remember something new" (no
 *    `{{ ctx.… }}` typed, no V011 dead end: a detail nothing saves is offered "Remember" on the
 *    spot); a template already there renders as chips; the agent note reads as chips.
 * 3. Extra buttons like answers: one box, a generated id, their own exit dot and row; the test
 *    chat shows the first question with the extra button and follows it.
 * 4. Answers and extra buttons are translated by "Translate".
 * 5. Settings → Advanced messages: titled by card, channels by name, the Insert menu instead of
 *    filter names, evidence as a checklist.
 *
 * Screenshots go to E2E_SHOTS when it is set (the change record's evidence).
 */
import { expect, test, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { objectAt, objectsAt, readJsonBody, textAt } from "../unit/support/json"
import {
  API,
  discardDraft,
  discardGenerated,
  getDraft,
  parseDraftOut,
  saveDraft,
  type DraftOut,
} from "./support/backend"
import { openNode } from "./support/canvasHook"
import { GEMINI, needsGemini } from "./support/model"
import { pickOption, selectedValue } from "./support/select"
import { openAdvanced } from "./support/settingsNav"

const NEW_ROOT = "e2e_report_gpu_error"
const GRAPH = "e2e_conversation"
const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }
const SHOTS = process.env.E2E_SHOTS

interface Diagnostic {
  code: string
  message: string
  yaml_path: string
}

async function shot(page: Page, name: string): Promise<void> {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: false })
}

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

async function validate(graphId: string): Promise<Diagnostic[]> {
  const response = await fetch(`${API}/drafts/${graphId}/validate`, {
    method: "POST",
    headers: WRITE,
    body: "{}",
  })

  if (!response.ok) throw new Error(`validate: HTTP ${response.status}`)

  return objectsAt(
    objectAt(await readJsonBody(response), "validation").diagnostics,
    "diagnostics",
  ).map((d) => ({
    code: textAt(d.code, "diagnostic.code"),
    message: textAt(d.message, "diagnostic.message"),
    yaml_path: textAt(d.yaml_path, "diagnostic.yaml_path"),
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

const text = (t: string) => ({
  mode: "TEMPLATE",
  text: { en: { default: t } },
  evidence: [],
  fallback: null,
  instructions: null,
})

/** A draft with a question (two answers), a reply and a hand-over, all ending; nothing else. */
async function seed(): Promise<DraftOut> {
  await discardDraft(GRAPH)
  const created = await fetch(`${API}/drafts`, {
    method: "POST",
    headers: WRITE,
    body: JSON.stringify({ graph_id: GRAPH, kind: "ROOT" }),
  })

  if (!created.ok) throw new Error(`create draft: HTTP ${created.status}`)

  const draft = parseDraftOut(await readJsonBody(created))

  return saveDraft(GRAPH, draft, {
    spec: {
      ...draft.spec,
      graph: { ...objectAt(draft.spec.graph, "spec.graph"), title: "Conversation check" },
      intents: [
        {
          id: "E2E_FAN_REPORT",
          // Words of its own: loop.spec may leave a live restart workflow with the usual phrases.
          description: "Customer wants to report a humming fan for the conversation-polish test",
          examples: { en: ["the fan in my rack is humming loudly"] },
          // In the menu, so the test chat starts it with a tap: no AI has to read the phrase.
          buttons: ["menu.noisy_fan"],
          menu_label: { en: "Noisy fan" },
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
        account_id: { type: "string", source: "CUSTOMER", freshness: null, pii: false },
      },
      responses: {
        ask_issue_prompt: text("Is it a GPU error, or a slow job?"),
        ask_issue_answers: text(
          "{% if item == 'gpu_error' %}GPU error{% elif item == 'slow_job' %}Slow job{% else %}{{ item }}{% endif %}",
        ),
        tell: text("We found account {{ ctx.account_id }} from your last chat."),
        menu: text("This is the main menu."),
      },
      nodes: {
        ask_issue: {
          type: "CHOOSE",
          title: "Which problem?",
          prompt: "ask_issue_prompt",
          choices: ["gpu_error", "slow_job"],
          choice_labels: "ask_issue_answers",
          save_as: "ctx.ask_issue",
          edges: { "choice.gpu_error": "tell", "choice.slow_job": "tell" },
        },
        tell: {
          type: "RESPOND",
          title: "Tell what we found",
          message: "tell",
          edges: { next: "handoff" },
        },
        handoff: {
          type: "HANDOFF",
          title: "Hand to a person",
          queue: "support_desk",
          reason_codes: "['NEEDS_HELP']",
          edges: { release: "done", sla_breach: "done" },
        },
        main_menu: {
          type: "RESPOND",
          title: "Show the main menu",
          message: "menu",
          edges: { next: "done" },
        },
        done: { type: "COMPLETE", outcome: "DONE" },
        expired: { type: "COMPLETE", outcome: "EXPIRED" },
      },
      defaults: { prompt_ttl: "24h", on_prompt_expired: "expired" },
    },
  })
}

test.beforeAll(async () => {
  await Promise.all([discardGenerated(NEW_ROOT), endAllPreviews()])
})
test.afterAll(async () => {
  await Promise.all([discardDraft(NEW_ROOT), discardDraft(GRAPH), endAllPreviews()])
})

test("a brand-new workflow starts valid: closing cards, no spaces in ids, a plain expiry choice", async ({
  page,
}) => {
  const errors = collectErrors(page)

  await page.goto("/new")
  await page.getByTestId("new-graph-name").fill("E2E report GPU error")
  await page.getByTestId("new-graph-phrases").fill("my GPU shows an error")
  await page.getByTestId("new-graph-create").click()
  await expect(page.getByTestId("draft-status")).toContainText("E2E report GPU error")

  // Drop a question on the empty canvas: the closing cards come with it.
  const canvas = page.getByTestId("flow-canvas")
  const pane = canvas.locator(".react-flow__pane")
  const box = defined(await pane.boundingBox(), "pane box")

  await canvas
    .getByTestId("palette-CHOOSE")
    .dragTo(pane, { targetPosition: { x: Math.round(box.width * 0.4), y: 120 } })
  await expect(page.getByTestId("canvas-status")).toContainText("3 steps")
  await expect
    .poll(() =>
      page.evaluate(() => {
        const { __builderCanvas: hook } = window

        return (hook?.edges() ?? []).length
      }),
    )
    .toBe(1)
  const drawn = () =>
    canvas
      .locator(".react-flow__node-step .fnode[data-step]")
      .evaluateAll((els) => new Set(els.map((el) => el.getAttribute("data-step"))).size)

  // The question, the expiry reply and its finish ("Closed, no reply") are drawn: every Finish
  // step is a card of its own.
  await expect.poll(drawn).toBe(3)
  await expect
    .poll(() =>
      page.evaluate(() => {
        const { __builderCanvas: hook } = window

        return (hook?.nodes() ?? []).length
      }),
    )
    .toBe(3)
  await expect(
    canvas
      .locator(".react-flow__node-step")
      .filter({ hasText: "When the customer stops replying" }),
  ).toHaveCount(1)

  // The question's panel stays open; its message gets an id without spaces.
  await expect(page.getByTestId("node-panel")).toBeVisible()
  await page.getByTestId("field-prompt-editor-text").fill("Is it a GPU error, or a slow job?")
  await page.getByTestId("answer-0-label").fill("GPU error")
  await page.getByTestId("answer-0-label").press("Enter")
  await shot(page, "conversation-01-new-workflow")
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")

  const saved = await getDraft(NEW_ROOT)
  const defaults = objectAt(saved.spec.defaults, "spec.defaults")

  expect(defaults.on_prompt_expired).toBe("when_the_customer_stops_replying")

  for (const id of Object.keys(objectAt(saved.spec.responses, "spec.responses")))
    expect(id).toMatch(/^[a-z][a-z0-9_]*$/)

  const codes = (await validate(NEW_ROOT)).map((d) => d.code)

  expect(codes).not.toContain("V017")
  expect(codes).not.toContain("V030")

  // Settings → Where and when: the plain choice, no setting names.
  await page.getByRole("link", { name: "Settings", exact: true }).click()
  const choice = page.getByTestId("expiry-choice")

  await expect(choice).toContainText("When a question gets no answer in time")
  await expect(selectedValue(page.getByTestId("expiry-choice-select"))).toHaveValue("__auto__")
  await expect(page.getByTestId("settings-where")).not.toContainText("on_prompt_expired")
  await shot(page, "conversation-02-expiry-choice")
  expect(errors).toEqual([])
})

test("details as chips, remember on the spot, extra buttons with their own exit, chat", async ({
  page,
}) => {
  test.setTimeout(240_000)
  const errors = collectErrors(page)

  await seed()
  await page.goto(`/graphs/${GRAPH}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText("6 steps")

  // An existing template renders as chips: no `{{ ctx.account_id }}` on the screen.
  await openNode(page, "tell")
  const message = page.getByTestId("field-message-editor-text")

  await expect(message.getByTestId("detail-chip")).toHaveText(["Account ID"])
  await expect(page.getByTestId("node-panel")).not.toContainText("{{")

  // Insert a saved detail by its friendly name, then remember a new one on the spot.
  await message.click()
  await page.keyboard.press("End")
  await page.keyboard.type(" Your problem: ")
  await page.getByTestId("insert-detail-open").click()
  await expect(page.getByTestId("insert-detail-menu")).toContainText("Saved in this conversation")
  await expect(page.getByTestId("insert-detail-menu")).not.toContainText("ctx.")
  await page.getByTestId("insert-detail-item").filter({ hasText: "Ask issue (in words)" }).click()
  await page.keyboard.type(". We will call at ")
  await page.getByTestId("insert-detail-open").click()
  await page.getByTestId("insert-detail-remember").click()
  await page.getByTestId("insert-detail-remember-name").fill("Preferred time")
  await page.getByTestId("insert-detail-remember-add").click()
  await expect(message.getByTestId("detail-chip")).toHaveText([
    "Account ID",
    "Ask issue (in words)",
    "Preferred time",
  ])
  await shot(page, "conversation-03-chips-insert")
  // No "not declared (Settings → Context)" dead end: nothing is wrong with the message.
  await page.getByTestId("node-panel").getByText("What happens next").click()
  await expect(page.getByTestId("check-field-message")).toHaveCount(0)

  // The agent note is written from the conversation and reads as chips.
  await openNode(page, "handoff")
  await page.getByTestId("handoff-note-fill").click()
  const note = page.getByTestId("field-summary-editor-text")

  await expect(note).toContainText("The customer needs help from a person.")
  await expect(note.getByTestId("detail-chip").first()).toContainText("(when known)")
  await expect(note).not.toContainText("{%")
  await shot(page, "conversation-04-agent-note")

  // Extra buttons like answers: one box, an exit row and an exit dot of their own.
  await openNode(page, "ask_issue")
  await page.getByTestId("extra-add").click()
  await page.getByTestId("extra-new-label").fill("Main menu")
  await page.getByTestId("extra-new-label").press("Enter")
  await expect(page.getByTestId("extra-0-label")).toHaveValue("Main menu")
  await expect(page.getByTestId("node-panel")).not.toContainText("Label (response)")
  const row = page.getByTestId("exit-row-option.main_menu")

  await expect(row).toContainText("Main menu")
  await pickOption(row.getByRole("combobox").first(), "main_menu")
  // On the canvas the extra button's way out is a line of its own.
  await expect(
    page.locator(
      '[data-testid="flow-canvas"] path.line[data-edges~="ask_issue--option.main_menu--0"]',
    ),
  ).toHaveCount(1)

  await shot(page, "conversation-05-extra-buttons")

  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  const saved = await getDraft(GRAPH)
  const nodes = objectAt(saved.spec.nodes, "spec.nodes")
  const responses = objectAt(saved.spec.responses, "spec.responses")
  const askIssue = objectAt(nodes.ask_issue, "ask_issue")
  /** A message's texts by language. */
  const textsOf = (id: string) =>
    objectAt(objectAt(responses[id], `responses.${id}`).text, `responses.${id}.text`)
  const englishOf = (id: string) => objectAt(textsOf(id).en, `responses.${id}.text.en`).default

  expect(askIssue.extra_options).toEqual([{ id: "main_menu", label: "ask_issue_main_menu_button" }])
  expect(objectAt(askIssue.edges, "ask_issue.edges")["option.main_menu"]).toBe("main_menu")
  const buttonText = englishOf("ask_issue_main_menu_button")

  expect(buttonText).toBe("Main menu")
  const tell = textAt(englishOf("tell"), "responses.tell.text.en.default")

  expect(tell).toContain("{% if ctx.ask_issue == 'gpu_error' %}GPU error")
  expect(tell).toContain("{{ ctx.preferred_time }}")
  expect(objectAt(saved.spec.context, "spec.context").preferred_time).toMatchObject({
    type: "string",
  })
  const diagnostics = await validate(GRAPH)

  expect(
    diagnostics.filter((d) => d.code === "V011" || d.code === "V029" || d.code === "V030"),
  ).toEqual([])

  // The test chat: the first question shows its extra button and follows it (no crash).
  await page.goto(`/chat?target=draft&graph=${GRAPH}`)
  await pickOption(page.getByLabel("Customer opens with"), "E2E_FAN_REPORT")
  await page.getByRole("button", { name: "Start the test chat" }).click()
  const out = page.getByTestId("chat-out").last()

  await expect(out).toContainText("Is it a GPU error", { timeout: 60_000 })
  await expect(out.getByRole("button", { name: "Main menu" })).toBeVisible()
  await shot(page, "conversation-06-chat-extra-button")
  await out.getByRole("button", { name: "Main menu" }).click()
  await expect(page.getByTestId("chat-messages")).toContainText("This is the main menu.")
  await endAllPreviews()
  expect(errors).toEqual([])
})

test(
  "answers and extra buttons are translated: the model drafts, the author reviews",
  GEMINI,
  async ({ page }) => {
    needsGemini("translations")
    test.setTimeout(240_000)
    const errors = collectErrors(page)

    await seed()
    await page.goto(`/graphs/${GRAPH}/draft`)
    await openNode(page, "ask_issue")
    await page.getByTestId("extra-add").click()
    await page.getByTestId("extra-new-label").fill("Main menu")
    await page.getByTestId("extra-new-label").press("Enter")
    await page.getByTestId("answers-translate").click()
    await expect(page.getByTestId("answers-translate-note")).toContainText("Drafted", {
      timeout: 60_000,
    })
    await expect(page.getByTestId("answer-0-label")).not.toHaveValue("")
    await page.getByTestId("extra-translate").click()
    await expect(page.getByTestId("extra-translate-note")).toContainText("Drafted", {
      timeout: 60_000,
    })
    await page.getByTestId("save-draft").click()
    await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
    const responses = objectAt((await getDraft(GRAPH)).spec.responses, "spec.responses")

    for (const id of ["ask_issue_main_menu_button", "ask_issue_answers"]) {
      const texts = objectAt(
        objectAt(responses[id], `responses.${id}`).text,
        `responses.${id}.text`,
      )

      expect(Object.keys(texts)).toEqual(expect.arrayContaining(["en", "hi", "bn"]))
    }

    expect(errors).toEqual([])
  },
)

test("Settings → Advanced messages: titled by card, channels by name, Insert menu, evidence checklist", async ({
  page,
}) => {
  const errors = collectErrors(page)
  const draft = await seed()
  // An AI-phrased message, to show its evidence.
  const responses = objectAt(draft.spec.responses, "spec.responses")
  const tell = objectAt(responses.tell, "responses.tell")

  await saveDraft(GRAPH, draft, {
    spec: {
      ...draft.spec,
      responses: {
        ...responses,
        tell: {
          ...tell,
          mode: "LLM_PHRASED",
          evidence: ["ctx.account_id"],
          fallback: objectAt(tell.text, "responses.tell.text"),
        },
      },
    },
  })
  await page.goto(`/graphs/${GRAPH}/draft/settings`)
  await openAdvanced(page, "Responses")
  const card = page.getByTestId("response-ask_issue_prompt")

  await expect(card.getByTestId("response-ask_issue_prompt-title")).toHaveText(
    "What ‘Which problem?’ asks",
  )
  await expect(page.getByTestId("response-ask_issue_answers-title")).toHaveText(
    "Answer buttons of ‘Which problem?’",
  )
  // No `default` channel key, no filter names: the Insert menu instead.
  await expect(page.getByTestId("advanced-responses")).not.toContainText("Filters:")
  await expect(
    page.getByTestId("advanced-responses").getByText("default", { exact: true }),
  ).toHaveCount(0)
  await expect(page.getByTestId("settings-channel-name")).toHaveCount(0)
  await expect(card.getByTestId("insert-detail-open")).toBeVisible()
  await expect(page.getByTestId("response-tell").getByTestId("detail-chip").first()).toHaveText(
    "Account ID",
  )
  // Evidence: a checklist of saved details.
  const evidence = page.getByTestId("response-tell-evidence")

  await expect(evidence.getByRole("checkbox", { name: "Account ID", exact: true })).toBeChecked()
  await expect(evidence.getByRole("checkbox", { name: "Ask issue", exact: true })).not.toBeChecked()
  await shot(page, "conversation-07-advanced-messages")
  expect(errors).toEqual([])
})
