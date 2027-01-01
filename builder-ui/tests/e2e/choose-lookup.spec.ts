/**
 * In a question's editor, "Use answers from a lookup instead…" shows the list to
 * choose from (it used to leave the typed answers in place), "Type the answers instead" goes
 * back, one undo step each, and the saved draft carries the lookup shape. Throwaway graph.
 */
import { expect, test } from "@playwright/test"

import { objectAt } from "../unit/support/json"
import { API } from "./support/backend"
import { closeOptions, openOptions, pickOption, selectedValue } from "./support/select"
import { callDraft } from "./support/throwaway"

const GRAPH = "e2e_choose_lookup"
const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }

const T = (text: string) => ({ mode: "TEMPLATE", text: { en: { default: text } } })

const discard = async () => {
  const r = await fetch(`${API}/drafts/${GRAPH}`, { method: "DELETE", headers: WRITE })

  if (!r.ok && r.status !== 404) throw new Error(`DELETE draft: HTTP ${r.status}`)
}

test.afterAll(discard)

test("a question switches to a lookup list and back; undo covers both; the draft keeps the shape", async ({
  page,
}) => {
  await discard()
  const created = await callDraft("POST", "/drafts", {
    graph_id: GRAPH,
    kind: "ROOT",
    from_version: null,
  })
  const seeded = await callDraft(
    "PUT",
    `/drafts/${GRAPH}`,
    {
      spec: {
        graph: {
          id: GRAPH,
          version: 1,
          kind: "ROOT",
          title: "Choose lookup (e2e)",
          description: "Throwaway",
        },
        entry: "get_accounts",
        types: {
          Account: {
            fields: { nickname: { type: "string" }, account_id: { type: "string" } },
          },
        },
        context: {
          accounts: {
            type: "list[local.Account]",
            source: "ENTERPRISE",
            freshness: null,
            pii: false,
          },
          regions: { type: "list[string]", source: "ENTERPRISE", freshness: null, pii: false },
          chosen: { type: "string", source: "CUSTOMER", freshness: null, pii: false },
        },
        nodes: {
          // Stand-ins for lookups: anything that saves a list before the question.
          get_accounts: {
            type: "COLLECT",
            title: "Get accounts",
            prompt: "q_pick",
            save_as: "ctx.accounts",
            edges: { next: "get_regions" },
          },
          get_regions: {
            type: "COLLECT",
            title: "Get regions",
            prompt: "q_pick",
            save_as: "ctx.regions",
            edges: { next: "pick" },
          },
          pick: {
            type: "CHOOSE",
            title: "Pick an account",
            prompt: "q_pick",
            choices: ["one", "two"],
            choice_labels: "q_pick_answers",
            save_as: "ctx.chosen",
            edges: { "choice.one": "done", "choice.two": "done" },
          },
          done: { type: "COMPLETE", title: "Done", outcome: "DONE" },
        },
        responses: { q_pick: T("Which account?"), q_pick_answers: T("{{ item }}") },
      },
      layout: null,
      scenarios: [],
    },
    { "If-Match": `"${created.revision}"` },
  )

  await page.goto(`/graphs/${GRAPH}/draft`)
  const canvas = page.getByTestId("flow-canvas")

  await expect(canvas).toHaveAttribute("data-editable", "true")
  await canvas.locator('.react-flow__node[data-id="pick"] .shape').click()
  const panel = page.getByTestId("node-panel")

  await expect(panel).toHaveAttribute("data-node-id", "pick")

  const toggle = panel.getByTestId("choose-mode")
  const list = panel.getByText("The list to choose from")

  await expect(toggle).toHaveText("Use answers from a lookup instead…")
  await expect(list).toHaveCount(0)

  await toggle.click()
  await expect(list).toBeVisible()
  await expect(toggle).toHaveText("Type the answers instead")
  // The list is a dropdown of saved lists by their plain names; no expression is shown or typed.
  const picker = panel.getByTestId("choose-list")

  await expect(await openOptions(picker)).toHaveText(["Regions", "Accounts"])
  await closeOptions(picker)
  await pickOption(picker, { label: "Accounts" })
  await expect(selectedValue(picker)).toHaveValue("ctx.accounts")
  await expect(panel.getByText("ctx.accounts")).toHaveCount(0)
  // What identifies each one: the list's item fields by name, on the id-like one to begin with.
  const identify = panel.getByTestId("choose-identify")

  await expect(await openOptions(identify)).toHaveText(["Nickname", "Account ID"])
  await closeOptions(identify)
  await expect(selectedValue(identify)).toHaveValue("item.account_id")
  await pickOption(identify, { label: "Nickname" })

  // One undo takes the switch back (typed answers again); redo restores the list.
  await canvas.getByTestId("flow-undo").click()
  await expect(list).toHaveCount(0)
  await expect(toggle).toHaveText("Use answers from a lookup instead…")
  await canvas.getByTestId("flow-redo").click()
  await expect(list).toBeVisible()

  // Back to typed answers, then to the lookup once more.
  await toggle.click()
  await expect(list).toHaveCount(0)
  await toggle.click()
  await expect(list).toBeVisible()
  await pickOption(picker, { label: "Regions" })
  // Regions is an untyped list: its items are unknown, so it says so and shows no expression.
  await expect(panel.getByTestId("choose-identify-unknown")).toBeVisible()
  await pickOption(picker, { label: "Accounts" })
  await expect(selectedValue(identify)).toHaveValue("item.account_id")
  await pickOption(identify, { label: "Nickname" })
  await pickOption(picker, { label: "Regions" })

  await page.getByTestId("save-draft").click()
  await expect
    .poll(async () => (await callDraft("GET", `/drafts/${GRAPH}`)).revision)
    .toBeGreaterThan(seeded.revision)
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  const after = await callDraft("GET", `/drafts/${GRAPH}`)
  const pick = objectAt(objectAt(after.spec.nodes, "spec.nodes").pick, "pick")

  expect(pick.options).toBe("ctx.regions")
  expect(pick.option_id ?? null).toBeNull()
  expect(pick.choices ?? null).toBeNull()

  // The list stays after a reload: the lookup mode is in the saved draft.
  await page.reload()
  await canvas.locator('.react-flow__node[data-id="pick"] .shape').click()
  await expect(panel.getByText("The list to choose from")).toBeVisible()
  await expect(selectedValue(panel.getByTestId("choose-list"))).toHaveValue("ctx.regions")
})

test("with no saved list, the question says so instead of offering a lookup", async ({ page }) => {
  await discard()
  const created = await callDraft("POST", "/drafts", {
    graph_id: GRAPH,
    kind: "ROOT",
    from_version: null,
  })

  await callDraft(
    "PUT",
    `/drafts/${GRAPH}`,
    {
      spec: {
        graph: {
          id: GRAPH,
          version: 1,
          kind: "ROOT",
          title: "Choose lookup (e2e)",
          description: "Throwaway",
        },
        entry: "pick",
        context: { chosen: { type: "string", source: "CUSTOMER", freshness: null, pii: false } },
        nodes: {
          pick: {
            type: "CHOOSE",
            title: "Pick one",
            prompt: "q_pick",
            choices: ["one", "two"],
            choice_labels: "q_pick_answers",
            save_as: "ctx.chosen",
            edges: { "choice.one": "done", "choice.two": "done" },
          },
          done: { type: "COMPLETE", title: "Done", outcome: "DONE" },
        },
        responses: { q_pick: T("Which one?"), q_pick_answers: T("{{ item }}") },
      },
      layout: null,
      scenarios: [],
    },
    { "If-Match": `"${created.revision}"` },
  )
  await page.goto(`/graphs/${GRAPH}/draft`)
  await page.getByTestId("flow-canvas").locator('.react-flow__node[data-id="pick"] .shape').click()
  const panel = page.getByTestId("node-panel")

  await expect(panel.getByTestId("choose-no-list")).toHaveText(
    "No saved list yet — add a lookup that returns a list first",
  )
  await expect(panel.getByTestId("choose-mode")).toHaveCount(0)
})
