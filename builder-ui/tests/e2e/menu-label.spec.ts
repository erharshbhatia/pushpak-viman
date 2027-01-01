/**
 * The main-menu label lives in the graph spec (`intents[].menu_label`), so customers
 * see it. Against the throwaway backend (scripts/dev-backend.sh; E2E_ENGINE_API names it):
 *
 * 1. A draft saved by an earlier build, with its label in `layout.menu_labels`, opens with the
 *    label moved
 *    into the spec (unsaved changes); the save stores it there and drops the layout key.
 * 2. A label typed in Settings is stored as typed, in English and Hindi; one longer than 20
 *    characters is flagged in Settings and by the server (V035).
 * 3. A test chat of the draft answers "menu" with the label, and the tap starts the workflow.
 *
 * The preview needs RE_BUILDER__PREVIEW_WORLDS; the turns are Layer 1 (no model call).
 */
import { expect, test, type Page } from "@playwright/test"

import { type JsonObject } from "@/shared/lib/json"

import { objectAt, objectsAt, readJsonBody } from "../unit/support/json"
import { API, discardDraft, freshDraft, getDraft, saveDraft } from "./support/backend"
import { previewIdsAt } from "./support/builder-readers"
import { pickOption } from "./support/select"

const GRAPH = "emergency"
const BUTTON = "menu.emergency"
const OLD_LABEL = "Sparks or smoke"
const LABEL = "Report a Hall Emergency"
const HINDI = "डेटा हॉल में आपात स्थिति"
const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }

async function endAllPreviews(): Promise<void> {
  const response = await fetch(`${API}/previews`)

  if (!response.ok) throw new Error(`list previews: HTTP ${response.status}`)

  for (const previewId of previewIdsAt(await readJsonBody(response)))
    await fetch(`${API}/previews/${previewId}`, {
      method: "DELETE",
      headers: { "X-Builder-Client": "e2e" },
    })
}

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

function firstIntent(spec: JsonObject): JsonObject {
  const intent = objectsAt(spec.intents, "spec.intents")[0]

  if (!intent) throw new Error("the spec has no intent")

  return intent
}

test.beforeEach(endAllPreviews)
test.afterEach(endAllPreviews)
test.afterAll(async () => {
  await discardDraft(GRAPH)
})

test("an older layout label moves into the spec on open and is stored there on save", async ({
  page,
}) => {
  const errors = collectErrors(page)
  const created = await freshDraft(GRAPH)

  expect(firstIntent(created.spec).buttons).toEqual([BUTTON])
  await saveDraft(GRAPH, created, {
    layout: { ...created.layout, menu_labels: { [BUTTON]: OLD_LABEL } },
  })

  await page.goto(`/graphs/${GRAPH}/draft/settings`)
  await expect(page.getByLabel("menu label", { exact: true })).toHaveValue(OLD_LABEL)
  await expect(page.getByTestId("dirty-state")).toContainText("Unsaved changes")
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")

  const stored = await getDraft(GRAPH)

  expect(firstIntent(stored.spec)).toMatchObject({
    buttons: [BUTTON],
    menu_label: { en: OLD_LABEL },
  })
  expect(stored.layout ?? {}).not.toHaveProperty("menu_labels")
  expect(errors).toEqual([])
})

test("the typed label is stored per language, flagged when WhatsApp would cut it, and the test chat menu shows it", async ({
  page,
}) => {
  test.setTimeout(120_000)
  const errors = collectErrors(page)

  await freshDraft(GRAPH)

  await page.goto(`/graphs/${GRAPH}/draft/settings`)
  const field = page.getByLabel("menu label", { exact: true })

  await field.fill(LABEL)
  await expect(page.getByTestId("menu-label-long")).toContainText(
    "customers there see “Report a Hall Emerg…”",
  )
  await pickOption(page.getByTestId("menu-label-add-language"), "hi")
  await page.getByLabel("menu label hi").fill(HINDI)
  await page.getByTestId("settings-save").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")

  const stored = await getDraft(GRAPH)

  expect(firstIntent(stored.spec)).toMatchObject({
    buttons: ["menu.report_a_hall_emergency"],
    menu_label: { en: LABEL, hi: HINDI },
  })

  // The server says the same (V035, a warning: the draft still validates).
  const response = await fetch(`${API}/drafts/${GRAPH}/validate`, {
    method: "POST",
    headers: WRITE,
    body: "{}",
  })
  const validation = objectAt(await readJsonBody(response), "validation")

  expect(validation.valid).toBe(true)
  expect(
    objectsAt(validation.diagnostics, "validation.diagnostics").map((d) => [d.code, d.yaml_path]),
  ).toContainEqual(["V035", "intents[0].menu_label.en"])

  // A test chat of the draft: "menu" lists the label as typed; the tap starts the workflow.
  await page.goto(`/chat?target=draft&graph=${GRAPH}`)
  await pickOption(page.getByLabel("Customer opens with"), "")
  await page.getByRole("button", { name: "Start the test chat" }).click()
  await expect(page.getByTestId("chat-out").first()).toBeVisible()
  await page.getByRole("button", { name: "Send “menu”" }).click()
  const choice = page.getByTestId("chat-out").getByRole("button", { name: LABEL })

  await expect(choice.last()).toBeVisible()
  await expect(
    page.getByTestId("chat-out").getByRole("button", { name: "Data-hall emergency" }),
  ).toHaveCount(0)
  await choice.last().click()
  await expect(page.getByTestId("chat-in").last()).toContainText(LABEL)
  const started = page
    .getByTestId("trace-details")
    .filter({ hasText: `${GRAPH}@draft:${stored.revision}` })

  await expect(started.first()).toBeAttached()
  expect(errors).toEqual([])
})
