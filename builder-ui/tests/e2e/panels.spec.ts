/**
 * Node panels in plain words, against the throwaway backend. Builds the core of a restart
 * workflow with names and choices only — no ids, no codes, no `ctx.` paths, no CEL:
 *
 * 1. a question with two answers, each routed to its own next step (its own exit);
 * 2. "What is your account ID?" asked with its preset (3 tries, personal data, a retry message);
 * 3. the account lookup with "not found" offered as a row of its own, then routed;
 * 4. the restart with automatic duplicate prevention; its updates linked by the system;
 * 5. a wait whose source comes from the restart, with no key;
 * 6. a hand-over in business words; validation clean; saved document checked.
 *
 * It counts the author's actions for the question with two routed answers and keeps them few.
 *
 * The flow canvas opens the panel in its side column, and its test hook opens a node.
 */
import { expect, test, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { objectAt, objectMapAt, readJsonBody } from "../unit/support/json"
import { API, discardDraft, getDraft, parseDraftOut, saveDraft } from "./support/backend"
import { openNode } from "./support/canvasHook"
import { pickOption, selectedValue } from "./support/select"

const GRAPH = "e2e_panels"

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

/**
 * Node panels in plain words, against the throwaway backend. Builds the core of a restart
 * workflow with names and choices only — no ids, no codes, no `ctx.` paths, no CEL:
 *
 * 1. a question with two answers, each routed to its own next step (its own exit);
 * 2. "What is your account ID?" asked with its preset (3 tries, personal data, a retry message);
 * 3. the account lookup with "not found" offered as a row of its own, then routed;
 * 4. the restart with automatic duplicate prevention; its updates linked by the system;
 * 5. a wait whose source comes from the restart, with no key;
 * 6. a hand-over in business words; validation clean; saved document checked.
 *
 * It counts the author's actions for the question with two routed answers and keeps them few.
 *
 * The flow canvas opens the panel in its side column, and its test hook opens a node.
 */
async function seed(): Promise<void> {
  await discardDraft(GRAPH)
  const created = await fetch(`${API}/drafts`, {
    method: "POST",
    headers: { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" },
    body: JSON.stringify({ graph_id: GRAPH, kind: "ROOT" }),
  })

  if (!created.ok) throw new Error(`create draft: HTTP ${created.status}`)

  const draft = parseDraftOut(await readJsonBody(created))
  const spec = draft.spec

  await saveDraft(GRAPH, draft, {
    spec: {
      ...spec,
      graph: {
        ...objectAt(spec.graph, "spec.graph"),
        title: "Restart an instance (panels)",
        connectors: ["gpucloud"],
      },
      entry: "ask_issue",
      nodes: { ask_issue: { type: "CHOOSE" }, done: { type: "COMPLETE", outcome: "DONE" } },
      responses: {},
    },
  })
}

test.beforeEach(seed)
test.afterAll(() => discardDraft(GRAPH))

test(`build a restart workflow with names only: answers routed, reasons offered, duplicates and waits automatic`, async ({
  page,
}) => {
  test.setTimeout(240_000)
  const errors = collectErrors(page)
  let actions = 0
  /** One action of the author (a click, a choice, a typed text). */
  const act = async (step: () => Promise<unknown>) => {
    actions++
    await step()
  }
  /** "＋ new step here…" from a target picker: the kind and a name, nothing else. */
  const newStep = async (picker: string, kind: string, name: string) => {
    // The step made is opened (one gesture); come back to the step being edited afterwards.
    const source = (await page.getByTestId("node-panel").getAttribute("data-node-id")) ?? ""

    await act(() => pickOption(page.getByTestId(picker), { label: "＋ new step of another kind…" }))
    await act(() => pickOption(page.getByTestId(`${picker}-new-type`), kind))
    await act(() => page.getByTestId(`${picker}-new-id`).fill(name))
    await act(() => page.getByTestId(`${picker}-new-create`).click())
    await openNode(page, source)
  }

  /** An action picked by what it does: searched by its title, then chosen. */
  const pickAction = async (testId: string, words: string) => {
    await page.getByTestId(testId).click()
    await page.getByTestId(testId).fill(words)
    await expect(page.getByTestId(`${testId}-option`)).toHaveCount(1)
    await page.getByTestId(testId).press("Enter")
  }

  await page.goto(`/graphs/${GRAPH}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText("2 steps")

  // 1. The question: the message is the field; answers are labels; each answer has its own way.
  await act(() => openNode(page, "ask_issue"))
  const panel = page.getByTestId("node-panel")

  await expect(panel).not.toContainText("CHOOSE settings")
  await expect(panel).not.toContainText("Timeout")
  await act(() =>
    page.getByTestId("field-prompt-editor-text").fill("Is it a GPU error, or a slow job?"),
  )
  await act(() => page.getByTestId("answer-0-label").fill("GPU error"))
  await page.getByTestId("answer-0-label").press("Enter")
  await act(() => page.getByTestId("answer-add").click())
  await act(() => page.getByTestId("answer-1-label").fill("Slow job"))
  await page.getByTestId("answer-1-label").press("Enter")
  await expect(page.getByTestId("answer-exit-gpu_error")).toContainText(
    "If they choose “GPU error”",
  )
  await newStep("answer-exit-gpu_error-target", "COLLECT", "Ask identifier")
  await newStep("answer-exit-slow_job-target", "RESPOND", "Tell slow job")
  const questionActions = actions

  await expect(selectedValue(page.getByTestId("answer-exit-gpu_error-target"))).toHaveValue(
    "ask_identifier",
  )
  await expect(selectedValue(page.getByTestId("answer-exit-slow_job-target"))).toHaveValue(
    "tell_slow_job",
  )
  // The panel never shows a value, a code or a ctx path for the answers.
  await expect(panel).not.toContainText("gpu_error")
  await expect(panel).not.toContainText("ctx.")

  // 2. The account ID: a preset, 3 tries by default, a message for wrong answers.
  await act(() => openNode(page, "ask_identifier"))
  await act(() => page.getByTestId("field-prompt-editor-text").fill("What is your account ID?"))
  await act(() => pickOption(page.getByTestId("collect-preset"), "record_id"))
  await expect(page.getByTestId("collect-preset-note")).toContainText("Saved as personal data")
  await expect(page.getByTestId("collect-tries-input")).toHaveValue("3")
  await expect(panel).not.toContainText("Pattern (regex)")
  await act(() =>
    page
      .getByTestId("collect-retry-message-editor-text")
      .fill("That does not look like an account ID. Please try again."),
  )
  await expect(page.getByTestId("exit-row-exhausted")).toContainText("After 3 tries")
  await newStep("edge-next-target-0", "FETCH", "Find account")
  await newStep("edge-exhausted-target-0", "HANDOFF", "Hand to a person")

  // 3. The account lookup: the tool, inputs filled in by themselves, the reasons offered.
  await act(() => openNode(page, "find_account"))
  await act(() => pickAction("field-calls.lookup.tool", "find an account"))
  await expect(page.getByTestId("field-calls.lookup.input-chip-identifier")).toContainText(
    "Ask identifier (automatic)",
  )
  // "Not found" is its own row, in the catalog's words; this tool declares no other refusal.
  const notFound = page.getByTestId("exit-row-business_error.NOT_FOUND")

  await expect(notFound).toContainText("Akasha Compute has no record of this")
  await expect(page.getByTestId("exit-reasons")).toHaveCount(0)
  await expect(page.getByTestId("lookup-lookup-saved")).toContainText("Find account")
  await newStep("edge-business_error.NOT_FOUND-target-0", "RESPOND", "Not a customer")
  await expect(
    selectedValue(page.getByTestId("edge-business_error.NOT_FOUND-target-0")),
  ).toHaveValue("not_a_customer")
  await newStep("edge-next-target-0", "ACT", "Restart it")
  await act(() => pickOption(page.getByTestId("edge-error-target-0"), "hand_to_a_person"))

  // 4. The restart: inputs, automatic duplicate prevention, updates linked by the system.
  await act(() => openNode(page, "restart_it"))
  await act(() => pickAction("field-tool", "restart an instance"))
  await expect(page.getByTestId("field-input-chip-account_id")).toContainText("(automatic)")
  await act(() => page.getByTestId("field-input-value-reason").fill("Restart asked for in chat"))
  await act(() => page.getByTestId("field-input-value-instance_id").fill("gpu-nil-01"))
  await expect(page.getByTestId("field-idempotency_key-summary")).toContainText("Automatic")
  await expect(page.getByTestId("field-idempotency_key-summary")).toContainText(
    "Account ID + Instance ID",
  )
  await expect(page.getByTestId("action-updates")).toContainText(
    "Restart updates from the data centre are linked automatically",
  )
  await expect(panel).not.toContainText("Which reference in the result")
  await newStep("edge-confirmed-target-0", "WAIT_EVENT", "Wait for update")
  await act(() => pickOption(page.getByTestId("edge-failed-target-0"), "hand_to_a_person"))
  await act(() => pickOption(page.getByTestId("edge-unknown-target-0"), "hand_to_a_person"))

  // 5. The wait: what it waits for comes from the restart; only a time limit to give, no key.
  await act(() => openNode(page, "wait_for_update"))
  await expect(selectedValue(page.getByTestId("field-source"))).toHaveValue("instance_operation")
  await expect(page.getByTestId("wait-linked")).toContainText("Restart it")
  await expect(panel).not.toContainText("Which request")
  await expect(panel).not.toContainText("Correlation key")
  await act(() => page.getByTestId("field-timeout").fill("3"))
  await act(() => pickOption(page.getByTestId("field-timeout-unit"), "d"))
  await act(() => pickOption(page.getByTestId("edge-next-target-0"), "done"))
  await act(() => pickOption(page.getByTestId("edge-timeout-target-0"), "hand_to_a_person"))

  // 6. The hand-over in business words; the replies; then everything validates.
  await act(() => openNode(page, "hand_to_a_person"))
  await act(() => pickOption(page.getByTestId("field-queue"), "support_desk"))
  await act(() => page.getByTestId("field-reason_codes-add").fill("No valid ID after 3 tries"))
  await page.getByTestId("field-reason_codes-add").press("Enter")
  await expect(page.getByTestId("field-reason_codes-tag")).toHaveText(["No valid ID after 3 tries"])
  await expect(page.getByTestId("field-summary-editor-text")).toContainText(
    "The customer needs help from a person",
  )
  await act(() => pickOption(page.getByTestId("edge-release-target-0"), "done"))
  await act(() => pickOption(page.getByTestId("edge-sla_breach-target-0"), "done"))

  for (const [step, text] of [
    ["tell_slow_job", "We are sorry the job is slow. An engineer will look into it."],
    ["not_a_customer", "We have no account with this ID."],
  ] as const) {
    await act(() => openNode(page, step))
    await act(() => page.getByTestId("field-message-editor-text").fill(text))
    await act(() => pickOption(page.getByTestId("edge-next-target-0"), "done"))
  }

  await page.getByRole("button", { name: "Run validation" }).click()
  await expect(page.getByTestId("validation")).toContainText("✓ Ready")
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")

  const saved = (await getDraft(GRAPH)).spec
  const nodes = objectMapAt(saved.nodes, "spec.nodes")
  const context = objectMapAt(saved.context, "spec.context")

  // The answers: values generated, labels in a template, each routed by its own exit.
  expect(nodes.ask_issue).toMatchObject({
    choices: ["gpu_error", "slow_job"],
    save_as: "ctx.ask_issue",
    edges: { "choice.gpu_error": "ask_identifier", "choice.slow_job": "tell_slow_job" },
  })
  expect(Object.values(nodes).filter((n) => n.type === "BRANCH")).toEqual([])
  expect(context.ask_issue).toMatchObject({
    type: "enum[gpu_error, slow_job]",
    source: "CUSTOMER",
  })
  // The account ID: the preset, 3 tries, personal data, one retry message.
  expect(nodes.ask_identifier).toMatchObject({
    max_attempts: 3,
    save_as: "ctx.ask_identifier",
  })
  expect(
    objectAt(defined(nodes.ask_identifier, "node ask_identifier").slot, "ask_identifier.slot")
      .pattern,
  ).toBe("\\b([A-Za-z]+(?:-[A-Za-z]+)*-\\d{2,})\\b")
  expect(context.ask_identifier).toMatchObject({ source: "CUSTOMER", pii: true })
  expect(defined(nodes.ask_identifier, "node ask_identifier").retry_prompts).toEqual({
    "2": "ask_identifier_retry_prompts",
    "3": "ask_identifier_retry_prompts",
  })
  // The lookup: inputs, the routed reason.
  const call = defined(
    objectMapAt(defined(nodes.find_account, "node find_account").calls, "find_account.calls")
      .lookup,
    "lookup call of find_account",
  )

  expect(call).toMatchObject({ tool: "accounts.find", save_as: "ctx.find_account" })
  expect(call.input).toEqual({ identifier: "ctx.ask_identifier" })
  expect(
    objectAt(defined(nodes.find_account, "node find_account").edges, "find_account.edges")[
      "business_error.NOT_FOUND"
    ],
  ).toBe("not_a_customer")
  // The restart: automatic key from the tool's identity inputs (account, instance) and the traversal; no
  // status link written (the connector declares it).
  expect(defined(nodes.restart_it, "node restart_it").idempotency_key).toBe(
    "'restart_it:' + ctx.find_account.account_id + ':' + 'gpu-nil-01' + ':' + traversal.id",
  )
  expect(defined(nodes.restart_it, "node restart_it").correlate ?? null).toBeNull()
  expect(context.restart_it).toMatchObject({
    type: "gpucloud.InstanceOperation",
    source: "ENTERPRISE",
  })
  // The wait: its source from the restart, no key; the update is typed.
  expect(nodes.wait_for_update).toMatchObject({
    source: "instance_operation",
    timeout: "3d",
    save_as: "ctx.wait_for_update",
  })
  // The builder wrote the key: the operation the restart returned.
  expect(defined(nodes.wait_for_update, "node wait_for_update").key).toBe(
    "ctx.restart_it.operation_id",
  )
  expect(context.wait_for_update).toMatchObject({ type: "gpucloud.InstanceOperationEvent" })
  // The hand-over: a plain reason became a code; the note was written for the author.
  expect(nodes.hand_to_a_person).toMatchObject({
    queue: "support_desk",
    reason_codes: "['NO_VALID_ID_AFTER_3_TRIES']",
    summary: "hand_to_a_person_summary",
  })

  // One question with two answers going to two places stays a handful of actions.
  console.info(
    `actions: one question with two routed answers = ${questionActions}; whole build = ${actions}`,
  )
  expect(questionActions).toBeLessThan(27)
  expect(errors).toEqual([])
})
