/**
 * Validation in one pass with one count and named subjects, the first test chat's real
 * reason, a real "Report a problem" template, the test editor's leftovers, and the last codes.
 */
import { describe, expect, it } from "vitest"

import { authorChannels, isInternalChannel } from "@/entities/flow/model/channels"
import { chipLabel } from "@/entities/flow/model/details/details"
import { parseTemplate } from "@/entities/flow/model/details/template"
import {
  anchorFindings,
  countWords,
  findingCounts,
  structureOnly,
} from "@/entities/flow/model/findings"
import { diagnosticsHighlight, highlightTally, tallyWords } from "@/entities/flow/model/highlight"
import { NODE_TYPES } from "@/entities/flow/model/node-types"
import {
  nodeFieldPath,
  plainDiagnostic,
  type FindingWords,
} from "@/entities/flow/model/plain-errors"
import { previewInvalid } from "@/entities/release/model/refusals"
import { newScenario } from "@/entities/scenario/model/scenario"
import {
  ACTION_PLACEHOLDER_NOTE,
  isActionPlaceholderNote,
  templateById,
} from "@/features/start-workflow/config/templates"
import {
  buildFromTemplate,
  identifyPart,
  withReadyMadeParts,
  type PublishedPart,
} from "@/features/start-workflow/model/build-template"
import { fieldLabelOf, findingWordsFor } from "@/pages/draft/model/editors/finding-words"
import { fieldSelectors } from "@/pages/draft/model/focus-field"
import { tapText, tapValue } from "@/pages/draft/model/tests/taps"
import { heardFrom, madeFor } from "@/pages/draft/model/tests/world"
import { validationVerdict } from "@/pages/draft/model/verdict"
import { NODE_EDITORS } from "@/pages/draft/ui/editors/registry"
import type { ToolOut } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import { isOneOf } from "@/shared/lib/guards"
import type { JsonObject } from "@/shared/lib/json"

import { objectAt } from "./support/json"

const RAISE: ToolOut = {
  name: "crm.raise",
  package: "crm",
  op_class: "WRITE_IDEMPOTENT",
  inputs: [
    { name: "account_id", type: "string", required: true, title: "Account ID" },
    { name: "detail", type: "string", required: true, title: "What the customer said" },
  ],
  output: "crm.Ticket",
  readiness: {},
  title: "Raise a ticket",
  callbacks: [{ source: "crm.ticket_updates", reference: "ticket_no" }],
}

const SPEC: JsonObject = {
  nodes: {
    raise: { type: "ACT", tool: "crm.raise", input: { account_id: "", detail: "" }, edges: {} },
    tell: { type: "INFORM", message: "tell_msg", edges: { next: "done" } },
    deaccount_ide: { type: "DECIDE", policy: "pick", save_as: "ctx.d", edges: {} },
    ask: { type: "COLLECT", prompt: "ask_msg", retry_prompts: ["retry_msg"], edges: {} },
    done: { type: "COMPLETE", outcome: "DONE" },
  },
  responses: {
    tell_msg: {
      mode: "TEMPLATE",
      text: { en: { default: "Resolved {{ ctx.ticket.ticket_number }}" } },
    },
    left_over: { mode: "TEMPLATE", text: { en: { default: "An old message nobody uses" } } },
  },
}

const words: FindingWords = findingWordsFor({ spec: SPEC, tools: [RAISE] })
const say = (
  code: string,
  message: string,
  yaml_path: string,
  severity: "error" | "warning" = "error",
) =>
  plainDiagnostic({
    d: { code, message, yaml_path, severity },
    source: null,
    names: new Map([["raise", "Raise the ticket"]]),
    words,
  }).sentence

describe("findings name their subject", () => {
  it("names the field an empty value belongs to, by the catalog title", () => {
    expect(
      say(
        "V005",
        "expression '': syntax error at column 1 (column 1)",
        "nodes.raise.input.account_id",
      ),
    ).toBe("‘Account ID’ still needs a value: choose where it comes from.")
    expect(
      fieldLabelOf({ spec: SPEC, tools: [RAISE], nodeId: "raise", path: ["input", "detail"] }),
    ).toBe("What the customer said")
    expect(
      fieldLabelOf({
        spec: SPEC,
        tools: [RAISE],
        nodeId: "ask",
        path: ["prompt"],
        fieldsOf: (type) => (isOneOf(NODE_TYPES, type) ? NODE_EDITORS[type].fields : []),
      }),
    ).toBe(NODE_EDITORS.COLLECT.fields.find((f) => f.path[0] === "prompt")?.label ?? null)
  })

  it('words the way customers start it, never "a main graph needs intents"', () => {
    const sentence = say("V013", "intent 'X' needs at least one example", "intents[0]")

    expect(sentence).toBe(
      "Add at least one thing a customer might say to start this (Settings → How customers start this).",
    )
    expect(say("V013", "a ROOT graph must declare intents", "graph.kind")).toContain(
      "put it on the main menu",
    )
    expect(say("V013", "a SUBGRAPH must declare an interface", "graph.kind")).toContain(
      "add a Finish card",
    )
  })

  it('names a list question with no answers, never "the shape the engine expects"', () => {
    expect(
      say(
        "V001",
        "CHOOSE needs 'options', 'option_id' and 'option_label', or 'choices'",
        "nodes.raise",
      ),
    ).toBe("‘Raise the ticket’ needs at least one answer.")
    expect(say("V001", "something odd", "nodes.raise.input.account_id")).toBe(
      "‘Account ID’ is not filled in correctly.",
    )
  })

  it("names a rules table by the card that uses it, never \"Policy '…'\"", () => {
    const [anchored] = anchorFindings(
      [
        {
          code: "V010",
          message: "policy 'pick' has no on_unknown",
          yaml_path: "policies.pick",
          severity: "error" as const,
        },
      ],
      SPEC,
    )

    const policyFinding = defined(anchored, "finding anchored on the policy step")

    expect(policyFinding.yaml_path).toBe("nodes.deaccount_ide.policy")
    const sentence = plainDiagnostic({
      d: policyFinding,
      source: null,
      names: new Map([["deaccount_ide", "Pick follow up"]]),
      words,
    }).sentence

    expect(sentence).toBe(
      "‘Pick follow up’ needs a rule for when information is missing (an “If data is missing” row).",
    )
    expect(sentence).not.toMatch(/Policy/)
  })

  it("names what nothing uses, and the message a missing detail is read by", () => {
    expect(
      say("V031", "param 'ticket_window' is not used", "params.ticket_window", "warning"),
    ).toBe(
      "The shared setting ‘Ticket window’ is not used by any card: remove it, or use it on a card.",
    )
    expect(say("V031", "response 'left_over' is not used", "responses.left_over", "warning")).toBe(
      "The message “An old message nobody uses” is not used by any card: remove it, or use it on a card.",
    )
    const [moved] = anchorFindings(
      [
        {
          code: "V026",
          severity: "warning" as const,
          yaml_path: "responses.tell_msg.text.en.default",
          message:
            "template reads 'ctx.ticket.ticket_number', but gpucloud.Ticket has no field 'ticket_number'",
        },
      ],
      SPEC,
    )

    const messageFinding = defined(moved, "finding moved to the message")

    expect(messageFinding.yaml_path).toBe("nodes.tell.message")
    expect(
      plainDiagnostic({
        d: messageFinding,
        source: null,
        names: new Map([["tell", "Tell resolved"]]),
        words,
      }).sentence,
    ).toBe(
      "The message of ‘Tell resolved’ uses ‘Ticket › Ticket number’, which a saved ‘Ticket’ does not have: pick a detail it has.",
    )
  })

  it("moves a retry message finding to its card, and leaves an unused one where it is", () => {
    const found = anchorFindings(
      [
        { code: "V029", message: "empty", yaml_path: "responses.retry_msg", severity: "error" },
        {
          code: "V031",
          message: "response 'left_over' is not used",
          yaml_path: "responses.left_over",
          severity: "warning",
        },
      ],
      SPEC,
    )

    expect(found.map((d) => d.yaml_path)).toEqual([
      "nodes.ask.retry_prompts[0]",
      "responses.left_over",
    ])
    expect(nodeFieldPath("nodes.ask.retry_prompts[0]")).toEqual(["retry_prompts", 0])
  })
})

describe("one count everywhere", () => {
  const diagnostics = [
    {
      code: "V005",
      severity: "error" as const,
      message: "x",
      yaml_path: "nodes.raise.input.account_id",
    },
    { code: "V031", severity: "warning" as const, message: "x", yaml_path: "params.a" },
    { code: "V031", severity: "warning" as const, message: "x", yaml_path: "nodes.tell.message" },
  ]

  it("counts things to fix and suggestions apart, in the same words", () => {
    expect(findingCounts(diagnostics)).toEqual({ errors: 1, warnings: 2 })
    expect(countWords({ errors: 1, warnings: 2 })).toBe("1 thing to fix · 2 suggestions")
    expect(countWords({ errors: 0, warnings: 1 })).toBe("1 suggestion")
    expect(validationVerdict({ errors: 0, warnings: 1 })).toBe("✓ Ready · 1 suggestion")
    expect(validationVerdict({ errors: 0, warnings: 1 })).not.toContain("nothing to fix")
    expect(validationVerdict({ errors: 3, warnings: 0 })).toBe("✗ 3 things to fix")
  })

  it("gives the canvas badge the verdict’s numbers, workflow-wide findings included", () => {
    const highlight = diagnosticsHighlight(diagnostics)

    expect(highlightTally(highlight)).toEqual({ errors: 1, warnings: 2 })
    expect(tallyWords(highlightTally(highlight))).toBe("1 to fix · 2 suggestions")
  })

  it("knows when only the structure was checked", () => {
    expect(structureOnly([{ code: "V001", severity: "error" }])).toBe(true)
    expect(
      structureOnly([
        { code: "V001", severity: "error" },
        { code: "V004", severity: "error" },
      ]),
    ).toBe(false)
    expect(structureOnly([])).toBe(false)
  })
})

describe("a finding opens its field", () => {
  it("looks for the deepest field marker first", () => {
    expect(fieldSelectors(["input", "account_id"])).toEqual([
      '[data-testid="field-input-row-account_id"]',
      '[data-field="input.account_id"]',
      '[data-testid="field-input.account_id"]',
      '[data-field="input"]',
      '[data-testid="field-input"]',
    ])
  })
})

const name = (id: string) => ({ raise: "Raise the ticket" })[id] ?? id

describe("a refused first test chat says the real reason", () => {
  it("asks for a phrase, with Settings to fix it", () => {
    const why = previewInvalid(
      [{ code: "V013", message: "intent 'X' needs at least one example", yaml_path: "intents[0]" }],
      name,
    )

    expect(why.title).toBe("Customers have no way to start it yet")
    expect(why.fix).toEqual({ kind: "settings", label: "Open “How customers start this”" })
    expect(`${why.title} ${why.meaning} ${why.action}`).not.toMatch(/sent twice|named below/)
  })

  it("names the card of a write-safety refusal", () => {
    const why = previewInvalid(
      [
        {
          code: "V009",
          message: "ACT node 'raise' has no idempotency_key",
          yaml_path: "nodes.raise",
        },
      ],
      name,
    )

    expect(why.title).toBe("An action could be sent twice")
    expect(why.action).toContain("‘Raise the ticket’")
    expect(why.fix).toEqual({ kind: "node", node: "raise", label: "Open ‘Raise the ticket’" })
  })
})

describe('"Report a problem and raise a ticket" is real', () => {
  const identify: PublishedPart = {
    ref: "identify_account@1",
    graph_id: "identify_account",
    version: 1,
    title: "Identify the customer's account",
    outputs: [
      { name: "account", type: "x.Account" },
      { name: "assurance", type: "enum[L0, L1, L2]" },
    ],
    outcomes: ["IDENTIFIED", "NOT_IDENTIFIED"],
  }
  const template = defined(templateById("report_problem"), "template report_problem")

  it("leaves the ticket action for the author to pick, with no counter", () => {
    const doc = buildFromTemplate({
      template,
      graphId: "g",
      kind: "ROOT",
      about: { name: "G", phrases: ["help"] },
    })
    const nodes = objectAt(doc.nodes, "nodes")

    expect(nodes.open_ticket).toMatchObject({
      type: "ACT",
      title: "Raise a ticket",
      description: ACTION_PLACEHOLDER_NOTE,
    })
    expect(objectAt(nodes.open_ticket, "open_ticket").tool).toBeUndefined()
    expect(JSON.stringify(doc)).not.toMatch(/engine\.counter|ticket_window/)
    expect(isActionPlaceholderNote(ACTION_PLACEHOLDER_NOTE)).toBe(true)
    expect(
      isActionPlaceholderNote(
        "A stand-in that counts the request: pick your system's action here.",
      ),
    ).toBe(true)
    expect(isActionPlaceholderNote("My own note")).toBe(false)
  })

  it("identifies the customer with the published identify flow when there is one", () => {
    expect(identifyPart([{ ...identify, version: 2 }, identify])?.version).toBe(2)
    expect(
      identifyPart([{ ...identify, title: "Collect feedback", outcomes: ["DONE"] }]),
    ).toBeNull()
    const doc = buildFromTemplate({
      template,
      graphId: "g",
      kind: "ROOT",
      about: { name: "G", phrases: ["help"] },
      intentId: undefined,
      parts: [identify],
    })
    const nodes = objectAt(doc.nodes, "nodes")

    expect(Object.keys(nodes)[0]).toBe("identify_customer")
    expect(nodes.identify_customer).toEqual({
      type: "SUBGRAPH",
      title: "Identify the customer",
      graph: "identify_account@1",
      input: {},
      save_as: "ctx",
      edges: { IDENTIFIED: "ask_problem", NOT_IDENTIFIED: "reply_not_found" },
    })
    expect(nodes.remember_customer).toBeUndefined()
    expect(nodes.reply_not_found).toMatchObject({ type: "RESPOND", edges: { next: "done" } })
    const context = objectAt(doc.context, "context")

    expect(context.account).toEqual({ type: "x.Account", source: "COMPUTED" })
    expect(context.reference).toBeUndefined()
    expect(context.problem_detail).toBeDefined()
    expect(objectAt(doc.responses, "responses").identify_customer).toBeUndefined()
  })

  it("keeps its own cards when no identify flow is published, and other templates untouched", () => {
    const body = structuredClone(template.body)

    expect(withReadyMadeParts({ body, template, parts: [] })).toBe(body)
    const yesNo = defined(templateById("yes_no"), "template yes_no")

    expect(withReadyMadeParts({ body: yesNo.body, template: yesNo, parts: [identify] })).toBe(
      yesNo.body,
    )
  })
})

describe("the test editor", () => {
  it("shows a tap by its words and stores the button", () => {
    const options = [
      { value: "yes", label: "Yes" },
      { value: "choice.slowdown_problem", label: "Slowdown problem" },
    ]

    expect(tapText("yes", options)).toBe("Yes")
    expect(tapText("menu.OPEN_TICKET", [])).toBe("Open ticket")
    expect(tapValue("slowdown problem", options)).toBe("choice.slowdown_problem")
    expect(tapValue("YES", options)).toBe("yes")
    expect(tapValue("something else", options)).toBe("something else")
  })

  it("starts a test made by hand where customers are", () => {
    expect(newScenario({ existing: [], spec: undefined, channel: "WEB" })).toMatchObject({
      contact: { channel: "WEB" },
    })
    expect(newScenario({ existing: [] })).not.toHaveProperty("contact")
    expect(authorChannels(["WEB", "cli", "WHATSAPP"])).toEqual(["WEB", "WHATSAPP"])
    expect(isInternalChannel("CLI")).toBe(true)
  })

  it("offers this workflow’s system updates and test data", () => {
    const spec: JsonObject = {
      intents: [{ id: "REPORT" }],
      nodes: {
        raise: { type: "ACT", tool: "crm.raise" },
        wait: { type: "WAIT_EVENT", source: "crm.other_updates" },
      },
    }

    expect(heardFrom(spec, [RAISE]).toSorted()).toEqual(["crm.other_updates", "crm.ticket_updates"])
    const fixtures = [
      { id: "quota", title: "Quota", covers: { intents: ["QUOTA"], tools: ["quota.request"] } },
      { id: "instance", title: "Instance", covers: { intents: ["REPORT"], tools: [] } },
      { id: "plain", title: "Plain" },
    ]

    expect(madeFor(fixtures, spec)).toEqual(["instance"])
    expect(madeFor(fixtures.slice(0, 1), spec)).toEqual(["quota"])
  })
})

describe("the last codes", () => {
  it('reads a lookup of answer labels as its labels, never "a calculated value"', () => {
    const [part] = parseTemplate("{{ {'1': '1 - Hard', '2': '2', '5': '5 - Very easy'}[item] }}")

    expect(chipLabel({ part: defined(part, "label lookup part"), spec: {}, types: [] })).toBe(
      "1 - Hard / 2 / 5 - Very easy",
    )
    const [formula] = parseTemplate("{{ ctx.a + 1 }}")

    expect(chipLabel({ part: defined(formula, "formula part"), spec: {}, types: [] })).toBe(
      "a value worked out by a formula",
    )
  })

  it("has a Guide summary in card words for every card", () => {
    for (const editor of Object.values(NODE_EDITORS)) {
      expect(editor.summary, editor.type).not.toMatch(
        /ACT protocol|\bsink\b|\bREAD\b|\bctx\b|Traverse|SLA|idempotent/,
      )
    }
  })
})
