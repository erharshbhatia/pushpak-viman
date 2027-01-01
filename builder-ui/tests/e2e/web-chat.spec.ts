/**
 * Live web chat and Conversations on a real backend, end to end: chat as a demo customer, save
 * it, open its view-only link, find the chat in Conversations by text and by status, save again,
 * rename, delete, and the link is gone. Runs without a model: an unreadable message brings the
 * menu, and everything after that is a tap. Needs the throwaway backend (scripts/dev-backend.sh).
 */
import { expect, test, type Page } from "@playwright/test"

import { pickOption } from "./support/select"

// Two tabs on one screen size: the smallest the console is made for.
test.use({ viewport: { width: 1280, height: 800 } })

const SHOTS = process.env.E2E_SHOTS
/** A word of this run's own, so the search finds this chat only. */
const WORD = `zq${Date.now().toString(36)}`
const NAME = `E2E ${WORD}`

async function shot(page: Page, name: string): Promise<void> {
  if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` })
}

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

/** Nothing is wider than the window: the page never scrolls sideways. */
async function expectNoSidewaysScroll(page: Page): Promise<void> {
  const over = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  )

  expect(over).toBeLessThanOrEqual(0)
}

test("chat, save, share, find, rename and delete", async ({ page, context }) => {
  const errors = collectErrors(page)

  // Chat: a demo customer by name; the key the chat runs under never shows in the address.
  await page.goto("/live-chat")
  await page.getByTestId("shell-live-chat").click()
  await page.getByRole("link", { name: "Start chat" }).first().click()
  await pickOption(page.getByLabel("Customer"), { label: /^Nilgiri Vision Labs/ })
  await shot(page, "web-chat-who")
  await page.getByRole("button", { name: "Start chat" }).click()
  const messages = page.getByTestId("web-chat-messages")

  await expect(page.getByText("Chatting as Nilgiri Vision Labs")).toBeVisible()
  await expect(messages.getByTestId("chat-out").first()).toBeVisible()
  await expect(page.getByLabel("Message")).toBeFocused()
  await page.keyboard.type(`hello ${WORD}`)
  await page.keyboard.press("Enter")
  await expect(page.getByTestId("typing")).toBeVisible()
  const emergency = messages.getByRole("button", { name: "Data-hall emergency" }).last()

  await emergency.click()
  await expect(messages.getByText("Which hall and rack is it?")).toBeVisible()
  await expect(emergency).toBeDisabled()
  await expect(page.getByTestId("typing")).toHaveCount(0)
  await page.getByRole("button", { name: "Trace" }).click()
  await expect(page.getByTestId("trace-plain").first()).toContainText("An emergency: started")
  await expectNoSidewaysScroll(page)
  await shot(page, "web-chat-trace")

  // Download: a text file whose name says nothing about the customer.
  const [file] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Download" }).click(),
  ])

  expect(file.suggestedFilename()).toMatch(/^chat-\d{4}-\d{2}-\d{2}-[0-9a-f]{8}\.txt$/)

  // Save: a name, and a link that says where it opens.
  await page.getByRole("button", { name: "Save & share" }).click()
  const dialog = page.getByRole("dialog")

  await expect(dialog).toContainText("only on this computer")
  await dialog.getByLabel("Name").fill(NAME)
  await dialog.getByRole("button", { name: "Save", exact: true }).click()
  const link = await dialog.getByTestId("share-link").inputValue()

  expect(link).toMatch(/\/s\/[\w-]+$/)
  await shot(page, "web-chat-saved-dialog")
  await page.keyboard.press("Escape")

  // The link: the words, no console around them and no trace.
  const shared = await context.newPage()

  await shared.goto(link)
  await expect(shared.getByRole("heading", { name: NAME })).toBeVisible()
  const before = await shared
    .getByTestId("transcript")
    .getByTestId(/^chat-(in|out)$/)
    .count()

  await expect(shared.getByTestId("transcript")).toContainText(WORD)
  await expect(shared.getByTestId("trace-row")).toHaveCount(0)
  await expect(shared.getByRole("navigation")).toHaveCount(0)
  await shot(shared, "web-chat-shared")

  // The chat goes on; saving again moves the same link on.
  await page.getByLabel("Message").fill("rack 4")
  await page.getByLabel("Send").click()
  await expect(messages.getByTestId("chat-in").last()).toContainText("rack 4")
  await expect(messages.getByTestId("chat-pending")).toHaveCount(0)
  await shared.reload()
  await expect(shared.getByTestId("transcript").getByTestId(/^chat-(in|out)$/)).toHaveCount(before)
  await page.getByRole("button", { name: /Save again/ }).click()
  await expect(dialog.getByTestId("save-state")).toContainText("Save again to include")
  await dialog.getByRole("button", { name: "Save again" }).click()
  await expect(dialog.getByTestId("save-state")).not.toContainText("Save again to include")
  expect(await dialog.getByTestId("share-link").inputValue()).toBe(link)
  await shared.reload()
  await expect(shared.getByTestId("transcript")).toContainText("rack 4")

  // Conversations: found by what was typed, and by status.
  await page.keyboard.press("Escape")
  await page.getByTestId("shell-conversations").click()
  await page.getByLabel("Search conversations").fill(WORD)
  await expect(page).toHaveURL(new RegExp(`\\?q=${WORD}$`))
  await expect(page.getByTestId("conversation-row")).toHaveCount(1)
  await expect(page.getByTestId("conversation-row")).toContainText("••••0001")
  await pickOption(page.getByLabel("Status", { exact: true }), { label: "Closed" })
  await expect(page.getByText("No chat matches")).toBeVisible()
  await page.goBack()
  await expect(page.getByTestId("conversation-row")).toHaveCount(1)
  await expectNoSidewaysScroll(page)
  await shot(page, "conversations")
  await page.getByRole("link", { name: "Open the chat with ••••0001" }).click()
  await expect(page.getByTestId("transcript")).toContainText(WORD)
  await expect(page.getByTestId("chat-run")).toContainText("version 1")
  await expect(page.getByTestId("trace-row").first()).toBeVisible()
  await expectNoSidewaysScroll(page)
  await shot(page, "conversation")
  expect(page.url()).not.toContain("5550100001")

  // The saved chat, by keyboard: rename it, delete it, and its link is gone.
  await page.getByRole("link", { name: NAME }).click()
  await expect(page.getByRole("heading", { name: NAME })).toBeVisible()
  await shot(page, "web-chat-saved")
  await page.getByRole("link", { name: "Back to Live web chat" }).click()
  await page.getByRole("button", { name: `Rename ${NAME}` }).press("Enter")
  await page.getByRole("dialog").getByLabel("Name").fill(`${NAME} renamed`)
  await page.keyboard.press("Enter")
  await expect(page.getByRole("link", { name: `${NAME} renamed` })).toBeVisible()
  await expect(page.getByRole("dialog")).toHaveCount(0)
  await expectNoSidewaysScroll(page)
  await shot(page, "web-chats")
  await shared.reload()
  await expect(shared.getByRole("heading", { name: `${NAME} renamed` })).toBeVisible()
  await page.getByRole("button", { name: `Delete ${NAME} renamed` }).press("Enter")
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete" }).click()
  await expect(page.getByRole("link", { name: `${NAME} renamed` })).toHaveCount(0)
  await shared.reload()
  await expect(shared.getByText("This link is not active")).toBeVisible()
  await shot(shared, "web-chat-link-gone")

  // The conversation itself is kept.
  await page.goto(`/conversations?q=${WORD}`)
  await expect(page.getByTestId("conversation-row")).toHaveCount(1)
  expect(errors).toEqual([])
})

test("starting again closes the chat before, and Conversations finds it as closed", async ({
  page,
}) => {
  const errors = collectErrors(page)
  const word = `${WORD}b`

  await page.goto("/live-chat/new")
  await pickOption(page.getByLabel("Customer"), { label: /^Sundar Robotics/ })
  await page.getByRole("button", { name: "Start chat" }).click()
  const messages = page.getByTestId("web-chat-messages")

  await page.getByLabel("Message").fill(word)
  await page.getByLabel("Message").press("Enter")
  await expect(messages.getByRole("group", { name: "Choices" })).toBeVisible()
  await page.getByRole("button", { name: "Start again" }).click()
  await expect(messages).not.toContainText(word)
  await expect(messages.getByTestId("chat-out").first()).toBeVisible()

  await page.goto("/conversations")
  await pickOption(page.getByLabel("Status", { exact: true }), { label: "Closed" })
  await expect(page).toHaveURL(/status=closed/)
  await page.getByLabel("Search conversations").fill(word)
  await expect(page.getByTestId("conversation-row")).toHaveCount(1)
  await expect(page.getByTestId("conversation-row")).toContainText("Closed")
  await pickOption(page.getByLabel("Last activity"), { label: "Today" })
  await expect(page.getByTestId("conversation-row")).toHaveCount(1)
  // By the contact's last digits; a whole number is searched but stays out of the address.
  await page.getByLabel("Search conversations").fill("5550100002")
  await expect(page.getByTestId("conversation-row").first()).toContainText("••••0002")
  await expect(page).toHaveURL(/\?status=closed&when=today$/)
  expect(errors).toEqual([])
})

test("a link that never was says it is not active", async ({ page }) => {
  await page.goto("/s/not-a-token")
  await expect(page.getByText("This link is not active")).toBeVisible()
  await expect(page.getByRole("navigation")).toHaveCount(0)
})
