/**
 * The finding for a loop that could run forever offers "End after 3 tries, then
 * hand to a person" with the number and the destination editable. On a throwaway graph this
 * spec makes and deletes: validation reports the loop, the fix is applied from the findings
 * list, one undo takes it back as a single step, and validation (the real engine's) clears.
 */
import { expect, test, type Page } from "@playwright/test"

import { API } from "./support/backend"
import { callDraft } from "./support/throwaway"

const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }
const GRAPH = "e2e_tries_fix"

type Json = Record<string, unknown>

const T = (text: string) => ({ mode: "TEMPLATE", text: { en: { default: text } } })

/** Asks, and on "no" says sorry and asks again: nothing ever ends that loop. */
function seedSpec(): Json {
  return {
    graph: {
      id: GRAPH,
      version: 1,
      kind: "ROOT",
      title: "Tries fix (e2e)",
      description: "throwaway",
    },
    intents: [
      {
        id: "TRIES_FIX_E2E",
        description: "Throwaway intent for the tries-fix end-to-end spec",
        examples: {
          en: [
            "tries fix e2e one",
            "tries fix e2e two",
            "tries fix e2e three",
            "tries fix e2e four",
            "tries fix e2e five",
            "tries fix e2e six",
          ],
        },
      },
    ],
    entry: "ask",
    defaults: { prompt_ttl: "24h", on_prompt_expired: "done" },
    nodes: {
      ask: {
        type: "CONFIRM",
        title: "Ask to go on",
        prompt: "q_go",
        edges: { yes: "done", no: "sorry" },
      },
      sorry: { type: "RESPOND", title: "Say sorry", message: "m_sorry", edges: { next: "ask" } },
      done: { type: "COMPLETE", title: "Done", outcome: "DONE" },
    },
    responses: { q_go: T("Shall we go on?"), m_sorry: T("Sorry about that.") },
  }
}

async function discard(): Promise<void> {
  const response = await fetch(`${API}/drafts/${GRAPH}`, { method: "DELETE", headers: WRITE })

  if (!response.ok && response.status !== 404)
    throw new Error(`DELETE draft: HTTP ${response.status}`)
}

async function seed(): Promise<void> {
  await discard()
  const created = await callDraft("POST", "/drafts", {
    graph_id: GRAPH,
    kind: "ROOT",
    from_version: null,
  })

  await callDraft(
    "PUT",
    `/drafts/${GRAPH}`,
    { spec: seedSpec(), layout: null, scenarios: [] },
    { "If-Match": `"${created.revision}"` },
  )
}

async function validate(page: Page): Promise<void> {
  await page.getByRole("button", { name: "Run validation" }).click()
  await expect(page.getByTestId("validation")).toBeVisible()
}

test.beforeAll(seed)
test.afterAll(discard)

test("a loop with no end: one click ends it after 3 tries, one undo takes it back, validation clears", async ({
  page,
}) => {
  await page.goto(`/graphs/${GRAPH}/draft`)
  const canvas = page.getByTestId("flow-canvas")

  await expect(canvas).toHaveAttribute("data-editable", "true")
  // the two steps the fix adds, by name (stage frames also count as canvas nodes)
  const added = canvas.locator(
    '.react-flow__node[data-id="count_a_try"], .react-flow__node[data-id="too_many_tries"]',
  )

  await validate(page)
  const finding = page.getByTestId("validation").locator('.plain-diagnostic[data-code="V015"]')

  await expect(finding).toBeVisible()
  const fix = page.getByTestId("tries-fix")

  await expect(fix).toBeVisible()
  // plain words: no ids or codes on the control
  await expect(fix).not.toContainText(/V0\d\d|ctx\.|_/)
  await expect(page.getByTestId("tries-fix-count")).toHaveValue("3")
  await expect(page.getByTestId("tries-fix-apply")).toHaveText("End after 3 tries")
  // the destination offers the existing ending
  await expect(page.getByTestId("tries-fix-destination")).toContainText("End: Done")

  await page.getByTestId("tries-fix-apply").click()
  await expect(page.getByTestId("tries-fix-done")).toBeVisible()
  // two steps joined the canvas: the counter and the check
  await expect(added).toHaveCount(2)

  // one undo step takes the whole fix back
  await canvas.getByTestId("flow-undo").click()
  await expect(added).toHaveCount(0)
  await expect(page.getByTestId("tries-fix")).toBeVisible()

  // apply again, then check: the engine accepts what the fix wrote
  await page.getByTestId("tries-fix-apply").click()
  await expect(added).toHaveCount(2)
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("save-draft")).toBeDisabled()
  await validate(page)
  await expect(
    page.getByTestId("validation").locator('.plain-diagnostic[data-code="V015"]'),
  ).toHaveCount(0)
  await expect(page.getByTestId("validation")).toHaveAttribute("data-valid", "true")
})
