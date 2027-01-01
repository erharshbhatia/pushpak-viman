/**
 * Names not ids, against the throwaway backend (scripts/dev-backend.sh;
 * E2E_ENGINE_API names it):
 *
 * 1. A workflow is created by its name only; the id is generated and the canvas starts empty.
 * 2. No id field (and no graph id) shows on the normal screens: library, New, detail, the
 *    draft header and the Settings page (Advanced stays collapsed).
 * 3. A connector's tool is used without anyone typing its name: a save derives the connector, and the
 *    stored draft validates without V007.
 * 4. Channels default to all; the checklist writes a list only when one is unticked.
 * 5. Copying "emergency" keeps every message; its intents start fresh (no B002 clash).
 * 6. Renaming a saved-information slot in Settings keeps every node valid.
 */
import { expect, test, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"
import { type JsonObject, type JsonValue } from "@/shared/lib/json"

import { objectAt, objectsAt, readJsonBody, textAt } from "../unit/support/json"
import {
  API,
  discardDraft,
  freshDraft,
  getDraft,
  graphs,
  saveDraft,
  type DraftOut,
} from "./support/backend"
import { pickOption } from "./support/select"

const NAME = "Report a slow job"
const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }

interface Validation {
  valid: boolean
  diagnostics: { code: string; message: string }[]
}

/** The validator's answer: whether the draft is valid, and each diagnostic's code and message. */
function parseValidation(value: JsonValue): Validation {
  const validation = objectAt(value, "validation")

  if (typeof validation.valid !== "boolean")
    throw new TypeError(`validation.valid is not a boolean: ${JSON.stringify(validation.valid)}`)

  return {
    valid: validation.valid,
    diagnostics: objectsAt(validation.diagnostics, "validation.diagnostics").map((d, i) => ({
      code: textAt(d.code, `diagnostics[${i}].code`),
      message: textAt(d.message, `diagnostics[${i}].message`),
    })),
  }
}

async function validateDraft(graphId: string): Promise<Validation> {
  const response = await fetch(`${API}/drafts/${graphId}/validate`, {
    method: "POST",
    headers: WRITE,
    body: "{}",
  })

  if (!response.ok) throw new Error(`validate ${graphId}: ${response.status}`)

  return parseValidation(await readJsonBody(response))
}

async function getVersion(graphId: string, version: number): Promise<{ spec: JsonObject }> {
  const response = await fetch(`${API}/graphs/${graphId}/versions/${version}`)

  if (!response.ok) throw new Error(`version ${graphId}@${version}: ${response.status}`)

  return { spec: objectAt(objectAt(await readJsonBody(response), "version").spec, "version.spec") }
}

/** Drafts of graph ids generated from `name` by earlier runs (`emergency_copy`, `_2`, ...). */
async function discardGenerated(prefix: string): Promise<void> {
  for (const g of await graphs()) {
    if (g.graph_id === prefix || g.graph_id.startsWith(`${prefix}_`)) {
      if (g.versions.length === 0) await discardDraft(g.graph_id)
    }
  }
}

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

/** The graph id of the draft the page shows (`/graphs/<id>/draft…`). */
function draftIdOf(page: Page): string {
  const match = /\/graphs\/([^/]+)\/draft/.exec(new URL(page.url()).pathname)

  if (!match?.[1]) throw new Error(`not on a draft page: ${page.url()}`)

  return decodeURIComponent(match[1])
}

/** The page shows no id input, no regex, and none of these ids as text. */
async function expectNoIds(page: Page, ids: readonly string[]): Promise<void> {
  await expect(page.getByLabel(/\bid\b/i)).toHaveCount(0)
  const text = await page.locator("body").innerText()

  expect(text).not.toMatch(/Pattern \^/)

  for (const id of ids) expect(text, id).not.toContain(id)
}

async function createByName(page: Page, name: string): Promise<string> {
  await page.goto("/new")
  await page.getByTestId("new-graph-name").fill(name)
  // A customer-started workflow needs one phrase.
  await page.getByTestId("new-graph-phrases").fill("something is wrong")
  await page.getByTestId("new-graph-create").click()
  await expect(page.getByTestId("draft-status")).toContainText(name)

  return draftIdOf(page)
}

test.beforeAll(async () => {
  await discardGenerated("emergency_copy")
})

test("create a workflow by its name only; no id shows on the normal screens", async ({ page }) => {
  const errors = collectErrors(page)

  await page.goto("/new")
  await expectNoIds(page, ["restart_instance", "find_account"])
  await expect(page.getByText("ROOT", { exact: true })).toHaveCount(0)
  await expect(page.getByTestId("new-graph-starter-customers")).toBeChecked()

  const graphId = await createByName(page, NAME)

  expect(graphId).toMatch(/^report_a_slow_job(_\d+)?$/)
  const draft = await getDraft(graphId)

  expect(draft.spec.graph).toMatchObject({ id: graphId, title: NAME, kind: "ROOT" })
  expect(draft.spec.nodes).toEqual({})
  expect(draft.spec.entry).toBeUndefined()
  expect(draft.spec.intents).toEqual([
    // Only the phrase the author typed (one is required).
    // The id is generated from the name, made free of the intents other workflows already use.
    {
      id: expect.stringMatching(/^REPORT_A_SLOW_JOB(_\d+)?$/),
      description: NAME,
      examples: { en: ["something is wrong"] },
      buttons: [],
    },
  ])

  // The draft header and the crumb name it; nothing shows the generated id.
  await expect(page.getByTestId("crumb-graph")).toHaveText(NAME)
  await expectNoIds(page, [graphId])

  // An empty canvas says where the first step goes ("Start here"), and only while empty.
  const startHere = page.getByTestId("canvas-start-here")

  await expect(startHere).toBeVisible()
  await expect(startHere).toContainText("▶ Start here")
  await expect(startHere).toContainText(
    "The first step you place is where the conversation starts.",
  )
  await expect(page.getByTestId("canvas-status")).toContainText("No steps yet")

  // Settings: three blocks in words, Advanced collapsed.
  await page.goto(`/graphs/${graphId}/draft/settings`)
  await expect(page.getByTestId("settings-about")).toBeVisible()
  await expect(page.getByLabel("workflow name")).toHaveValue(NAME)
  await expect(page.getByLabel("intent name")).toHaveValue(NAME)
  await expect(page.getByTestId("settings-advanced")).not.toHaveAttribute("open", "")
  await expectNoIds(page, [graphId, "REPORT_A_SLOW_JOB"])

  // The library and the detail page name graphs by title.
  await page.goto("/")
  await expect(page.getByTestId("graph-list")).toContainText("Data-hall emergency")
  await expectNoIds(page, ["restart_instance", "find_account", "open_ticket", graphId])
  await page.goto("/graphs/restart_instance")
  await expect(page.getByTestId("graph-title")).toContainText("Restart an instance")
  await expectNoIds(page, ["restart_instance"])

  await discardDraft(graphId)
  expect(errors).toEqual([])
})

test("a connector's tool needs no typed connector: the save derives it and V007 stays quiet", async ({
  page,
}) => {
  const graphId = await createByName(page, NAME)
  const draft = await getDraft(graphId)
  const spec = {
    ...draft.spec,
    graph: { ...objectAt(draft.spec.graph, "spec.graph"), connectors: [] },
    entry: "find",
    context: {
      account: { type: "gpucloud.Account", source: "ENTERPRISE", freshness: "SLOW", pii: false },
    },
    nodes: {
      find: {
        type: "FETCH",
        calls: {
          account: {
            tool: "accounts.find",
            input: { identifier: "conversation.contact.mobile" },
            save_as: "ctx.account",
          },
        },
        edges: { next: "done", error: "done" },
      },
      done: { type: "COMPLETE", outcome: "DONE" },
    },
  }

  await saveDraft(graphId, draft, { spec })
  const before = await validateDraft(graphId)

  expect(before.diagnostics.map((d) => d.code)).toContain("V007")

  // An ordinary edit and save in the UI; nobody types "gpucloud".
  await page.goto(`/graphs/${graphId}/draft/settings`)
  await page.getByLabel("description").fill("Customer reports a slow job; we open a ticket.")
  await page.getByTestId("settings-save").click()
  await expect(page.getByTestId("settings-status")).toHaveText("Saved")
  const saved = await getDraft(graphId)

  expect(objectAt(saved.spec.graph, "spec.graph").connectors).toEqual(["gpucloud"])
  const after = await validateDraft(graphId)

  expect(after.diagnostics.filter((d) => d.code === "V007")).toEqual([])
  expect(after.diagnostics.filter((d) => d.message.includes("graph.connectors"))).toEqual([])

  // The UI's own validation agrees.
  await page.getByRole("button", { name: "Run validation" }).click()
  await expect(page.getByTestId("validation")).toBeVisible()
  await expect(page.getByTestId("validation")).not.toContainText("V007")
  await discardDraft(graphId)
})

test("channels default to all; unticking one writes a list, ticking it back clears it", async ({
  page,
}) => {
  const graphId = await createByName(page, NAME)

  await page.goto(`/graphs/${graphId}/draft/settings`)
  const channels = page.getByTestId("channels")

  await expect(channels.getByRole("checkbox")).toHaveCount(2)
  await expect(channels.getByTestId("channel-WEB")).toBeChecked()
  await expect(channels.getByTestId("channel-WHATSAPP")).toBeChecked()
  await expect(channels).toContainText("Website chat")
  await expect(channels).toContainText("WhatsApp")
  await expect(channels).not.toContainText(/cli/i)
  expect((await getDraft(graphId)).spec.requires ?? null).toBeNull()

  await channels.getByTestId("channel-WHATSAPP").uncheck()
  await expect(channels.getByTestId("channel-WEB")).toBeDisabled()
  await page.getByTestId("settings-save").click()
  await expect(page.getByTestId("settings-status")).toHaveText("Saved")
  expect((await getDraft(graphId)).spec.requires).toMatchObject({ channels: ["WEB"] })

  await page.getByTestId("channels").getByTestId("channel-WHATSAPP").check()
  await page.getByTestId("settings-save").click()
  await expect(page.getByTestId("settings-status")).toHaveText("Saved")
  expect((await getDraft(graphId)).spec.requires).toMatchObject({ channels: [] })
  await discardDraft(graphId)
})

test('copying "emergency" keeps every message and starts its intents fresh', async ({ page }) => {
  const errors = collectErrors(page)

  await page.goto("/new")
  await page.getByTestId("new-graph-name").fill("Emergency copy")
  await page.getByTestId("start-from-copy").click()
  await pickOption(page.getByTestId("start-copy-graph"), { label: "Data-hall emergency" })
  await expect(page.getByTestId("new-graph-starter-customers")).toBeDisabled()
  await page.getByTestId("new-graph-create").click()
  await expect(page.getByTestId("draft-status")).toContainText("Emergency copy")
  const graphId = draftIdOf(page)

  expect(graphId).toMatch(/^emergency_copy(_\d+)?$/)

  const live = defined(
    (await graphs()).find((g) => g.graph_id === "emergency"),
    "graph emergency",
  )
  const original = (await getVersion("emergency", live.active ?? 1)).spec
  const copy = (await getDraft(graphId)).spec

  expect(copy.responses).toEqual(original.responses)
  expect(copy.graph).toMatchObject({
    id: graphId,
    title: "Emergency copy",
    description: objectAt(original.graph, "graph").description,
  })
  expect(JSON.stringify(copy)).not.toContain(`our ${graphId} team`)
  const intents = objectsAt(copy.intents, "intents")

  expect(intents.map((i) => i.id)).not.toContain("DATA_HALL_EMERGENCY")

  for (const intent of intents) expect(intent.buttons).toEqual([])

  const result = await validateDraft(graphId)

  expect(result.diagnostics.filter((d) => d.code === "B002")).toEqual([])

  await discardDraft(graphId)
  expect(errors).toEqual([])
})

test("renaming a slot in Settings renames every reference; the nodes stay valid", async ({
  page,
}) => {
  const draft: DraftOut = await freshDraft("restart_instance")
  const before = await validateDraft("restart_instance")

  await page.goto("/graphs/restart_instance/draft/settings")
  await page.getByTestId("settings-advanced").locator("summary").first().click()
  const context = page.getByTestId("advanced-context")

  await context.locator("summary").click()
  await context.getByTestId("advanced-context-edit").click()
  const index = Object.keys(objectAt(draft.spec.context, "spec.context")).indexOf("polls")
  const slot = context.getByLabel("slot name").nth(index)

  await expect(slot).toHaveValue("polls")
  await slot.fill("status polls")
  await slot.press("Enter")
  await page.getByTestId("settings-save").click()
  await expect(page.getByTestId("settings-status")).toHaveText("Saved")

  const saved = await getDraft("restart_instance")

  expect(Object.keys(objectAt(saved.spec.context, "spec.context"))).toContain("status_polls")
  expect(JSON.stringify(saved.spec)).not.toMatch(/ctx\.polls\b/)
  expect(JSON.stringify(saved.spec)).toContain("ctx.status_polls")
  expect(saved.spec.nodes).not.toEqual(draft.spec.nodes)
  const after = await validateDraft("restart_instance")

  expect(after.valid).toBe(before.valid)
  expect(after.diagnostics.filter((d) => ["V006", "V011"].includes(d.code))).toEqual([])
  await discardDraft("restart_instance")
})
