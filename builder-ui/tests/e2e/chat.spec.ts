/**
 * Chat buttons: a live workflow leads to a chat with the live workflows (no turn is
 * sent: that needs a model), every version to a test chat (the test chat itself is preview.spec.ts).
 * Needs the throwaway backend (scripts/dev-backend.sh).
 */
import { expect, test, type Page } from "@playwright/test"

import { graphs, type GraphRow } from "./support/backend"
import { graphTitle } from "./support/builder-readers"

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

interface ActiveRoot extends GraphRow {
  active: number
  title: string
}

/** The first active root graph (by id, the catalog's order) and its title (the menu label). */
async function activeRoot(): Promise<ActiveRoot> {
  const root = (await graphs())
    .filter((g) => g.kind === "ROOT" && g.active !== null)
    .toSorted((a, b) => (a.graph_id < b.graph_id ? -1 : 1))[0]

  if (!root || root.active === null) throw new Error("no active root graph on the backend")

  return { ...root, active: root.active, title: await graphTitle(root.graph_id) }
}

test("Live → a live workflow opens the chat with the live workflows, and Test chat opens on a test chat", async ({
  page,
}) => {
  const errors = collectErrors(page)
  const root = await activeRoot()

  // Live: the workflow is live by name, with how customers start it,
  // a test chat and "As a customer today"; routing codes sit under "For developers".
  await page.goto("/")
  await page.getByTestId("shell-live").click()
  await expect(page).toHaveURL(/\/live$/)
  const row = page.getByTestId(`live-root-${root.graph_id}`)

  await expect(row).toContainText(`Live · version ${root.active}`)
  await expect(row).toContainText(root.title)
  await expect(row).not.toContainText(root.graph_id)
  await expect(page.getByTestId("live-menu")).toContainText(root.title)
  await page.getByTestId("live-developers").locator("summary").click()
  await expect(page.getByTestId("live-routes")).toContainText(`${root.graph_id}@${root.active}`)
  await expect(row.getByRole("link", { name: "Test chat", exact: true })).toHaveAttribute(
    "href",
    /target=version.*go=1/,
  )
  await row.getByRole("link", { name: "As a customer today" }).click()
  await expect(page).toHaveURL(/\/chat\?target=orchestrator$/)
  await expect(page.getByTestId("live-chat")).toBeVisible()

  await expect(page.getByTestId("live-chat")).toContainText("Actions are real")

  await page.goto("/chat")
  await expect(page.getByLabel("Chat target")).toBeEnabled()
  await expect(page.getByTestId("preview-setup")).toBeVisible()
  expect(errors).toEqual([])
})

test("the detail and version pages offer a preview for every version, and the live chat for the active one", async ({
  page,
}) => {
  const errors = collectErrors(page)
  const root = await activeRoot()
  const subgraph = (await graphs()).find((g) => g.kind === "SUBGRAPH")

  if (!subgraph) throw new Error("no subgraph on the backend")

  await page.goto(`/graphs/${root.graph_id}`)
  await page.getByRole("link", { name: "Chat as a customer would today" }).first().click()
  await expect(page).toHaveURL(/\/chat\?target=orchestrator$/)

  await page.goto(`/graphs/${root.graph_id}/v/${root.active}`)
  const facts = page.getByTestId("version-facts").getByTestId("chat-with")

  await expect(
    facts.getByRole("link", { name: "Try this version in a test chat" }),
  ).toHaveAttribute(
    "href",
    `/chat?target=version&graph=${root.graph_id}&version=${root.active}&go=1`,
  )
  await expect(facts.getByRole("link", { name: "Chat as a customer would today" })).toBeVisible()

  const version = Math.min(...subgraph.versions.map((v) => v.version))

  await page.goto(`/graphs/${subgraph.graph_id}/v/${version}`)
  await expect(
    page
      .getByTestId("version-facts")
      .getByRole("link", { name: "Try this version in a test chat" }),
  ).toHaveAttribute(
    "href",
    `/chat?target=version&graph=${subgraph.graph_id}&version=${version}&go=1`,
  )
  expect(errors).toEqual([])
})
