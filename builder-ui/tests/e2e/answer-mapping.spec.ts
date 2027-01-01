/**
 * A question's answers fed to an input with fixed system choices, against the throwaway backend: the
 * answers are `last_month` and `current`, the lookup's "Period" takes LAST_MONTH or
 * CURRENT_MONTH.
 *
 * The lookup's panel matches each answer to a choice by name, in words; "Use these matches"
 * stores the mapping.
 */
import { expect, test } from "@playwright/test"

import { objectAt, readJsonBody } from "../unit/support/json"
import {
  API,
  discardDraft,
  saveDraft,
  getDraft,
  parseDraftOut,
  type DraftOut,
} from "./support/backend"
import { objectIn } from "./support/builder-readers"
import { openNode } from "./support/canvasHook"
import { selectedValue } from "./support/select"

const GRAPH = "e2e_answer_mapping"
const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }

const text = (t: string) => ({
  mode: "TEMPLATE",
  text: { en: { default: t } },
  evidence: [],
  fallback: null,
  instructions: null,
})

async function seed(): Promise<DraftOut> {
  await discardDraft(GRAPH)
  const created = await fetch(`${API}/drafts`, {
    method: "POST",
    headers: WRITE,
    body: JSON.stringify({ graph_id: GRAPH, kind: "ROOT" }),
  })

  if (!created.ok) throw new Error(`create draft: HTTP ${created.status}`)

  const draft = parseDraftOut(await readJsonBody(created))

  return saveDraft(GRAPH, draft, {
    spec: {
      ...draft.spec,
      graph: {
        ...objectAt(draft.spec.graph, "spec.graph"),
        title: "Answer mapping check",
        connectors: ["gpucloud"],
      },
      intents: [
        {
          id: "MAP_USAGE_REPORT",
          description: "Customer asks for a usage report for the answer mapping test",
          examples: { en: ["print my usage report please"] },
          buttons: [],
        },
      ],
      entry: "ask_the_month",
      context: {
        ask_the_month: { type: "string", source: "CUSTOMER", freshness: null, pii: false },
        usage: { type: "gpucloud.UsageSummary", source: "ENTERPRISE", freshness: null, pii: false },
      },
      responses: {
        ask_prompt: text("Last month, or the current one?"),
        ask_answers: text(
          "{% if item == 'last_month' %}Last month{% elif item == 'current' %}The current one{% else %}{{ item }}{% endif %}",
        ),
      },
      nodes: {
        ask_the_month: {
          type: "CHOOSE",
          prompt: "ask_prompt",
          choices: ["last_month", "current"],
          choice_labels: "ask_answers",
          save_as: "ctx.ask_the_month",
          edges: { "choice.last_month": "check", "choice.current": "check" },
        },
        check: {
          type: "FETCH",
          calls: {
            check: {
              tool: "billing.get_usage_summary",
              input: { account_id: "'AK-1001'", period: "ctx.ask_the_month" },
              save_as: "ctx.usage",
            },
          },
          edges: { next: "done", error: "done" },
        },
        done: { type: "COMPLETE", outcome: "DONE" },
        expired: { type: "COMPLETE", outcome: "EXPIRED" },
      },
      defaults: { prompt_ttl: "24h", on_prompt_expired: "expired" },
    },
  })
}

test.afterAll(async () => {
  await discardDraft(GRAPH)
})

test("an answer the system would refuse is matched to its choices in words", async ({ page }) => {
  await seed()
  await page.goto(`/graphs/${GRAPH}/draft`)
  await expect(page.getByTestId("canvas-status")).toContainText("steps")

  await openNode(page, "check")
  const mapping = page.getByTestId("field-calls.check.input-mapping-period")

  await expect(mapping).toBeVisible()
  // Matched by name, in words; no code is shown.
  await expect(mapping.getByTestId("field-calls.check.input-mapping-period-row-0")).toContainText(
    "Last month",
  )
  await expect(
    selectedValue(mapping.getByTestId("field-calls.check.input-mapping-period-pick-0")),
  ).toHaveValue("LAST_MONTH")
  await expect(
    selectedValue(mapping.getByTestId("field-calls.check.input-mapping-period-pick-1")),
  ).toHaveValue("CURRENT_MONTH")
  await expect(mapping).not.toContainText("LAST_MONTH")
  await mapping.getByTestId("field-calls.check.input-mapping-period-confirm").click()
  await expect(page.getByTestId("field-calls.check.input-chip-period")).toContainText("matched")

  await page.getByTestId("save-draft").click()
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")
  const call = objectIn((await getDraft(GRAPH)).spec, "nodes", "check", "calls", "check", "input")

  expect(call.period).toBe(
    "ctx.ask_the_month == 'last_month' ? 'LAST_MONTH' : ctx.ask_the_month == 'current' ? 'CURRENT_MONTH' : ''",
  )
})
