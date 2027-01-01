/**
 * The Connections page (read only): the header link, a card per installed connector
 * (the business connector and the engine's built-in tools), no secret anywhere on the page, a
 * reachability probe, a "used by" link landing on the node, and the tool picker's "about this
 * connector" link. Needs the throwaway backend with the connector configured
 * (`RE_TOOLS__CONNECTORS`) and a mock it can reach.
 *
 * Start the backend with a sentinel API token (`GPUCLOUD_API_TOKEN`, and the mock's
 * `MOCK_GPUCLOUD_API_TOKEN`) and pass the same value as `E2E_SECRET_SENTINEL`: the page must
 * never show it.
 */
import { expect, test, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { listAt, objectAt, objectsAt, readJsonBody, textAt } from "../unit/support/json"
import { API, discardDraft, freshDraft } from "./support/backend"

const SENTINEL = process.env.E2E_SECRET_SENTINEL ?? "e2e-SENTINEL-4b7e"
const SYSTEM = "gpucloud"
const BUILTIN = "engine"
const GRAPH = "restart_instance"

test.afterAll(() => discardDraft(GRAPH))

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

async function assertNoSecret(page: Page): Promise<void> {
  const html = await page.content()

  expect(html).not.toContain(SENTINEL)
  expect(html).not.toMatch(/api[_-]?token\s*[:=]/i)
}

test("connections: cards, no secrets, probe, used by", async ({ page }) => {
  const errors = collectErrors(page)

  await page.goto("/")
  await page.getByTestId("shell-connections").click()
  await expect(page).toHaveURL(/\/connections$/)
  await expect(page.getByTestId("connections-config-note")).toHaveText(
    "Systems are set up by your administrator on the server; changing them here comes later.",
  )

  const system = page.getByTestId(`connection-${SYSTEM}`)
  const builtin = page.getByTestId(`connection-${BUILTIN}`)

  await expect(system).toBeVisible()
  await expect(builtin).toBeVisible()
  // Host only, a credentials boolean, never the value.
  await expect(page.getByTestId(`connection-${SYSTEM}-endpoint`)).toHaveText(
    /^https?:\/\/[^/?#@]+$/,
  )
  await expect(page.getByTestId(`connection-${SYSTEM}-credentials`)).toHaveText("Set ✓")
  await expect(page.getByTestId(`connection-${BUILTIN}-env`)).toHaveText("Built in")
  await expect(page.getByTestId(`connection-${BUILTIN}-credentials`)).toHaveText("None needed")
  await expect(system.getByRole("heading", { name: /Looks up/ })).toBeVisible()
  await expect(system.getByRole("heading", { name: /Changes/ })).toBeVisible()

  // An operation expands to its inputs and output.
  const read = system.locator('[data-testid^="op-gpucloud-"]').first()

  await read.locator(":scope > summary").click()
  // In words: what it needs and gives back, never the op class code.
  await expect(read).toContainText("Needs")
  await expect(read).toContainText("Gives back")
  await assertNoSecret(page)

  // Probe: the business connector answers (the mock), the built-in one has no health check.
  await page.getByTestId(`probe-${SYSTEM}`).click()
  await expect(page.getByTestId(`probe-${SYSTEM}-result`)).toHaveText(/^Reachable · \d+ ms$/)
  await page.getByTestId(`probe-${BUILTIN}`).click()
  await expect(page.getByTestId(`probe-${BUILTIN}-result`)).toContainText("Not supported")
  await assertNoSecret(page)

  // Used by: a stored version, focused on the node that calls the connector.
  const used = page.getByTestId(`connection-${SYSTEM}-used`)

  // Only the first few are listed at first.
  await used.getByRole("button", { name: /^Show all/ }).click()
  const node = used
    .locator(`[data-testid^="used-${SYSTEM}-v:${GRAPH}@"][data-testid*="-node-"]`)
    .first()
  const nodeId = defined(await node.getAttribute("data-node"), "calling node id")

  await node.click()
  await expect(page).toHaveURL(new RegExp(`/graphs/${GRAPH}/v/\\d+\\?focus=${nodeId}$`))
  await expect(page.getByTestId("node-panel")).toContainText(nodeId)
  expect(errors).toEqual([])
})

test("the tool picker links to its connector card", async ({ page }) => {
  const errors = collectErrors(page)

  await freshDraft(GRAPH)
  const connections = objectAt(await readJsonBody(await fetch(`${API}/connections`)), "connections")
  const system = objectsAt(connections.connectors, "connections.connectors").find(
    (c) => c.id === SYSTEM,
  )
  const draft =
    system && objectsAt(system.drafts, `${SYSTEM}.drafts`).find((d) => d.graph_id === GRAPH)
  const nodeId = draft && textAt(listAt(draft.nodes, "draft.nodes")[0], "draft.nodes[0]")

  expect(nodeId).toBeTruthy()

  await page.goto(
    `/graphs/${GRAPH}/draft?focus=${defined(nodeId, "draft node using the connector")}`,
  )
  const link = page.locator('[data-testid$="-connector"]').first()

  await expect(link).toHaveText("about this connector")
  await expect(link).toHaveAttribute("href", `/connections#connector-${SYSTEM}`)
  await expect(link).toHaveAttribute("target", "_blank")

  // The anchor scrolls to and marks the card.
  await page.goto(`/connections#connector-${SYSTEM}`)
  const card = page.getByTestId(`connection-${SYSTEM}`)

  await expect(card).toHaveClass(/selected/)
  await expect(card).toBeInViewport()
  await assertNoSecret(page)
  expect(errors).toEqual([])
})
