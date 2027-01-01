// @vitest-environment jsdom
/**
 * Catalog words everywhere and path-aware auto-fill.
 *
 * - `entities/flow/model/slot-flow.ts`: what is saved always / sometimes / never before a node (the
 *   linter's per-exit data flow, V006);
 * - `pages/draft/model/editors/autofill/auto-inputs.ts`: never offers a value saved on no path into
 *   the node, ranks values saved on every path first and only picks those by itself;
 * - `entities/flow/model/scope-words.ts`: fields, saved items and values in words;
 * - `pages/draft/model/editors/widgets/tool-choices.ts`: actions by title, grouped and searched by
 *   business words;
 * - `entities/flow/model/condition/describe.ts`: a condition read back with labels;
 * - `pages/draft/model/editors/edges/count-ranges.ts`: the split's exactly 1 / otherwise count
 *   preset.
 */
import { cleanup, render, screen, within } from "@testing-library/react"
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"

import { describeCondition } from "@/entities/flow/model/condition/describe"
import { dataScope } from "@/entities/flow/model/data-scope"
import { humanise } from "@/entities/flow/model/plain-words"
import { labelOfPath, slotWords, valueLabelsOf, wordScope } from "@/entities/flow/model/scope-words"
import { availabilityOf, slotFlowAt, slotFlows, writesOf } from "@/entities/flow/model/slot-flow"
import { nodeSpec } from "@/entities/flow/model/spec"
import { parseCondition } from "@/pages/draft/model/conditions"
import { optionText } from "@/pages/draft/model/conditions/picker-groups"
import {
  autoFillInputs,
  autoValue,
  candidatesFor,
  inputLabel,
} from "@/pages/draft/model/editors/autofill/auto-inputs"
import {
  countableFields,
  countRangeConditions,
} from "@/pages/draft/model/editors/edges/count-ranges"
import {
  searchChoices,
  systemName,
  toolChoice,
  toolsFor,
} from "@/pages/draft/model/editors/widgets/tool-choices"
import { ADVANCED_MODES } from "@/pages/draft/model/values/value-mode"
import { FieldPicker } from "@/pages/draft/ui/conditions/FieldPicker"
import { ToolPicker } from "@/pages/draft/ui/editors/widgets/ToolPicker"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

import { openList } from "./support/select"

const STATUS = "enum[REGISTERED, ENGINEER_ASSIGNED, ISSUE_RESOLVED]"
const ISSUE = "enum[UNREACHABLE, SLOWDOWN]"

const TYPES = [
  {
    name: "acme.Check",
    fields: [
      { name: "can_raise", type: "bool" },
      { name: "issue", type: ISSUE },
    ],
  },
  {
    name: "acme.Ticket",
    fields: [
      { name: "detail", type: "string", title: "What was said" },
      { name: "issue", type: ISSUE },
    ],
  },
  {
    name: "acme.Update",
    fields: [
      { name: "status", type: STATUS },
      { name: "tracking_link", type: "string" },
    ],
  },
]

const VALUE_LABELS = new Map<string, Record<string, string>>([
  [STATUS, { ENGINEER_ASSIGNED: "Engineer on the case", ISSUE_RESOLVED: "Issue resolved" }],
  [ISSUE, { UNREACHABLE: "Unreachable", SLOWDOWN: "Slowdown problem" }],
])

/**
 * note_account → check; check's refusal → get_open (saves the open ticket) → done; check's
 * success → ask_detail (optional enrichment) → raise → wait → route.
 */
function flowSpec(): JsonObject {
  return {
    entry: "note_account",
    context: {
      account_id: { type: "string", source: "CUSTOMER" },
      check: { type: "acme.Check", source: "ENTERPRISE" },
      get_the_open_ticket: { type: "acme.Ticket", source: "ENTERPRISE" },
      extra: { type: "acme.Ticket", source: "ENTERPRISE" },
      update: { type: "acme.Update", source: "ENTERPRISE" },
      raise: { type: "string", source: "ENTERPRISE" },
    },
    nodes: {
      note_account: { type: "SET", set: { "ctx.account_id": "'1'" }, edges: { next: "check" } },
      check: {
        type: "FETCH",
        calls: { lookup: { tool: "x.check", save_as: "ctx.check" } },
        edges: { next: "enrich", "business_error.DUPLICATE": "get_open", error: "done" },
      },
      get_open: {
        type: "FETCH",
        calls: { lookup: { tool: "x.get", save_as: "ctx.get_the_open_ticket" } },
        edges: { next: "done", error: "done" },
      },
      enrich: {
        type: "FETCH",
        calls: { lookup: { tool: "x.extra", save_as: "ctx.extra", optional: true } },
        edges: { next: "raise", error: "raise" },
      },
      raise: { type: "ACT", save_as: "ctx.raise", edges: { confirmed: "wait", failed: "done" } },
      wait: {
        type: "WAIT_EVENT",
        save_as: "ctx.update",
        edges: { next: "route", timeout: "route" },
      },
      route: { type: "BRANCH", switch: "ctx.update.status", edges: { default: "done" } },
      loose: { type: "RESPOND", edges: { next: "done" } },
      done: { type: "COMPLETE", outcome: "DONE" },
    },
  }
}

describe("what is saved before a node (slotFlow)", () => {
  it("writes per exit, as the engine does", () => {
    expect(
      writesOf({
        node: nodeSpec("n", { type: "FETCH", calls: { a: { save_as: "ctx.a" } } }),
        label: "next",
      }).definite,
    ).toEqual(["a"])
    expect(
      writesOf({
        node: nodeSpec("n", { type: "FETCH", calls: { a: { save_as: "ctx.a" } } }),
        label: "error",
      }).definite,
    ).toEqual([])
    expect(
      writesOf({
        node: nodeSpec("n", { type: "FETCH", calls: { a: { save_as: "ctx.a", optional: true } } }),
        label: "next",
      }),
    ).toEqual({
      definite: [],
      maybe: ["a"],
    })
    expect(
      writesOf({ node: nodeSpec("n", { type: "ACT", save_as: "ctx.r" }), label: "confirmed" })
        .definite,
    ).toEqual(["r"])
    expect(
      writesOf({ node: nodeSpec("n", { type: "ACT", save_as: "ctx.r" }), label: "failed" })
        .definite,
    ).toEqual([])
    expect(
      writesOf({ node: nodeSpec("n", { type: "CHOOSE", save_as: "ctx.c" }), label: "choice.yes" })
        .definite,
    ).toEqual(["c"])
    expect(
      writesOf({
        node: nodeSpec("n", { type: "SET", set: { "ctx.a.b": "1", "ctx.c": "2" } }),
        label: "next",
      }).definite,
    ).toEqual(["a", "c"])
    expect(
      writesOf({ node: nodeSpec("n", { type: "SUBGRAPH", save_as: "ctx" }), label: "next" })
        .definite,
    ).toEqual([])
  })

  it("a value saved on a refusal path is never saved before the success path", () => {
    const flow = defined(slotFlowAt({ spec: flowSpec(), nodeId: "raise" }), "slot flow raise")

    expect(availabilityOf(flow, "account_id")).toBe("always")
    expect(availabilityOf(flow, "check")).toBe("always")
    expect(availabilityOf(flow, "get_the_open_ticket")).toBe("never")
    // An optional lookup, or one whose error exit also leads here, saves only sometimes.
    expect(availabilityOf(flow, "extra")).toBe("sometimes")
    // The node's own result comes after it.
    expect(availabilityOf(flow, "raise")).toBe("never")
  })

  it("a value saved on only one of two ways in is sometimes saved", () => {
    const flow = defined(slotFlowAt({ spec: flowSpec(), nodeId: "done" }), "slot flow done")

    // Every way in passes the first step.
    expect(availabilityOf(flow, "account_id")).toBe("always")
    expect(availabilityOf(flow, "get_the_open_ticket")).toBe("sometimes")
    // The check's error exit leads to done without the check's result.
    expect(availabilityOf(flow, "check")).toBe("sometimes")
  })

  it("follows guarded lists and loops; a node no start reaches has no answer", () => {
    const spec = flowSpec()
    const flows = slotFlows(spec)

    expect(availabilityOf(defined(flows.get("route"), "slot flow at route"), "update")).toBe(
      "sometimes",
    )
    expect(flows.has("loose")).toBe(false)
    expect(slotFlowAt({ spec, nodeId: "loose" })).toBeNull()
    const looped: JsonObject = {
      entry: "ask",
      nodes: {
        ask: { type: "COLLECT", save_as: "ctx.answer", edges: { next: "check" } },
        check: {
          type: "BRANCH",
          edges: { next: [{ when: "ctx.answer == 1", to: "ask" }, { to: "end" }] },
        },
        end: { type: "COMPLETE" },
      },
    }

    expect(
      availabilityOf(
        defined(slotFlowAt({ spec: looped, nodeId: "check" }), "slot flow check"),
        "answer",
      ),
    ).toBe("always")
    expect(
      availabilityOf(
        defined(slotFlowAt({ spec: looped, nodeId: "end" }), "slot flow end"),
        "answer",
      ),
    ).toBe("always")
    // The entry starts empty (as the linter treats it); the loop back may bring a value.
    expect(
      availabilityOf(
        defined(slotFlowAt({ spec: looped, nodeId: "ask" }), "slot flow ask"),
        "answer",
      ),
    ).toBe("sometimes")
  })
})

const vocabulary = { types: TYPES, valueLabels: VALUE_LABELS }

function scopeAt(nodeId: string) {
  const spec = flowSpec()

  return wordScope({
    scope: dataScope({ spec, namedTypes: TYPES }),
    spec,
    vocabulary,
    flow: slotFlowAt({ spec, nodeId }),
  })
}

describe("auto-fill only from the path", () => {
  const detail = { name: "detail", type: "string", required: true }
  const issue = { name: "issue", type: ISSUE, required: true }

  it("never offers a value saved on no path into the node", () => {
    const scope = scopeAt("raise")
    const found = candidatesFor({ input: detail, scope, spec: flowSpec() }).map((c) => c.path)

    expect(found).not.toContain("ctx.get_the_open_ticket.detail")
    // Offered, but saved on some paths only: left for the author.
    expect(found).toEqual(["ctx.extra.detail"])
    expect(autoValue({ input: detail, scope, spec: flowSpec() })).toBeNull()
  })

  it("picks a value saved on every path, and ranks it first", () => {
    const scope = scopeAt("raise")

    expect(candidatesFor({ input: issue, scope, spec: flowSpec() })[0]).toMatchObject({
      path: "ctx.check.issue",
      always: true,
    })
    expect(autoValue({ input: issue, scope, spec: flowSpec() })).toBe("ctx.check.issue")
    expect(
      autoFillInputs({ inputs: [detail, issue], current: {}, scope, spec: flowSpec() }),
    ).toEqual({
      detail: "",
      issue: "ctx.check.issue",
    })
  })

  it("without path information (a node not connected yet) it matches by name and type as before", () => {
    const spec = flowSpec()
    const scope = wordScope({
      scope: dataScope({ spec, namedTypes: TYPES }),
      spec,
      vocabulary,
      flow: null,
    })

    expect(candidatesFor({ input: detail, scope, spec }).map((c) => c.path)).toContain(
      "ctx.get_the_open_ticket.detail",
    )
  })

  it("labels an input with the catalog's title, else its name in words", () => {
    expect(inputLabel({ name: "detail", title: "What the customer said" }, humanise)).toBe(
      "What the customer said",
    )
    expect(inputLabel({ name: "account_id", title: null }, humanise)).toBe("Account ID")
  })
})

describe("fields and values in words", () => {
  it("names a saved item by what it holds", () => {
    expect(slotWords("get_the_ecc_case")).toBe("ECC case")
    expect(slotWords("wait_for_ticket_update")).toBe("Ticket update")
    expect(slotWords("check_repair_ticket")).toBe("Check repair ticket")
    expect(slotWords("account")).toBe("Account")
    expect(slotWords("get")).toBe("Get")
  })

  it("labels, groups and value labels; never a ctx path", () => {
    const scope = scopeAt("route")
    const status = defined(
      scope.find((s) => s.path === "ctx.update.status"),
      "scope item ctx.update.status",
    )

    expect(status).toMatchObject({
      label: "Update › Status",
      group: "Update",
      availability: "sometimes",
    })
    expect(status.valueLabels).toEqual({
      REGISTERED: "Registered",
      ENGINEER_ASSIGNED: "Engineer on the case",
      ISSUE_RESOLVED: "Issue resolved",
    })
    expect(scope.find((s) => s.path === "ctx.get_the_open_ticket.detail")?.label).toBe(
      "Open ticket › What was said",
    )
    expect(scope.find((s) => s.path === "conversation.contact.mobile")).toMatchObject({
      label: "The customer’s mobile number",
      group: "From the conversation",
    })

    for (const entry of scope) expect(entry.label).not.toMatch(/ctx\./)

    expect(labelOfPath(scope, "ctx.check.issue")).toBe("Check › Issue")
    expect(labelOfPath([], "ctx.get_the_ecc_case.stage")).toBe("ECC case › Stage")
  })

  it("values: the catalog label, else the code in words; yes/no for booleans", () => {
    expect(valueLabelsOf(ISSUE, vocabulary)).toEqual({
      UNREACHABLE: "Unreachable",
      SLOWDOWN: "Slowdown problem",
    })
    expect(valueLabelsOf("enum[ECC_CASE, OPEN]", vocabulary)).toEqual({
      ECC_CASE: "ECC case",
      OPEN: "Open",
    })
    expect(valueLabelsOf("bool", vocabulary)).toEqual({ true: "Yes", false: "No" })
    expect(valueLabelsOf("string", vocabulary)).toBeNull()
  })

  it("the field picker shows labels, groups by saved item, and hides what is not saved before the step", async () => {
    const scope = scopeAt("raise")

    render(
      createElement(FieldPicker, {
        value: "",
        fields: scope,
        onChange: () => {},
        label: "field",
        testId: "f",
      }),
    )
    const list = await openList(screen.getByTestId("f"))
    const options = within(list)
      .getAllByRole("option")
      .map((option) => option.textContent)

    expect(
      within(list)
        .getAllByRole("group")
        .map((group) => group.firstChild?.textContent),
    ).toContain("Check")
    expect(options).toContain("Check › Issue")
    expect(list.textContent).toContain("Extra › What was said (only on some paths)")
    expect(list.textContent).not.toContain("Open ticket")
    expect(list.textContent).toContain("More fields (")
    expect(options.filter((text) => text?.startsWith("ctx."))).toEqual([])
    cleanup()
    expect(optionText({ path: "ctx.a", type: "string", origin: "context" })).toBe("a · text")
  })

  it("a condition reads back with labels and value words", () => {
    const parsed = parseCondition(
      "ctx.update.status == 'ENGINEER_ASSIGNED' && ctx.check.can_raise == true",
    )

    if (!parsed.ok) throw new Error("parse")

    expect(describeCondition(parsed.condition, scopeAt("route"))).toBe(
      "Update › Status is “Engineer on the case” and Check › Can raise is “Yes”",
    )
    // Without the worded scope (the canvas cards), the old words.
    expect(describeCondition(parsed.condition)).toBe(
      "the update status is ENGINEER_ASSIGNED and the check can raise is yes",
    )
  })

  it("formula, parameter, helper and nothing are advanced ways of giving a value", () => {
    expect([...ADVANCED_MODES].toSorted()).toEqual(["formula", "helper", "param", "unknown"])
  })
})

describe("actions by title", () => {
  const tools = [
    {
      name: "crm.create_fault_case",
      package: "acme",
      op_class: "WRITE_RECONCILABLE",
      title: "Open a repair ticket",
      description: "Registers the ticket.",
      group: "Repairs",
    },
    {
      name: "crm.check_fault_case",
      package: "acme",
      op_class: "READ",
      title: "Check a ticket",
      group: "Repairs",
    },
    {
      name: "engine.counter.increment",
      package: "engine",
      op_class: "WRITE_IDEMPOTENT",
      title: "Add one to a count",
      group: "Counters",
    },
    { name: "orders.get_order_status", package: "order_system", op_class: "WRITE_IDEMPOTENT" },
  ]

  it("names systems and groups, and falls back to the operation in words", () => {
    expect(systemName("acme")).toBe("ACME")
    expect(systemName("engine")).toBe("Built-in")
    expect(systemName("order_system")).toBe("Order system")
    expect(toolChoice(defined(tools[0], "first tool"))).toEqual({
      value: "crm.create_fault_case",
      title: "Open a repair ticket",
      description: "Registers the ticket.",
      group: "ACME · Repairs",
      builtIn: false,
    })
    expect(toolChoice(defined(tools[3], "fourth tool"))).toMatchObject({
      title: "Get order status",
      group: "Order system",
    })
  })

  it("offers writes for an action and reads for a lookup", () => {
    expect(toolsFor("WRITE", tools).map((t) => t.name)).not.toContain("crm.check_fault_case")
    expect(toolsFor("READ", tools).map((t) => t.name)).toEqual(["crm.check_fault_case"])
  })

  it("searches by business words, never by code, and lists built-ins last", () => {
    const choices = toolsFor("WRITE", tools).map(toolChoice)

    expect(searchChoices(choices, "").map((g) => g.group)).toEqual([
      "ACME · Repairs",
      "Order system",
      "Built-in · Counters",
    ])
    expect(
      searchChoices(choices, "open repair").flatMap((g) => g.choices.map((c) => c.title)),
    ).toEqual(["Open a repair ticket"])
    expect(searchChoices(choices, "fault")).toEqual([])
  })

  it("the picker shows the title of the picked action and never its code", () => {
    const choices = toolsFor("WRITE", tools).map(toolChoice)
    const html = renderToStaticMarkup(
      createElement(ToolPicker, {
        value: "crm.create_fault_case",
        choices,
        onPick: () => {},
        testId: "t",
      }),
    )

    expect(html).toContain('value="Open a repair ticket"')
    expect(html).toContain('role="combobox"')
    expect(html).not.toContain(">crm.")
  })
})

describe("the split by how many items preset", () => {
  it('makes only "exactly 1"; otherwise covers the rest (no unfinished extra condition)', () => {
    const made = countRangeConditions("ctx.accounts")
    const [one] = made

    expect(made).toHaveLength(1)
    expect(one).toBe("size(ctx.accounts) == 1")
    expect(parseCondition(defined(one, "exactly-one condition"))).not.toBeNull()
  })

  it("offers only lists saved before the step, never local or never-saved ones", () => {
    const lists = countableFields([
      { path: "ctx.accounts", type: "list<acme.Account>", origin: "context" },
      { path: "ctx.gone", type: "list<acme.Account>", origin: "context", availability: "never" },
      { path: "ctx.item", type: "list<int>", origin: "local" },
      { path: "ctx.name", type: "string", origin: "context" },
    ])

    expect(lists.map((f) => f.path)).toEqual(["ctx.accounts"])
  })
})
