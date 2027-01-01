/**
 * The node editor panel on the flow canvas, through real gestures, on throwaway graphs
 * this spec makes and deletes (never another graph or draft):
 *
 * - a click on a step opens the side column (the drawer's read-out over the node panel); fields
 *   of four kinds of step are edited and saved; typing into one step is one undo step;
 * - an exit condition, built with the condition builder, from the exit row and from a clicked line;
 * - the name and the id ("For developers"), every reference renamed;
 * - "+ new step here" and "Add a lookup before it" from the panel;
 * - a finding opens its step and moves the view to it, opening its collapsed stage first (a copy
 *   of restart instance);
 * - the version page's side panel follows a click on the flow canvas (read-only, no writes).
 *
 * Each edit is saved through the UI and read back from the API: only the intended change is there.
 */
import { expect, test, type Locator, type Page } from "@playwright/test"

import { defined } from "@/shared/lib/defined"
import { isObject } from "@/shared/lib/guards"

import { objectAt, objectsAt, readJsonBody, textAt } from "../unit/support/json"
import { API } from "./support/backend"
import { stagesAction } from "./support/canvasBar"
import { pickOption, selectedValue } from "./support/select"
import {
  callDraft,
  parseDraft,
  sortKeys,
  version,
  type Draft,
  type Json,
} from "./support/throwaway"

const WRITE = { "X-Builder-Client": "builder-ui-e2e", "Content-Type": "application/json" }
const GRAPH = "e2e_flow_panels"
const BIG = "e2e_flow_panels_big"
const SHOTS = "test-results/shots/flow-panels"

const T = (text: string) => ({ mode: "TEMPLATE", text: { en: { default: text } } })

/**
 * A question with two answers, a question that reads an account ID nothing fills, a slot, two replies, and
 * a hand-over (drawn as an ending) before the finish.
 */
function seedSpec(): Json {
  return {
    graph: {
      id: GRAPH,
      version: 1,
      kind: "ROOT",
      title: "Flow panels (e2e)",
      description: "throwaway",
    },
    entry: "ask_issue",
    defaults: { prompt_ttl: "24h", on_prompt_expired: "done" },
    context: {
      ask_issue: {
        type: "enum[gpu_error, slow_job]",
        source: "CUSTOMER",
        freshness: null,
        pii: false,
      },
      account_id: { type: "string", source: "COMPUTED", freshness: null, pii: false },
    },
    nodes: {
      ask_issue: {
        type: "CHOOSE",
        title: "Ask the problem",
        prompt: "q_issue",
        choices: ["gpu_error", "slow_job"],
        choice_labels: "q_issue_answers",
        save_as: "ctx.ask_issue",
        edges: { "choice.gpu_error": "right_one", "choice.slow_job": "ask_number" },
      },
      right_one: {
        type: "CONFIRM",
        title: "Right account?",
        prompt: "q_right",
        edges: { yes: "tell", no: "bye" },
      },
      ask_number: {
        type: "COLLECT",
        title: "Ask the number",
        prompt: "q_number",
        edges: { next: "tell" },
      },
      tell: { type: "RESPOND", title: "Tell the plan", message: "m_plan", edges: { next: "bye" } },
      bye: { type: "RESPOND", title: "Say goodbye", message: "m_bye", edges: { next: "person" } },
      person: { type: "HANDOFF", title: "Hand over", queue: "Support", edges: { release: "done" } },
      done: { type: "COMPLETE", title: "Done", outcome: "DONE" },
    },
    responses: {
      q_issue: T("Is it a GPU error, or a slow job?"),
      q_issue_answers: T(
        "{% if item == 'gpu_error' %}GPU error{% elif item == 'slow_job' %}Slow job{% else %}{{ item }}{% endif %}",
      ),
      q_right: T("We found account {{ ctx.account_id }}. Is this the right one?"),
      q_number: T("What is your number?"),
      m_plan: T("Here is the plan."),
      m_bye: T("Bye."),
    },
  }
}

async function discard(graphId: string): Promise<void> {
  const response = await fetch(`${API}/drafts/${graphId}`, { method: "DELETE", headers: WRITE })

  if (!response.ok && response.status !== 404)
    throw new Error(`DELETE draft: HTTP ${response.status}`)
}

async function seed(graphId: string, spec: Json, layout: Json | null = null): Promise<Draft> {
  await discard(graphId)
  const created = await callDraft("POST", "/drafts", {
    graph_id: graphId,
    kind: "ROOT",
    from_version: null,
  })

  return callDraft(
    "PUT",
    `/drafts/${graphId}`,
    { spec, layout, scenarios: [] },
    { "If-Match": `"${created.revision}"` },
  )
}

const draft = (graphId = GRAPH) => callDraft("GET", `/drafts/${graphId}`)
const canonical = (v: unknown): string => JSON.stringify(sortKeys(v))

const nodesOf = (d: Draft) => objectAt(d.spec.nodes, "spec.nodes")
const nodeOf = (d: Draft, id: string) => objectAt(nodesOf(d)[id], `spec.nodes.${id}`)

/** The spec without these nodes and sections, for "nothing else changed". */
function without(spec: Json, nodeIds: string[], sections: string[] = []): string {
  const nodes = { ...objectAt(spec.nodes, "spec.nodes") }

  for (const id of nodeIds) delete nodes[id]

  const rest: Json = { ...spec, nodes }

  for (const s of sections) delete rest[s]

  return canonical(rest)
}

const textOf = (d: Draft, response: string) =>
  objectAt(
    objectAt(
      objectAt(objectAt(d.spec.responses, "spec.responses")[response], response).text,
      `${response}.text`,
    ).en,
    `${response}.text.en`,
  ).default

async function open(page: Page, graphId = GRAPH): Promise<Locator> {
  await page.goto(`/graphs/${graphId}/draft`)
  const canvas = page.getByTestId("flow-canvas")

  await expect(canvas).toHaveAttribute("data-editable", "true")
  await expect(canvas.locator(".react-flow__node").first()).toBeVisible()

  return canvas
}

async function save(page: Page, before: Draft, graphId = GRAPH): Promise<Draft> {
  await page.getByTestId("save-draft").click()
  await expect.poll(async () => (await draft(graphId)).revision).toBeGreaterThan(before.revision)
  await expect(page.getByTestId("dirty-state")).toHaveText("Saved")

  return draft(graphId)
}

const node = (canvas: Locator, id: string) => canvas.locator(`.react-flow__node[data-id="${id}"]`)
const shape = (canvas: Locator, id: string) => node(canvas, id).locator(".shape")
const panel = (page: Page) => page.getByTestId("node-panel")

/** Open a step by clicking it: the side column shows its read-out and its panel. */
async function openStep(page: Page, canvas: Locator, id: string): Promise<Locator> {
  await shape(canvas, id).click()
  await expect(canvas.getByTestId("flow-side")).toHaveAttribute("data-step", id)
  await expect(panel(page)).toHaveAttribute("data-node-id", id)

  return panel(page)
}

/** Click a drawn line where nothing else is drawn over it: a point along its path, clear of the steps. */
async function clickLine(page: Page, canvas: Locator, lineId: string): Promise<void> {
  const hit = canvas.locator(`.react-flow__edge[data-id="${lineId}"] .line-hit`)
  const points = await hit.evaluate((el) => {
    if (!(el instanceof SVGPathElement)) throw new Error("the line's hit area is not a path")

    const path = el
    const matrix = path.getScreenCTM()

    if (matrix === null) throw new Error("Missing the line's screen matrix")

    const total = path.getTotalLength()

    return [0.5, 0.45, 0.55, 0.4, 0.6, 0.35, 0.65, 0.3, 0.7, 0.25, 0.75, 0.2, 0.8].map((at) => {
      const p = path.getPointAtLength(total * at)

      return { x: p.x * matrix.a + matrix.e, y: p.y * matrix.d + matrix.f }
    })
  })
  const seen: string[] = []

  for (const point of points) {
    const over = await page.evaluate(({ x, y }) => {
      const el = document.elementFromPoint(x, y)

      return (
        el?.closest(".react-flow__edge")?.getAttribute("data-id") ??
        `${el?.tagName}.${el?.getAttribute("class")}`
      )
    }, point)

    seen.push(`${Math.round(point.x)},${Math.round(point.y)}:${over}`)

    if (over === lineId) {
      await page.mouse.click(point.x, point.y)

      return
    }
  }

  throw new Error(`no clear point on ${lineId}: ${seen.join(" | ")}`)
}

const viewOf = (canvas: Locator) =>
  canvas.locator(".react-flow__viewport").evaluate((el) => getComputedStyle(el).transform)

/** Where a step is drawn, against the middle of the canvas (screen pixels). */
async function offCentre(canvas: Locator, id: string): Promise<{ dx: number; dy: number }> {
  const stage = defined(await canvas.locator(".flow-stage").boundingBox(), "flow-stage box")
  const box = defined(await shape(canvas, id).boundingBox(), "shape box")

  return {
    dx: box.x + box.width / 2 - (stage.x + stage.width / 2),
    dy: box.y + box.height / 2 - (stage.y + stage.height / 2),
  }
}

test.describe.configure({ mode: "serial" })

/** Drafts of others this spec must never touch, read at the start. */
const WATCHED = ["restart_instance", "usage_and_cost"]
const watched = new Map<string, string>()
const watchedNow = async (id: string) => {
  const response = await fetch(`${API}/drafts/${id}`)

  if (response.status === 404) return "none"

  const d = parseDraft(await readJsonBody(response))

  return canonical({ spec: d.spec, layout: d.layout, scenarios: d.scenarios })
}

test.describe("the node panel on the flow canvas", () => {
  test.beforeAll(async () => {
    for (const id of WATCHED) watched.set(id, await watchedNow(id))
  })
  test.afterAll(async () => {
    await discard(GRAPH)
    await discard(BIG)

    for (const id of WATCHED)
      expect(await watchedNow(id), `${id} draft changed`).toBe(watched.get(id))
  })

  test("a click opens the panel; four kinds of step edited and saved; typing is one undo step", async ({
    page,
  }) => {
    const errors: string[] = []

    page.on("pageerror", (e) => errors.push(e.message))
    const before = await seed(GRAPH, seedSpec())
    const canvas = await open(page)

    // A reply: one panel (summary, editor, what happens next); the message typed key by key.
    const reply = await openStep(page, canvas, "tell")

    await expect(page.getByRole("complementary", { name: "Step details" })).toHaveCount(0)
    await expect(reply.getByTestId("node-exits")).toContainText("What happens next")
    await expect(reply.getByTestId("editor-RESPOND")).toBeVisible()
    await page.screenshot({ path: `${SHOTS}/flow-panel-respond.png` })
    const message = reply.getByTestId("field-message-editor-text")

    await message.click()
    await page.keyboard.press("ControlOrMeta+a")
    await message.pressSequentially("Here is the new plan.")
    await expect(message).toContainText("Here is the new plan.")
    // One undo takes back everything typed into this step; redo puts it back.
    await canvas.getByTestId("flow-undo").click()
    await expect(message).toContainText("Here is the plan.")
    await canvas.getByTestId("flow-redo").click()
    await expect(message).toContainText("Here is the new plan.")

    // A question: its prompt.
    const question = await openStep(page, canvas, "right_one")

    await question
      .getByTestId("field-prompt-editor-text")
      .fill("Is account {{ ctx.account_id }} yours?")
    // A slot: how many tries.
    const slot = await openStep(page, canvas, "ask_number")

    await expect(slot.getByTestId("editor-COLLECT")).toBeVisible()
    await slot.getByTestId("collect-tries-input").fill("4")
    // A hand-over, drawn as an ending: its team, picked from the engine's list.
    const handoff = await openStep(page, canvas, "person")

    await pickOption(handoff.getByTestId("field-queue"), "support_desk")

    const after = await save(page, before)

    expect(textOf(after, "m_plan")).toBe("Here is the new plan.")
    expect(textOf(after, "q_right")).toBe("Is account {{ ctx.account_id }} yours?")
    expect(nodesOf(after).ask_number).toMatchObject({
      type: "COLLECT",
      max_attempts: 4,
      edges: { next: "tell" },
    })
    // The hand-over's editor writes its summary by itself.
    expect(nodesOf(after).person).toEqual({
      ...nodeOf(before, "person"),
      queue: "support_desk",
      summary: "person_summary",
    })
    // The slot's editor keeps its answer in a context slot of its own.
    expect(objectAt(after.spec.context, "spec.context").ask_the_number).toMatchObject({
      source: "CUSTOMER",
    })
    expect(without(after.spec, ["ask_number", "person"], ["responses", "context"])).toBe(
      without(before.spec, ["ask_number", "person"], ["responses", "context"]),
    )
    expect(errors).toEqual([])
  })

  test("an exit condition from a clicked line, built with the condition builder", async ({
    page,
  }) => {
    const before = await seed(GRAPH, seedSpec())
    const canvas = await open(page)

    // A click on the line out of the slot opens the slot at that way out.
    await clickLine(page, canvas, "ask_number->tell")
    await expect(panel(page)).toHaveAttribute("data-node-id", "ask_number")
    const row = panel(page).getByTestId("exit-row-next")

    await expect(row).toBeInViewport()
    await expect(row).toHaveClass(/field-flash/)
    // "+ condition": the way out becomes a choice; the condition is built, not typed.
    await row.getByRole("button", { name: "+ condition" }).click()
    const group = panel(page).getByTestId("edge-next")

    await expect(group).toBeVisible()
    await pickOption(group.getByTestId("edge-next-when-0-rule-0-field"), "ctx.ask_issue")
    await expect(selectedValue(group.getByTestId("edge-next-when-0-rule-0-op"))).toHaveValue("eq")
    await pickOption(group.getByTestId("edge-next-when-0-rule-0-value"), "slow_job")
    await expect(group.getByTestId("edge-next-when-0-preview")).toContainText("Slow job")
    await expect(group.getByTestId("check-edge-next-when-0")).toHaveAttribute("data-check", "ok")
    await pickOption(group.getByTestId("edge-next-target-0"), "bye")
    await page.screenshot({ path: `${SHOTS}/flow-panel-condition.png` })
    const after = await save(page, before)
    const edges = objectAt(nodeOf(after, "ask_number").edges, "ask_number.edges")
    const next = objectsAt(edges.next, "ask_number.edges.next")

    expect(next).toHaveLength(2)
    expect(defined(next[0], "first exit").to).toBe("bye")
    expect(defined(next[0], "first exit").when).toBe("ctx.ask_issue == 'slow_job'")
    expect(next[1]).toEqual({ to: "tell" })
    // The slot's editor keeps its answer in a context slot of its own; nothing else changed.
    expect(without(after.spec, ["ask_number"], ["context"])).toBe(
      without(before.spec, ["ask_number"], ["context"]),
    )
  })

  test("the name and the id: every way in follows the new id", async ({ page }) => {
    const before = await seed(GRAPH, seedSpec())
    const canvas = await open(page)
    const bye = await openStep(page, canvas, "bye")

    await bye.getByTestId("node-name").fill("Wave goodbye")
    await expect(node(canvas, "bye")).toContainText("Wave goodbye")
    await bye.getByTestId("more-options").locator("summary").first().click()
    await bye.getByTestId("node-developer").locator("summary").click()
    await bye.getByTestId("node-rename").click()
    await bye.getByTestId("node-rename-input").fill("wave_goodbye")
    await bye.getByTestId("node-rename-apply").click()
    await expect(node(canvas, "wave_goodbye")).toBeVisible()
    await expect(node(canvas, "bye")).toHaveCount(0)
    await expect(panel(page)).toHaveAttribute("data-node-id", "wave_goodbye")
    const after = await save(page, before)

    expect(nodesOf(after).bye).toBeUndefined()
    expect(nodesOf(after).wave_goodbye).toEqual({ ...nodeOf(before, "bye"), title: "Wave goodbye" })
    expect(nodeOf(after, "right_one").edges).toEqual({ yes: "tell", no: "wave_goodbye" })
    expect(nodeOf(after, "tell").edges).toEqual({ next: "wave_goodbye" })
    expect(without(after.spec, ["wave_goodbye", "right_one", "tell"])).toBe(
      without(before.spec, ["bye", "right_one", "tell"]),
    )
  })

  test('"+ new step here" and "Add a lookup before it" from the panel, each one undo step', async ({
    page,
  }) => {
    const before = await seed(GRAPH, seedSpec())
    const canvas = await open(page)
    // "+ new step here" from the reply's way out: the kind and a name, nothing else.
    const reply = await openStep(page, canvas, "tell")

    await pickOption(reply.getByTestId("edge-next-target-0"), {
      label: "＋ new step of another kind…",
    })
    await pickOption(reply.getByTestId("edge-next-target-0-new-type"), "INFORM")
    await reply.getByTestId("edge-next-target-0-new-id").fill("Tell more")
    await reply.getByTestId("edge-next-target-0-new-create").click()
    await expect(node(canvas, "tell_more")).toBeVisible()
    // The new step is opened; the way out is checked from the source again.
    await expect(canvas.getByTestId("flow-side")).toHaveAttribute("data-step", "tell_more")
    await openStep(page, canvas, "tell")
    await expect(selectedValue(reply.getByTestId("edge-next-target-0"))).toHaveValue("tell_more")
    let after = await save(page, before)

    expect(nodesOf(after).tell_more).toEqual({ type: "INFORM", title: "Tell more" })
    expect(nodeOf(after, "tell").edges).toEqual({ next: "tell_more" })
    // One undo takes back the new step and the way out to it.
    await canvas.getByTestId("flow-undo").click()
    await expect(node(canvas, "tell_more")).toHaveCount(0)
    await canvas.getByTestId("flow-redo").click()
    await expect(node(canvas, "tell_more")).toBeVisible()

    // The question reads an account ID nothing fills: "Add a lookup before it".
    const second = after
    const question = await openStep(page, canvas, "right_one")

    await expect(question.getByTestId("field-prompt-unfilled")).toContainText(
      "“Account ID” is not filled",
    )
    await question.getByTestId("field-prompt-unfilled-add-lookup").click()
    await expect(panel(page)).toHaveAttribute("data-node-id", "look_up_account_id")
    await expect(node(canvas, "look_up_account_id")).toBeVisible()
    await page.screenshot({ path: `${SHOTS}/flow-panel-lookup.png` })
    after = await save(page, second)
    expect(nodesOf(after).look_up_account_id).toEqual({
      type: "FETCH",
      title: "Look up Account ID",
      edges: { next: "right_one" },
    })
    expect(nodeOf(after, "ask_issue").edges).toEqual({
      "choice.gpu_error": "look_up_account_id",
      "choice.slow_job": "ask_number",
    })
    expect(without(after.spec, ["look_up_account_id", "ask_issue"])).toBe(
      without(second.spec, ["ask_issue"]),
    )
    await canvas.getByTestId("flow-undo").click()
    await expect(node(canvas, "look_up_account_id")).toHaveCount(0)
  })

  test("a finding opens its step and moves the view to it", async ({ page }) => {
    await seed(GRAPH, seedSpec())
    const canvas = await open(page)

    await expect(canvas).toHaveAttribute("data-fit-zoom", /\d/)

    // Zoomed out, so the view has to move.
    for (let i = 0; i < 3; i++) await canvas.getByRole("button", { name: "Zoom out" }).click()

    await expect(canvas.getByTestId("flow-zoom")).not.toHaveText("100%")
    const view = await viewOf(canvas)

    await page.getByRole("button", { name: "Run validation" }).click()
    const group = page.getByTestId("validation-group-right_one")

    await expect(group).toBeVisible()
    await group.getByRole("button").first().click()
    await expect(panel(page)).toHaveAttribute("data-node-id", "right_one")
    await expect.poll(() => viewOf(canvas)).not.toBe(view)
    await expect(canvas.getByTestId("flow-zoom")).toHaveText(/^1[02]0%$/)
    await expect
      .poll(async () => {
        const off = await offCentre(canvas, "right_one")

        return Math.abs(off.dx) < 40 && Math.abs(off.dy) < 40
      })
      .toBe(true)
  })

  test("a finding inside a collapsed stage opens the stage, then the step, in view", async ({
    page,
  }) => {
    test.setTimeout(150_000)
    const v1 = await version("restart_instance")
    const spec: Json = structuredClone({
      ...v1.spec,
      graph: { ...objectAt(v1.spec.graph, "spec.graph"), id: BIG },
    })
    // One problem: a reply whose message is not there.
    const nodes = objectAt(spec.nodes, "spec.nodes")
    // The last reply that goes on to another step (a reply that only finishes is drawn as an ending).
    const finishes = (id: string) => {
      const target = nodes[id]

      return (
        isObject(target) &&
        typeof target.type === "string" &&
        ["COMPLETE", "FAIL", "HANDOFF"].includes(target.type)
      )
    }
    const reply = defined(
      Object.keys(nodes).findLast((id) => {
        const step = objectAt(nodes[id], `spec.nodes.${id}`)

        if (step.type !== "RESPOND") return false

        const next = step.edges === undefined ? undefined : objectAt(step.edges, `${id}.edges`).next

        return typeof next === "string" && !finishes(next)
      }),
      "last RESPOND step that does not finish",
    )

    nodes[reply] = { ...objectAt(nodes[reply], reply), message: "no_such_message" }
    await seed(BIG, spec)
    const canvas = await open(page, BIG)

    await expect(canvas).toHaveAttribute("data-steps", "61")
    await stagesAction(page, "flow-collapse-all")
    const stages = Number(await canvas.getAttribute("data-stages"))

    await expect(canvas).toHaveAttribute("data-collapsed", String(stages))
    await expect(node(canvas, reply)).toHaveCount(0)
    const view = await viewOf(canvas)

    await page.getByRole("button", { name: "Run validation" }).click()
    const group = page.getByTestId(`validation-group-${reply}`)

    await expect(group).toBeVisible()
    await group.getByRole("button").first().click()
    await expect(canvas).toHaveAttribute("data-collapsed", String(stages - 1))
    await expect(panel(page)).toHaveAttribute("data-node-id", reply)
    await expect(shape(canvas, reply)).toBeInViewport()
    await expect.poll(() => viewOf(canvas)).not.toBe(view)
    await expect
      .poll(async () => {
        const off = await offCentre(canvas, reply)

        return Math.abs(off.dx) < 40 && Math.abs(off.dy) < 40
      })
      .toBe(true)
    await page.screenshot({ path: `${SHOTS}/flow-panel-finding.png` })
  })

  test("a preview trace’s ?focus= opens its step on the draft and on the version page", async ({
    page,
  }) => {
    const v1 = await version("restart_instance")

    await seed(BIG, { ...v1.spec, graph: { ...objectAt(v1.spec.graph, "spec.graph"), id: BIG } })
    await page.goto(`/graphs/${BIG}/draft?focus=tell_started`)
    const canvas = page.getByTestId("flow-canvas")

    await expect(canvas.getByTestId("flow-side")).toHaveAttribute("data-step", "tell_started")
    await expect(panel(page)).toHaveAttribute("data-node-id", "tell_started")
    await expect(shape(canvas, "tell_started")).toBeInViewport()
    // The version page (GET only): the same link opens the step and its read-only panel.
    const writes: string[] = []

    page.on("request", (r) => {
      if (r.method() !== "GET" && new URL(r.url()).pathname.startsWith("/v1/"))
        writes.push(r.method())
    })
    await page.goto("/graphs/restart_instance/v/1?focus=send_restart")
    await expect(page.getByTestId("node-panel")).toContainText("send_restart")
    await expect(
      page.locator('[data-testid="flow-canvas"] .react-flow__node[data-id="send_restart"] .shape'),
    ).toBeInViewport()
    expect(writes).toEqual([])
  })

  test("words that look like broken code are saved as words, and never block a save", async ({
    page,
  }) => {
    // The finish is drawn once a step leads to it; reached only from the hand-over's way out it is
    // in that ending's drawer alone (an ending's own exits are never drawn).
    const spec = seedSpec()

    objectAt(
      objectAt(objectAt(spec.nodes, "spec.nodes").right_one, "right_one").edges,
      "right_one.edges",
    ).no = "done"
    const before = await seed(GRAPH, spec)
    const canvas = await open(page)

    await openStep(page, canvas, "done")
    await panel(page)
      .getByTestId("more-options")
      .evaluate((d) => {
        if (!(d instanceof HTMLDetailsElement)) throw new Error("not a details")

        d.open = true
      })
    // What the ending gives back is typed as words; the panel quotes them, so nothing an author
    // types can leave the step unreadable (the refusal itself: tests/unit/flowPanels.test.ts).
    const output = panel(page).getByTestId("field-output")

    await output.getByRole("button", { name: "+ output" }).click()
    await pickOption(panel(page).getByTestId("field-output-value-0-mode"), "text")
    await panel(page).getByTestId("field-output-value-0").fill("{ it's not json")
    await expect(page.getByTestId("problems")).toHaveCount(0)
    const after = await save(page, before)

    expect(nodeOf(after, "done").output).toEqual({ output: "'{ it\\'s not json'" })
  })

  test("the version page: the side panel follows a click, an edge target opens that step", async ({
    page,
  }) => {
    const writes: string[] = []

    page.on("request", (r) => {
      if (r.method() !== "GET" && r.url().includes("/v1/builder"))
        writes.push(`${r.method()} ${r.url()}`)
    })
    await page.goto("/graphs/restart_instance/v/1")
    const canvas = page.getByTestId("flow-canvas")

    await expect(canvas).not.toHaveAttribute("data-editable", "true")
    const v1 = await version("restart_instance")
    const entry = textAt(v1.spec.entry, "spec.entry")

    await shape(canvas, entry).click()
    const side = page.getByRole("complementary", { name: "Details" })
    const stepPanel = side.getByTestId("node-panel")

    await expect(stepPanel).toHaveAttribute("data-node-id", entry)
    // The step reads out in this panel only: no drawer opens over the canvas.
    await expect(page.getByRole("complementary", { name: "Step details" })).toHaveCount(0)
    // The panel's edge target opens that step on the canvas, and the panel follows.
    const target = stepPanel.getByTestId("next").getByRole("button").first()
    const name = defined(await target.textContent(), "target text").trim()

    await target.click()
    await expect(stepPanel.locator("h2")).toHaveText(name)
    const to = defined(await stepPanel.getAttribute("data-node-id"), "step panel node id")

    expect(to).not.toBe(entry)
    await expect(shape(canvas, to)).toBeInViewport()
    // Back to the version's facts closes the step on the canvas too.
    await side.getByRole("button", { name: /restart_instance@1/ }).click()
    await expect(page.getByTestId("version-facts")).toBeVisible()
    await expect(canvas.locator(".fnode.is-selected")).toHaveCount(0)
    expect(writes).toEqual([])
  })
})
