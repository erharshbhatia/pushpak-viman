/**
 * A test chat's run on the canvas: the run beside the chat, what a step received and
 * produced, and the full canvas opened on the same run.
 *
 * One chat with restart_instance@1, by buttons and mock events only, through a failed restart and a
 * retry (so steps are visited twice), then:
 * 1. beside the chat: the path lit, where the run is now, ×2 on the retried steps, a hover card with
 *    a step's input and the system it called, pinned by a click and closed by Escape;
 * 2. "Open on full canvas": the version page on the same run, at its current step, with the step
 *    strip, a replay that lights the run one step at a time, and the reused flow that found
 *    the customer opened in place, its own steps lit and carrying their cards.
 *
 * Needs the throwaway backend (scripts/dev-backend.sh) with RE_BUILDER__PREVIEW_WORLDS=
 * simulator.preview:create and GOOGLE_API_KEY (a preview needs the binding agent configured; every
 * turn here is a button or a mock event, so no model call is made), as preview.spec does.
 */
import { expect, test, type Locator, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"

import { readJsonBody } from "../unit/support/json"
import { API } from "./support/backend"
import { previewIdsAt } from "./support/builder-readers"
import { pickOption } from "./support/select"

const GRAPH = "restart_instance"

async function endAllPreviews(): Promise<void> {
  const response = await fetch(`${API}/previews`)

  if (!response.ok) throw new Error(`list previews: HTTP ${response.status}`)

  for (const previewId of previewIdsAt(await readJsonBody(response)))
    await fetch(`${API}/previews/${previewId}`, {
      method: "DELETE",
      headers: { "X-Builder-Client": "e2e" },
    })
}

/** Tap a choice of the newest reply that offers it. */
async function tap(page: Page, label: string | RegExp): Promise<void> {
  await page.getByTestId("chat-out").getByRole("button", { name: label }).last().click()
}

/** A step of the drawing inside `scope` (the quick view, or the full canvas). */
function step(scope: Locator, id: string): Locator {
  return scope.locator(`.fnode[data-step="${id}"]:not([data-host])`).first()
}

test.beforeEach(endAllPreviews)
test.afterEach(endAllPreviews)

test("a test chat on the graph: path, now, ×2, values on hover; the full canvas on the same run", async ({
  page,
}) => {
  test.setTimeout(180_000)
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  await page.goto(`/chat?target=version&graph=${GRAPH}&version=1`)
  await pickOption(page.getByLabel("Customer opens with"), "RESTART_INSTANCE")
  await page.getByRole("button", { name: "Start the test chat" }).click()
  await expect(page.getByTestId("chat-out").last()).toContainText("Are you writing about")

  // Beside the chat: the run is inside the reused flow that finds the customer.
  const quick = page.getByTestId("run-quick")

  await expect(quick).toBeVisible()
  await expect(step(quick, "find_customer")).toHaveAttribute("data-run", "inside")
  await expect(step(quick, "find_customer")).toHaveAttribute("data-run-now", "true")

  await tap(page, "Yes")
  await expect(page.getByTestId("chat-out").last()).toContainText("now?")
  await expect(step(quick, "find_customer")).toHaveAttribute("data-run", "done")
  await expect(step(quick, "confirm_restart")).toHaveAttribute("data-run", "asked")
  await expect(quick.locator(".fnode[data-run-now]")).toHaveCount(1)

  // Restart, fail, try again: the restart steps run twice.
  await tap(page, "Yes")
  await tap(page, "It is slow")
  await expect(page.getByTestId("chat-status")).toContainText("Waiting for a system update (")
  await expect(step(quick, "await_restart")).toHaveAttribute("data-run", "waiting")
  await page
    .getByTestId("simulate-waiting")
    .getByRole("button", { name: "Failed", exact: true })
    .click()
  // Trying again reads the health afresh and asks the same two questions.
  await tap(page, "Try again")
  await expect(step(quick, "confirm_restart")).toHaveAttribute("data-run-now", "true")
  await tap(page, "Yes")
  await expect(step(quick, "ask_cause")).toHaveAttribute("data-run-now", "true")
  await tap(page, "It is slow")
  await expect(page.getByTestId("chat-status")).toContainText("Waiting for a system update (")
  await expect(step(quick, "await_restart").getByTestId("run-badge")).toHaveText("… ×2")
  await expect(step(quick, "await_restart")).toHaveAttribute("data-run-now", "true")
  await expect(step(quick, "send_restart").getByTestId("run-badge")).toHaveText("✓ ×2")

  // Hover: what the step received and the system it called; a click pins it, Escape closes it.
  await quick.getByRole("button", { name: "Whole graph" }).click()
  await step(quick, "load_health").locator(".shape").hover()
  const card = page.getByTestId("run-card")

  await expect(card).toBeVisible()
  await expect(card).not.toHaveAttribute("data-pinned")
  await expect(card).toContainText("Input")
  await expect(card).toContainText("System: ")
  await expect(card).toContainText(/account/i)
  await step(quick, "load_health").locator(".shape").click()
  await expect(card).toHaveAttribute("data-pinned", "true")
  await expect(card.getByRole("button", { name: "Close" })).toBeVisible()
  await page.keyboard.press("Escape")
  await expect(card).toHaveCount(0)

  // The full canvas on the same run, at the step the run is at.
  await quick.getByTestId("run-open-canvas").click()
  await expect(page).toHaveURL(new RegExp(`/graphs/${GRAPH}/v/1\\?run=`))
  await expect(page.getByTestId("show-path")).toHaveAttribute("data-value", "run")
  const strip = page.getByTestId("path-strip")
  const at = strip.getByTestId("run-at")

  await expect(at).toHaveText(/^Step (\d+) of \1$/)
  const [, stepCount] = defined(
    /of (\d+)/.exec((await at.textContent()) ?? ""),
    "step count in the run position",
  )
  const total = Number(stepCount)

  await expect(strip.getByTestId("run-chip").first()).toHaveText("done")
  const canvas = page.getByTestId("flow-canvas")

  await expect(canvas.locator(".fnode[data-run-now]")).toHaveCount(1)
  await expect(page.getByTestId("flow-zoom")).not.toHaveText(/^([0-9]|[12][0-9])%$/)

  // Replay: back two steps lights the run up to there, and the later steps fade in the strip.
  const lit = await canvas.locator(".fnode[data-run]").count()

  await strip.getByTestId("run-prev").click()
  await strip.getByTestId("run-prev").click()
  await expect(at).toHaveText(`Step ${total - 2} of ${total}`)
  await expect(strip.locator("li.is-later")).toHaveCount(2)
  expect(await canvas.locator(".fnode[data-run]").count()).toBeLessThanOrEqual(lit)
  await strip.getByTestId("run-next").click()
  await strip.getByTestId("run-next").click()
  await expect(at).toHaveText(`Step ${total} of ${total}`)

  // The reused flow opened in place: its own steps, lit, with their own cards.
  const first = strip.locator('[data-testid="path-step"][data-node="find_customer"]')

  await first.click()
  await canvas.getByTestId("run-inside-toggle").click()
  await expect(canvas.getByTestId("inside-frame")).toBeVisible()
  const inside = canvas.locator('.fnode[data-host="find_customer"][data-step="confirm_account"]')

  await expect(inside).toHaveAttribute("data-run", "done")
  // Opening it moves the view: a step can slide out from under the pointer, so point again.
  await expect(async () => {
    await inside.locator(".shape").hover()
    await expect(card).toContainText("Went out by", { timeout: 2_000 })
  }).toPass({ timeout: 30_000 })
  await canvas.getByTestId("run-inside-toggle").click()
  await expect(canvas.getByTestId("inside-frame")).toHaveCount(0)

  expect(errors).toEqual([])
})
