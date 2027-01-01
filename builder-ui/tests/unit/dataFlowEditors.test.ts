/**
 * Editors and data flow, the pure parts:
 *
 * - `entities/flow/model/slot-flow.ts`: a ready-made flow saved whole writes what it gives back on
 *   each outcome, so the account after "Find the customer's account" is saved again (restart_instance, diagnose_gpu_issue);
 * - `pages/draft/model/graph/local-checks.ts`: an extra button that goes nowhere and a detail
 *   nothing before the step fills are validation problems, in plain words with the detail's name;
 * - a new step's id in the working document (the false "Also used by <itself>");
 * - `entities/flow/model/conversation-end.ts`: "End the conversation";
 * - `details/details.ts`: a coded value in words first, "Say it in words";
 * - `entities/flow/model/story.ts`: cards name details, and a value in words reads as one detail;
 * - `pages/chat/model/chat-status.ts namedReason`: the chat's stop reason by the detail's name.
 */
import { describe, expect, it } from "vitest"

import {
  CONVERSATION_END,
  CONVERSATION_END_OUTCOME,
  conversationEndConfig,
  isConversationEnd,
  offersConversationEnd,
} from "@/entities/flow/model/conversation-end"
import { dataScope } from "@/entities/flow/model/data-scope"
import {
  codedDetails,
  insertableDetails,
  sayInWords,
  type DetailType,
} from "@/entities/flow/model/details/details"
import { wordsSource } from "@/entities/flow/model/details/template"
import { plainDiagnostic } from "@/entities/flow/model/plain-errors"
import { wordScope } from "@/entities/flow/model/scope-words"
import {
  availabilityOf,
  flowFacts,
  flowRefsOf,
  outputsByOutcome,
  slotFlowAt,
  writesOf,
} from "@/entities/flow/model/slot-flow"
import { nodeSpec } from "@/entities/flow/model/spec"
import { plainTemplate, storyDoc, NO_VOCABULARY } from "@/entities/flow/model/story"
import { templateById } from "@/features/start-workflow/config/templates"
import {
  buildFromTemplate,
  type PublishedPart,
} from "@/features/start-workflow/model/build-template"
import { namedReason } from "@/pages/chat/model/chat-status"
import { autoValue } from "@/pages/draft/model/editors/autofill/auto-inputs"
import {
  localProblems,
  slotsRead,
  unfilledDetails,
  unfilledSlotsAt,
  unwiredButtons,
  UNFILLED_DETAIL,
  UNWIRED_BUTTON,
} from "@/pages/draft/model/graph/local-checks"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

import { editorCatalogFixture } from "./editorFixtures"
import { graphFixture, graphFixtures } from "./fixtures"
import { objectAt } from "./support/json"

const { subgraphs, types } = editorCatalogFixture()
const SUBGRAPHS: readonly PublishedPart[] = subgraphs
const TYPES: readonly DetailType[] = types

/** Facts with every stored flow's document loaded. */
function allFacts() {
  const documents = new Map(graphFixtures().map((g) => [`${g.graph_id}@${g.version}`, g.spec]))

  return flowFacts(SUBGRAPHS, documents)
}

describe("a ready-made flow saves what it gives back on its outcomes", () => {
  it("reads outputs per outcome from the flow’s Finish cards, as the engine does", () => {
    const outputs = outputsByOutcome(graphFixture("find_account").spec)

    expect(outputs.get("FOUND")).toEqual(["account", "checked"])
    expect(outputs.get("NOT_FOUND")).toEqual(["checked"])
    expect(flowRefsOf(graphFixture("restart_instance").spec)).toEqual(["find_account@1"])
  })

  it("writes them on the outcome edge, only that outcome’s", () => {
    const node = nodeSpec("n", { type: "SUBGRAPH", graph: "find_account@1", save_as: "ctx" })
    const facts = allFacts()

    expect(writesOf({ node, label: "FOUND", facts }).definite).toEqual(["account", "checked"])
    expect(writesOf({ node, label: "NOT_FOUND", facts }).definite).toEqual(["checked"])
    // Before the flow's document is loaded: its declared outputs, as "sometimes".
    const declaredOnly = flowFacts(SUBGRAPHS, new Map())

    expect(writesOf({ node, label: "FOUND", facts: declaredOnly })).toEqual({
      definite: [],
      maybe: ["account", "checked"],
    })
    // No facts at all: as before.
    expect(writesOf({ node, label: "FOUND" }).definite).toEqual([])
  })

  for (const [graph, after] of [
    ["restart_instance", "load_instances"],
    ["diagnose_gpu_issue", "load_instances"],
  ] as const) {
    it(`${graph}: the account is saved on every path after "Find the customer's account"`, () => {
      const spec = graphFixture(graph).spec
      const facts = allFacts()

      // Before the fix: never saved (the regression).
      expect(
        availabilityOf(
          defined(slotFlowAt({ spec, nodeId: after }), `slot flow at ${after}`),
          "account",
        ),
      ).toBe("never")
      expect(
        availabilityOf(
          defined(slotFlowAt({ spec, nodeId: after, facts }), `slot flow at ${after}`),
          "account",
        ),
      ).toBe("always")
      // The "not found" path says how it checked but no account.
      const notFound = defined(
        slotFlowAt({ spec, nodeId: "done_no_account", facts }),
        "slot flow done_no_account",
      )

      expect(availabilityOf(notFound, "account")).toBe("never")
      expect(availabilityOf(notFound, "checked")).toBe("always")
    })

    it(`${graph}: the account ID fills itself again after "Find the customer's account"`, () => {
      const spec = graphFixture(graph).spec
      const scope = wordScope({
        scope: dataScope({ spec, namedTypes: TYPES }),
        spec,
        vocabulary: { types: TYPES, valueLabels: new Map() },
        flow: slotFlowAt({ spec, nodeId: after, facts: allFacts() }),
      })

      expect(
        autoValue({ input: { name: "account_id", type: "string", required: true }, scope, spec }),
      ).toBe("ctx.account.account_id")
    })
  }
})

describe('"Report a problem" fills the account ID from its identify flow', () => {
  it("the ticket action’s account ID is the identified account’s, automatically", () => {
    // The template takes the published part whose title says it identifies the customer.
    const identify = {
      ...defined(
        SUBGRAPHS.find((s) => s.ref === "find_account@1"),
        "subgraph find_account@1",
      ),
      title: "Identify the customer's account",
    }

    const spec = buildFromTemplate({
      template: defined(templateById("report_problem"), "template report_problem"),
      graphId: "report_problem_e2e",
      kind: "ROOT",
      about: { name: "Report", phrases: ["my GPU is slow"] },
      intentId: undefined,
      parts: [identify],
    })
    const flow = defined(
      slotFlowAt({ spec, nodeId: "open_ticket", facts: allFacts() }),
      "slot flow open_ticket",
    )

    expect(availabilityOf(flow, "account")).toBe("always")
    const scope = wordScope({
      scope: dataScope({ spec, namedTypes: TYPES }),
      spec,
      vocabulary: { types: TYPES, valueLabels: new Map() },
      flow,
    })

    expect(
      autoValue({ input: { name: "account_id", type: "string", required: true }, scope, spec }),
    ).toBe("ctx.account.account_id")
  })
})

/** A small main workflow: a remembered account ID read by a question nothing before it fills. */
function reportOutage(): JsonObject {
  return {
    graph: { id: "report_outage", version: 1, kind: "ROOT" },
    entry: "ask_issue",
    context: {
      account_id: { type: "string", source: "COMPUTED" },
      issue: { type: "string", source: "CUSTOMER" },
    },
    responses: {
      ask_issue_prompt: { mode: "TEMPLATE", text: { en: { default: "Slow or unreachable?" } } },
      main_menu_label: { mode: "TEMPLATE", text: { en: { default: "Main menu" } } },
      right_one: {
        mode: "TEMPLATE",
        text: { en: { default: "We found account {{ ctx.account_id }}. Is this the right one?" } },
      },
      note: {
        mode: "TEMPLATE",
        text: {
          en: {
            default: "{% if ctx.account_id is defined %}Account: {{ ctx.account_id }}{% endif %}",
          },
        },
      },
    },
    nodes: {
      ask_issue: {
        type: "CHOOSE",
        prompt: "ask_issue_prompt",
        choices: ["slow", "unreachable"],
        save_as: "ctx.issue",
        extra_options: [{ id: "main_menu", label: "main_menu_label" }],
        edges: { next: "right_one" },
      },
      right_one: { type: "CONFIRM", prompt: "right_one", edges: { yes: "handoff", no: "handoff" } },
      handoff: { type: "HANDOFF", summary: "note", edges: { release: "done" } },
      done: { type: "COMPLETE", outcome: "DONE" },
    },
  }
}

describe("builder checks: plain validation problems", () => {
  it("an extra button that goes nowhere is a problem, in plain words", () => {
    const [found] = unwiredButtons(reportOutage())

    expect(found).toMatchObject({
      code: UNWIRED_BUTTON,
      severity: "error",
      yaml_path: "nodes.ask_issue.extra_options.0",
    })
    const names = new Map([["ask_issue", "Ask: Slow or unreachable?"]])

    expect(
      plainDiagnostic({ d: defined(found, "unwired button problem"), source: null, names })
        .sentence,
    ).toBe(
      "The “Main menu” button goes nowhere: say where it goes (another step, or “End the conversation”).",
    )
    const wired = reportOutage()

    const wiredNodes = objectAt(wired.nodes, "nodes")

    wiredNodes.ask_issue = {
      ...objectAt(wiredNodes.ask_issue, "ask_issue"),
      edges: { next: "right_one", "option.main_menu": "done" },
    }
    expect(unwiredButtons(wired)).toEqual([])
  })

  it("a detail nothing before the step fills is a problem named by the detail, never the slot", () => {
    const found = unfilledDetails({
      spec: reportOutage(),
      facts: undefined,
      nameOf: () => "Account ID",
    })

    expect(found).toHaveLength(1)
    expect(found[0]).toMatchObject({ code: UNFILLED_DETAIL, yaml_path: "nodes.right_one.prompt" })
    const names = new Map([["right_one", "Ask: We found account ‹Account ID›…"]])
    const sentence = plainDiagnostic({
      d: defined(found[0], "unfilled detail problem"),
      source: null,
      names,
    }).sentence

    expect(sentence).toBe(
      "“Account ID” is used here, but no step before this one fills it: add a lookup before it.",
    )
    expect(sentence).not.toMatch(/ctx|account_id/)
    // The agent note reads it only "when known": not a problem.
    expect(
      slotsRead("{% if ctx.account_id is defined %}Account: {{ ctx.account_id }}{% endif %}"),
    ).toEqual([])
    expect(unfilledSlotsAt({ spec: reportOutage(), nodeId: "right_one" })).toEqual(
      new Set(["account_id"]),
    )
  })

  it("a lookup before the step clears it", () => {
    const spec = reportOutage()
    const nodes = objectAt(spec.nodes, "nodes")

    nodes.look_up_account = {
      type: "FETCH",
      calls: { past: { tool: "x.y", save_as: "ctx.account_id" } },
      edges: { next: "right_one" },
    }
    objectAt(nodes.ask_issue, "ask_issue").edges = {
      next: "look_up_account",
      "option.main_menu": "done",
    }
    expect(localProblems({ spec, facts: allFacts() })).toEqual([])
  })

  it("finds nothing in the stored workflows when the flows are known (no false alarms)", () => {
    for (const g of graphFixtures())
      expect(unfilledDetails({ spec: g.spec, facts: allFacts() }), g.graph_id).toEqual([])

    // Without the flows' outputs the detail check is not run at all.
    expect(localProblems({ spec: graphFixture("restart_instance").spec, facts: null })).toEqual(
      unwiredButtons(graphFixture("restart_instance").spec),
    )
  })
})

describe('"End the conversation"', () => {
  it("is one shared ending with a fixed outcome, in main workflows only", () => {
    expect(conversationEndConfig()).toEqual({
      type: "COMPLETE",
      title: "Conversation ended",
      outcome: CONVERSATION_END_OUTCOME,
    })
    expect(CONVERSATION_END).toBe("conversation_ended")
    expect(offersConversationEnd({ graph: { kind: "ROOT" } })).toBe(true)
    expect(offersConversationEnd({})).toBe(true)
    expect(offersConversationEnd({ graph: { kind: "SUBGRAPH" } })).toBe(false)
    expect(isConversationEnd({ id: "conversation_ended", type: "COMPLETE" })).toBe(true)
    expect(
      isConversationEnd({
        id: "done",
        type: "COMPLETE",
        config: { outcome: CONVERSATION_END_OUTCOME },
      }),
    ).toBe(true)
    expect(isConversationEnd({ id: "conversation_ended", type: "RESPOND" })).toBe(false)
  })
})

const STATUS_TYPES: DetailType[] = [
  {
    name: "acme.Update",
    fields: [
      {
        name: "status",
        type: "enum[ENGINEER_ASSIGNED, ISSUE_RESOLVED]",
        enum_labels: {
          ENGINEER_ASSIGNED: "Engineer assigned",
          ISSUE_RESOLVED: "Issue resolved",
        },
      },
    ],
  },
]
const STATUS_SPEC: JsonObject = { context: { update: { type: "acme.Update" } } }

describe("the update's status in words", () => {
  it("offers the words first, and the code second, named so", () => {
    const names = insertableDetails({ spec: STATUS_SPEC, types: STATUS_TYPES }).map((i) => i.name)

    expect(names.slice(0, 2)).toEqual(["Update › Status (in words)", "Update › Status (as a code)"])
  })

  it("finds a status shown as a code and says it in words", () => {
    const items = insertableDetails({ spec: STATUS_SPEC, types: STATUS_TYPES })
    const text = "Update: {{ ctx.update.status }}."
    const [coded] = codedDetails(text, items)

    expect(coded).toMatchObject({
      path: "ctx.update.status",
      name: "Update › Status",
      example: "ENGINEER_ASSIGNED",
    })
    const { path, words } = defined(coded, "detail shown as a code")
    const fixed = sayInWords({ text, path, words })

    expect(fixed).toBe(
      `Update: ${wordsSource("ctx.update.status", { ENGINEER_ASSIGNED: "Engineer assigned", ISSUE_RESOLVED: "Issue resolved" })}.`,
    )
    expect(codedDetails(fixed, items)).toEqual([])
    // A formatted value is left alone.
    expect(codedDetails("{{ ctx.update.status | lower }}", items)).toEqual([])
  })

  it("a card reads a value in words as one detail, not every label", () => {
    const fixed = `Update: ${wordsSource("ctx.update.status", { A: "Assigned", B: "Resolved" })}.`

    expect(plainTemplate(fixed)).toBe("Update: ‹update status›.")
  })
})

describe("details by name on cards and in the test chat", () => {
  it("cards use the detail’s name, never the slot", () => {
    const doc = storyDoc(reportOutage(), NO_VOCABULARY)

    expect(
      plainTemplate("We found account {{ ctx.account_id }} from your last chat.", doc.detailName),
    ).toBe("We found account ‹account ID› from your last chat.")
  })

  it("the chat's stop reason names the detail and says step", () => {
    expect(
      namedReason(
        "The question could not be written: it reads “account_id”, which has no value here.",
        reportOutage(),
      ),
    ).toBe("The question could not be written: it reads “Account ID”, which has no value here.")
    expect(namedReason("This node has no next step for the way it finished.", reportOutage())).toBe(
      "This step has no next step for the way it finished.",
    )
    // Not a detail of this workflow: unchanged.
    expect(namedReason("it reads “item”", reportOutage())).toBe("it reads “item”")
  })
})
