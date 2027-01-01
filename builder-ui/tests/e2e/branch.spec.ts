/**
 * The BRANCH editor and the condition builder, against the
 * throwaway backend (scripts/dev-backend.sh; E2E_ENGINE_API names it):
 *
 * 1. build an if / else BRANCH from scratch without typing CEL;
 * 2. build a value-mode BRANCH on an enum slot and pick a target per value;
 * 3. an invalid case shows an error (a stored case the enum can't match; a typed case);
 * 4. switching modes asks for confirmation and never converts silently;
 * 5. every BRANCH of restart_instance opens in the builder (no custom expressions).
 *
 * On the flow canvas (the default); a new BRANCH comes from its palette.
 */
import { expect, test, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"
import { type JsonObject } from "@/shared/lib/json"

import { objectAt, objectMapAt, objectsAt, textAt } from "../unit/support/json"
import { discardDraft, freshDraft, getDraft, saveDraft } from "./support/backend"
import { focusNode, openNode } from "./support/canvasHook"
import { pickOption, selectedValue } from "./support/select"

const GRAPH = "restart_instance"

type Nodes = Record<string, JsonObject>

test.beforeEach(async () => {
  await freshDraft(GRAPH)
})
test.afterEach(() => discardDraft(GRAPH))

function collectErrors(page: Page): string[] {
  const errors: string[] = []

  page.on("pageerror", (error) => errors.push(error.message))

  return errors
}

async function openDraft(page: Page): Promise<void> {
  await page.goto(`/graphs/${GRAPH}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText("step")
}

/** Add a BRANCH from the flow canvas's palette and name it; returns its id. */
async function newBranch(page: Page, name: string): Promise<string> {
  const before = await branchIds(page)
  const item = page.getByTestId("flow-canvas").getByTestId("palette-BRANCH")

  await expect(item).toBeVisible()
  // Enter on a palette item adds the step in the middle of the view (as a drop would).
  await item.focus()
  await page.keyboard.press("Enter")
  let id = ""

  await expect
    .poll(async () => {
      id = (await branchIds(page)).find((b) => !before.includes(b)) ?? ""

      return id
    })
    .not.toBe("")
  await focusNode(page, id)
  await expect(page.getByTestId("editor-BRANCH")).toBeVisible()
  await page.getByTestId("node-name").fill(name)

  return id
}

async function branchIds(page: Page): Promise<string[]> {
  return page.evaluate(() => {
    const { __builderCanvas: hook } = window

    if (hook === undefined) throw new Error("Missing the builder canvas hook")

    return hook.nodes().flatMap((n) => {
      if (
        typeof n !== "object" ||
        n === null ||
        !("id" in n) ||
        typeof n.id !== "string" ||
        !("data" in n) ||
        typeof n.data !== "object" ||
        n.data === null ||
        !("type" in n.data)
      )
        throw new Error("a drawn node without an id and a step type")

      return n.data.type === "BRANCH" ? [n.id] : []
    })
  })
}

async function save(page: Page): Promise<Nodes> {
  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")

  return objectMapAt((await getDraft(GRAPH)).spec.nodes, "spec.nodes")
}

test("builds an if / otherwise BRANCH from scratch without typing CEL", async ({ page }) => {
  const errors = collectErrors(page)

  await openDraft(page)
  await newBranch(page, "route_answer")

  const routing = page.getByTestId("branch-routing")

  await expect(page.getByTestId("branch-mode-conditions")).toBeChecked()
  // The engine words stay out of sight: no `next`, no edge label, no "+ condition".
  await expect(routing).not.toContainText("edge label")
  await expect(routing).not.toContainText("+ condition")
  await expect(page.getByTestId("branch-route-0")).toContainText("If")
  await expect(page.getByTestId("branch-otherwise")).toContainText("Otherwise go to")

  // If the customer wants to try again and it was sent more than twice → send it again.
  await pickOption(page.getByTestId("branch-when-0-rule-0-field"), "ctx.after_failure")
  await expect(selectedValue(page.getByTestId("branch-when-0-rule-0-op"))).toHaveValue("eq")
  await pickOption(page.getByTestId("branch-when-0-rule-0-value"), "TRY_AGAIN")
  await page.getByTestId("branch-when-0-and").click()
  await pickOption(page.getByTestId("branch-when-0-rule-1-field"), "ctx.sends")
  await pickOption(page.getByTestId("branch-when-0-rule-1-op"), "gt")
  await page.getByTestId("branch-when-0-rule-1-value").fill("2")
  await expect(page.getByTestId("branch-when-0-preview")).toHaveText(
    /^if After failure is “Try again” and Sends is more than 2$/i,
  )
  await expect(page.getByTestId("check-branch-when-0")).toHaveAttribute("data-check", "ok")
  await pickOption(page.getByTestId("branch-route-0-target"), "next_send")

  // Else if the account has instances → choose one.
  await page.getByTestId("branch-add-condition").click()
  await pickOption(page.getByTestId("branch-when-1-rule-0-field"), "ctx.instances")
  await expect(selectedValue(page.getByTestId("branch-when-1-rule-0-op"))).toHaveValue("not_empty")
  await expect(page.getByTestId("branch-when-1-preview")).toHaveText("if Instances is not empty")
  await pickOption(page.getByTestId("branch-route-1-target"), "choose_instance")
  await expect(page.getByTestId("branch-route-1")).toContainText("Else if")

  // Otherwise → nothing restarted. Reorder: the second condition first.
  await pickOption(page.getByTestId("branch-otherwise-target"), "done_not_restarted")
  await page.getByRole("button", { name: "Move condition 2 up" }).click()
  await expect(page.getByTestId("branch-when-0-preview")).toHaveText("if Instances is not empty")

  // The other ways out are plain rows, as on every panel: no codes.
  const others = page.getByTestId("branch-other-exits")

  await expect(others).not.toContainText("Other exits")
  await pickOption(others.getByTestId("exit-add-label"), "unknown")
  await pickOption(others.getByTestId("exit-add-target"), "handoff_unavailable")
  await others.getByTestId("exit-add-apply").click()
  await expect(others.getByTestId("exit-row-unknown")).toContainText(
    "If information it needs is missing",
  )

  const nodes = await save(page)

  expect(nodes.route_answer).toMatchObject({
    type: "BRANCH",
    edges: {
      next: [
        { when: "size(ctx.instances) > 0", to: "choose_instance" },
        { when: "ctx.after_failure == 'TRY_AGAIN' && ctx.sends > 2", to: "next_send" },
        { to: "done_not_restarted" },
      ],
      unknown: "handoff_unavailable",
    },
  })
  expect(defined(nodes.route_answer, "node route_answer").switch ?? null).toBeNull()
  expect(errors).toEqual([])
})

test("builds a value-mode BRANCH on an enum slot with a target per value", async ({ page }) => {
  const errors = collectErrors(page)

  await openDraft(page)
  await newBranch(page, "route_retry")
  // Nothing routed yet: switching needs no confirmation.
  await page.getByTestId("branch-mode-value").check()
  await expect(page.getByTestId("branch-mode-confirm")).toHaveCount(0)
  await pickOption(page.getByTestId("branch-switch-field"), "ctx.after_failure")
  await expect(page.getByTestId("branch-switch-type")).toContainText("one of 3 values")

  for (const value of ["TRY_AGAIN", "OPEN_TICKET", "STOP"])
    await expect(page.getByTestId(`branch-case-${value}`)).toBeVisible()

  await pickOption(page.getByTestId("branch-case-TRY_AGAIN-target"), "next_send")
  await pickOption(page.getByTestId("branch-case-default-target"), "done_not_restarted")
  // "+ all remaining values" routes the rest at once.
  await expect(page.getByTestId("branch-remaining")).toContainText("Open ticket, Stop")
  await pickOption(page.getByTestId("branch-remaining-target"), "file_ticket")
  await page.getByTestId("branch-remaining-apply").click()
  await expect(page.getByTestId("branch-remaining")).toHaveCount(0)
  // Back to "anything else" for STOP.
  await pickOption(page.getByTestId("branch-case-STOP-target"), "")

  const nodes = await save(page)

  expect(nodes.route_retry).toMatchObject({
    type: "BRANCH",
    switch: "ctx.after_failure",
    edges: {
      TRY_AGAIN: "next_send",
      OPEN_TICKET: "file_ticket",
      default: "done_not_restarted",
    },
  })
  expect(
    Object.keys(
      objectAt(defined(nodes.route_retry, "node route_retry").edges, "route_retry.edges"),
    ),
  ).not.toContain("STOP")
  expect(errors).toEqual([])
})

test("an invalid case shows an error", async ({ page }) => {
  // A typo stored by someone else: SUCCEDED can never match ctx.progress.status (the backend
  // validator does not flag it yet).
  const draft = await getDraft(GRAPH)
  const nodes = objectMapAt(draft.spec.nodes, "spec.nodes")

  objectAt(
    defined(nodes.route_progress, "node route_progress").edges,
    "route_progress.edges",
  ).SUCCEDED = "finished_by_poll"
  await saveDraft(GRAPH, draft, { spec: draft.spec })

  await openDraft(page)
  await openNode(page, "route_progress")
  await expect(page.getByTestId("branch-case-SUCCEDED-error")).toContainText(
    "can never match: Progress › Status is one of",
  )
  await page.getByRole("button", { name: "Remove case SUCCEDED" }).click()
  await expect(page.getByTestId("branch-case-SUCCEDED")).toHaveCount(0)

  // A text field takes typed cases, checked by one rule on add and rename.
  await newBranch(page, "route_channel")
  await page.getByTestId("branch-mode-value").check()
  await pickOption(page.getByTestId("branch-switch-field"), "conversation.channel")
  await page.getByTestId("branch-case-new").fill("NOT NOW")
  await expect(page.getByTestId("branch-case-new-problem")).toContainText(
    "letters, digits and _ only",
  )
  await pickOption(page.getByTestId("branch-case-new-target"), "tell_started")
  await expect(page.getByTestId("branch-case-new-add")).toBeDisabled()
  await page.getByTestId("branch-case-new").fill("default")
  await expect(page.getByTestId("branch-case-new-problem")).toContainText("name of another exit")
  await page.getByTestId("branch-case-new").fill("whatsapp")
  await expect(page.getByTestId("branch-case-new-problem")).toHaveCount(0)
  await page.getByTestId("branch-case-new-add").click()
  await expect(page.getByTestId("branch-case-whatsapp")).toBeVisible()
  // Renaming follows the same rule: rejected, the old value stays, and it says why.
  const name = page.getByTestId("branch-case-whatsapp-value")

  await name.fill("whats app")
  await name.press("Enter")
  await expect(page.getByTestId("branch-case-whatsapp-problem")).toContainText(
    "letters, digits and _ only",
  )
  await expect(name).toHaveValue("whatsapp")
})

test("switching the routing mode asks first and never converts silently", async ({ page }) => {
  await openDraft(page)
  await openNode(page, "how_many")
  await expect(page.getByTestId("branch-mode-conditions")).toBeChecked()
  await expect(page.getByTestId("branch-route-1")).toBeVisible()

  await page.getByTestId("branch-mode-value").click()
  const confirm = page.getByTestId("branch-mode-confirm")

  await expect(confirm).toContainText("2 conditions and the otherwise route will be removed")
  await page.getByTestId("branch-mode-confirm-no").click()
  await expect(confirm).toHaveCount(0)
  await expect(page.getByTestId("branch-mode-conditions")).toBeChecked()
  await expect(page.getByTestId("branch-route-1")).toBeVisible()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")

  await page.getByTestId("branch-mode-value").click()
  await page.getByTestId("branch-mode-confirm-yes").click()
  await expect(page.getByTestId("branch-value")).toBeVisible()
  await expect
    .poll(() =>
      page.evaluate(() => {
        const { __builderCanvas: hook } = window

        if (hook === undefined) throw new Error("Missing the builder canvas hook")

        return hook.edges().filter((e) => {
          if (typeof e !== "object" || e === null || !("source" in e))
            throw new Error("a drawn line without a source step")

          return e.source === "how_many"
        }).length
      }),
    )
    .toBe(0)

  // The other way: a switch's cases are removed only after a confirmation too.
  await openNode(page, "route_progress")
  await page.getByTestId("branch-mode-conditions").click()
  await expect(page.getByTestId("branch-mode-confirm")).toContainText(
    "3 cases and the “anything else” route will be removed",
  )
  await page.getByTestId("branch-mode-confirm-yes").click()
  await expect(page.getByTestId("branch-conditions")).toBeVisible()
  await expect(page.getByTestId("branch-route-0")).toBeVisible()
  const nodes = await save(page)

  expect(defined(nodes.route_progress, "node route_progress").switch ?? null).toBeNull()
  expect(defined(nodes.route_progress, "node route_progress").edges ?? {}).toEqual({})
})

test("every BRANCH of restart_instance opens in the builder", async ({ page }) => {
  const errors = collectErrors(page)
  const nodes = objectMapAt((await getDraft(GRAPH)).spec.nodes, "spec.nodes")
  const branches = Object.entries(nodes).filter(([, n]) => n.type === "BRANCH")

  expect(branches.length).toBe(8)
  await openDraft(page)

  for (const [id, node] of branches) {
    await openNode(page, id)
    await expect(page.getByTestId("branch-routing")).toBeVisible()
    await expect(page.getByText("custom expression")).toHaveCount(0)

    if (typeof node.switch === "string") {
      await expect(page.getByTestId("branch-mode-value")).toBeChecked()
      await expect(selectedValue(page.getByTestId("branch-switch-field"))).toHaveValue(node.switch)

      const edges = objectAt(node.edges, `${id}.edges`)

      for (const label of Object.keys(edges).filter((l) => l !== "default"))
        await expect(selectedValue(page.getByTestId(`branch-case-${label}-target`))).toHaveValue(
          textAt(edges[label], `${id}.edges.${label}`),
        )
    } else {
      await expect(page.getByTestId("branch-mode-conditions")).toBeChecked()
      const next = objectsAt(objectAt(node.edges, `${id}.edges`).next, `${id}.edges.next`)
      const conditions = next.filter((e) => e.when)

      for (let i = 0; i < conditions.length; i++) {
        await expect(page.getByTestId(`branch-when-${i}-builder`)).toBeVisible()
        await expect(page.getByTestId(`branch-when-${i}-preview`)).not.toBeEmpty()
        await expect(selectedValue(page.getByTestId(`branch-route-${i}-target`))).toHaveValue(
          textAt(defined(conditions[i], `condition ${i}`).to, `${id} route ${i}`),
        )
      }

      await expect(selectedValue(page.getByTestId("branch-otherwise-target"))).toHaveValue(
        textAt(defined(next.at(-1), "last BRANCH route").to, `${id} otherwise`),
      )
    }
  }

  // Opening changes nothing.
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  expect(errors).toEqual([])
})
