/**
 * Node panels in plain words. The pure parts behind them: refusal reasons from the tool
 * catalog as exit rows, inputs filled in by themselves, duplicate prevention, COLLECT presets,
 * answers typed as labels (values generated, routed by a hidden split), results saved
 * automatically, waits wired from the action, DECIDE's rules typed by their values, plain
 * words for codes and exits, value modes that fit the input. Rendering: the FETCH panel offers
 * the eight refusal reasons as rows, the CHOOSE panel one row per answer.
 */
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"

import type { EditorCatalog } from "@/entities/flow/api/editor-catalog"
import { formsOf } from "@/entities/flow/model/catalog"
import type { ScopeEntry } from "@/entities/flow/model/data-scope"
import { nodePropertiesOf } from "@/entities/flow/model/document"
import type { OutgoingLabel } from "@/entities/flow/model/outgoing"
import { plainDiagnostic, plainExpression } from "@/entities/flow/model/plain-errors"
import { humanise, plainPath, slugOf, uniqueId } from "@/entities/flow/model/plain-words"
import {
  callbacksOf,
  eventKeyRef,
  linkForWait,
  linksOfAct,
  updateLinks,
  upstreamOf,
} from "@/entities/flow/model/status-updates"
import { NO_VOCABULARY, storyDoc, storyOf } from "@/entities/flow/model/story"
import {
  answerId,
  chooseExitLabels,
  pruneAnswerExits,
  readAnswers,
  readLabelsTemplate,
  writeAnswers,
} from "@/pages/draft/model/editors/answers/answers"
import {
  autoFillInputs,
  autoValue,
  candidatesFor,
} from "@/pages/draft/model/editors/autofill/auto-inputs"
import {
  autoSlotName,
  withRememberedSlots,
  withSavedSlots,
  withSaveTarget,
} from "@/pages/draft/model/editors/autofill/save-slot"
import { rememberedKey } from "@/pages/draft/model/editors/autofill/save-slot"
import {
  commonType,
  newPolicy,
  policyIdFor,
  withInferredTypes,
} from "@/pages/draft/model/editors/decide/rules"
import { coversAll, withCoveredDefault } from "@/pages/draft/model/editors/edges/branch-model"
import { exitWords } from "@/pages/draft/model/editors/exits/plain-exits"
import {
  declaredCodes,
  handledCount,
  reasonLabel,
  refusalReasons,
} from "@/pages/draft/model/editors/exits/reasons"
import { messageText, withMessageText } from "@/pages/draft/model/editors/inline/message"
import { agentNote } from "@/pages/draft/model/editors/nodes/handoff-note"
import { deriveWait, hintsFor, payloadType } from "@/pages/draft/model/editors/waits/derive"
import {
  defaultKey,
  keyChoices,
  waitKeyFixFor,
  withWaitKey,
} from "@/pages/draft/model/graph/wait-key"
import {
  applyCollectPreset,
  collectPreset,
  COLLECT_PRESETS,
  DEFAULT_TRIES,
  matchCollectPreset,
} from "@/pages/draft/model/values/collect-presets"
import { modesFor } from "@/pages/draft/model/values/value-mode"
import { NodeEditorPanel } from "@/pages/draft/ui/editors/NodeEditorPanel"
import type { EventSourceOut, NamedTypeOut, ToolOut } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject } from "@/shared/lib/json"

import { editorCatalogFixture } from "./editorFixtures"
import { catalogFixture } from "./fixtures"

/** The restart operations as a catalog lists them. */
const CHECK: ToolOut = {
  name: "instances.check_restart",
  package: "gpucloud",
  op_class: "READ",
  inputs: [
    { name: "account_id", type: "string", required: true },
    { name: "issue", type: "enum[NOT_RESPONDING, SLOW]", required: true },
  ],
  output: "gpucloud.RestartCheck",
  readiness: { local: "ASSUMED" },
  business_errors: [
    "HARDWARE_CASE_PENDING",
    "ACCOUNT_SUSPENDED",
    "DUPLICATE_REQUEST",
    "VM_RESET_RECENT",
    "KNOWN_ECC_FAULT",
    "GPU_DISCONNECTED",
    "NEARBY_RACK_WORK_PLANNED",
    "NOT_FOUND",
    "SAME_SERVICE_INCOMPLETE",
  ],
}
const RAISE: ToolOut = {
  name: "instances.request_restart",
  package: "gpucloud",
  op_class: "WRITE_RECONCILABLE",
  inputs: [
    { name: "account_id", type: "string", required: true },
    { name: "detail", type: "string", required: true },
    { name: "issue", type: "enum[NOT_RESPONDING, SLOW]", required: true },
    { name: "mobile", type: "string", required: false },
  ],
  output: "gpucloud.RestartRequest",
  readiness: { local: "ASSUMED" },
  business_errors: [],
  callbacks: [
    {
      source: "restart_update",
      reference: "operation_no",
      title: "Restart updates from the data centre",
    },
  ],
}
const STATUS = "enum[REGISTERED, ISSUE_RESOLVED]"
const TYPES: NamedTypeOut[] = [
  {
    name: "gpucloud.RestartRequest",
    namespace: "gpucloud",
    fields: [
      { name: "operation_no", type: "string", required: true },
      { name: "issue", type: "enum[NOT_RESPONDING, SLOW]", required: true },
      { name: "status", type: STATUS, required: true },
    ],
  },
  {
    name: "gpucloud.RestartUpdate",
    namespace: "gpucloud",
    fields: [
      { name: "operation_no", type: "string", required: true },
      { name: "status", type: STATUS, required: true },
    ],
  },
  {
    name: "gpucloud.Account",
    namespace: "gpucloud",
    fields: [{ name: "account_id", type: "string", required: true }],
  },
  {
    name: "gpucloud.RestartCheck",
    namespace: "gpucloud",
    fields: [{ name: "account_id", type: "string", required: true }],
  },
]
const SOURCES: EventSourceOut[] = [
  {
    name: "maintenance",
    kind: "AUTHORITATIVE",
    correlation_source: "maintenance",
    payload_model: "connectors_gpucloud.models:MaintenanceUpdate",
    payload_fields: ["event_id", "reference_id", "status", "account_id"],
  },
  {
    name: "rack_monitor",
    kind: "HINT",
    correlation_source: "maintenance",
    payload_model: null,
    payload_fields: ["reference_id", "status"],
  },
  {
    name: "restart_update",
    kind: "AUTHORITATIVE",
    correlation_source: "restart_update",
    payload_model: "connectors_gpucloud.models:RestartUpdate",
    payload_fields: ["event_id", "operation_no", "account_id", "status", "tracking_link"],
  },
]

function catalog(): EditorCatalog {
  const base = editorCatalogFixture()

  return {
    ...base,
    tools: [...base.tools, CHECK, RAISE],
    types: [...base.types, ...TYPES],
    eventSources: SOURCES,
  }
}

const context = (type: string, config: JsonObject = {}) => ({ type, config })

describe("plain words", () => {
  it("reads codes, slots and paths as words and makes ids from names", () => {
    expect(humanise("GPU_DISCONNECTED")).toBe("GPU disconnected")
    expect(humanise("NEARBY_RACK_WORK_PLANNED")).toBe("Nearby rack work planned")
    expect(humanise("KNOWN_ECC_FAULT")).toBe("Known ECC fault")
    expect(humanise("NOT_FOUND")).toBe("Not found")
    expect(humanise("operation_no")).toBe("Operation no")
    expect(plainPath("ctx.account.account_id")).toBe("Account › Account ID")
    expect(slugOf({ name: "No answer" })).toBe("no_answer")
    expect(slugOf({ name: "3 nodes" })).toBe("value_3_nodes")
    expect(uniqueId("ask", ["ask", "ask_2"])).toBe("ask_3")
  })

  it("opens every exit with words, never the raw label", () => {
    expect(exitWords("exhausted", context("COLLECT", { max_attempts: 3 }))).toBe("After 3 tries")
    expect(exitWords("next", context("COLLECT"))).toBe("Answered")
    expect(exitWords("sla_breach", context("HANDOFF"))).toBe("If nobody picks up in time")
    expect(exitWords("business_error.GPU_DISCONNECTED", context("FETCH"))).toBe("Gpu disconnected")
    expect(exitWords("FOUND", context("SUBGRAPH"))).toBe("Found")
    expect(exitWords("turn", context("WAIT_EVENT"))).toBe("If the customer writes meanwhile")
  })
})

describe("refusal reasons from the catalog", () => {
  it("offers one named reason per declared code, NOT_FOUND apart, in the declared order", () => {
    const reasons = refusalReasons(CHECK)

    expect(reasons).toHaveLength(8)
    expect(reasons.map((r) => r.code)).toEqual(
      declaredCodes(CHECK).filter((c) => c !== "NOT_FOUND"),
    )
    expect(reasons[0]).toEqual({
      code: "HARDWARE_CASE_PENDING",
      label: "Hardware case pending",
      exit: "business_error.HARDWARE_CASE_PENDING",
    })
    expect(reasonLabel(CHECK, "NOT_FOUND")).toBe("Not found")
    const labels: OutgoingLabel[] = [
      { label: "business_error.GPU_DISCONNECTED", form: "single", targets: [{ to: "x" }] },
      { label: "business_error.VM_RESET_RECENT", form: "single", targets: [{ to: "y" }] },
    ]

    expect(handledCount(reasons, labels)).toBe(2)
  })

  it("uses the catalog's sentence (business_error_labels{code: sentence}) when it has one", () => {
    const labelled: ToolOut = {
      ...CHECK,
      business_error_labels: { GPU_DISCONNECTED: "Disconnected (loose GPU)" },
    }

    expect(reasonLabel(labelled, "GPU_DISCONNECTED")).toBe("Disconnected (loose GPU)")
    const mapped: ToolOut = {
      ...CHECK,
      business_errors: ["A_B"],
      business_error_labels: { A_B: "Already open" },
    }

    expect(refusalReasons(mapped)).toEqual([
      { code: "A_B", label: "Already open", exit: "business_error.A_B" },
    ])
    expect(reasonLabel(CHECK, "GPU_DISCONNECTED")).toBe("GPU disconnected")
  })

  it("the lookup panel lists the reasons as rows: offered, not typed", () => {
    const cat = catalog()
    const forms = formsOf(catalogFixture())
    const config: JsonObject = {
      calls: {
        lookup: {
          tool: CHECK.name,
          input: { account_id: "ctx.account.account_id", issue: "'SLOW'" },
        },
      },
    }
    const html = renderToStaticMarkup(
      createElement(NodeEditorPanel, {
        graphId: "g",
        spec: { nodes: { check: { type: "FETCH", ...config, edges: {} } } },
        catalog: cat,
        canvasId: "check",
        type: "FETCH",
        properties: nodePropertiesOf({ id: "check", config, plan: forms.FETCH ?? [] }),
        isNew: false,
        plan: forms.FETCH ?? [],
        labels: [
          { label: "business_error.DUPLICATE_REQUEST", form: "single", targets: [{ to: "tell" }] },
        ],
        targets: [{ id: "tell", label: "tell", type: "RESPOND" }],
        diagnostics: [],
        checkExpression: () => Promise.resolve({ valid: true, diagnostics: [] }),
        checkTemplate: () => Promise.resolve({ valid: true, diagnostics: [] }),
        onProperties: () => undefined,
        onEdges: () => undefined,
        onDelete: () => undefined,
        onClose: () => undefined,
      }),
    )
    const rows = html.match(/data-testid="exit-row-business_error\.[A-Z_]+"/g) ?? []

    expect(rows).toHaveLength(9) // 8 reasons and "Not found"
    expect(html).toContain("1 of 8 handled")
    expect(html).toContain("Duplicate request")
    expect(html).not.toContain("edge label")
  })
})

describe("inputs filled in by themselves", () => {
  const spec: JsonObject = {
    context: {
      account: { type: "gpucloud.Account", source: "COMPUTED" },
      check: { type: "gpucloud.RestartCheck", source: "ENTERPRISE" },
      issue: { type: "enum[NOT_RESPONDING, SLOW]", source: "CUSTOMER" },
    },
  }
  const scope: ScopeEntry[] = [
    { path: "ctx.account", type: "gpucloud.Account", origin: "context" },
    { path: "ctx.account.account_id", type: "string", origin: "context" },
    { path: "ctx.check", type: "gpucloud.RestartCheck", origin: "context" },
    { path: "ctx.check.account_id", type: "string", origin: "context" },
    { path: "ctx.issue", type: "enum[NOT_RESPONDING, SLOW]", origin: "context" },
    { path: "conversation.contact.mobile", type: "string", origin: "built-in" },
  ]
  const accountId = { name: "account_id", type: "string", required: true }

  it("ranks the identified account's id above a lookup's echo, and fills only a clear choice", () => {
    expect(candidatesFor({ input: accountId, scope, spec }).map((c) => c.path)).toEqual([
      "ctx.account.account_id",
      "ctx.check.account_id",
    ])
    expect(autoValue({ input: accountId, scope, spec })).toBe("ctx.account.account_id")
    // Two identified candidates: no guess.
    const tied: JsonObject = {
      context: { ...asObject(spec.context), check: { type: "x", source: "CUSTOMER" } },
    }

    expect(autoValue({ input: accountId, scope, spec: tied })).toBeNull()
    // A node's own result never feeds its inputs.
    expect(
      candidatesFor({ input: accountId, scope, spec, ownSlots: ["account"] }).map((c) => c.path),
    ).toEqual(["ctx.check.account_id"])
  })

  it("adds a row for every required input and fills the clear ones", () => {
    const inputs = [
      accountId,
      { name: "issue", type: "enum[NOT_RESPONDING, SLOW]", required: true },
      { name: "detail", type: "string", required: true },
      { name: "mobile", type: "string", required: false },
    ]

    expect(autoFillInputs({ inputs, current: {}, scope, spec })).toEqual({
      account_id: "ctx.account.account_id",
      issue: "ctx.issue",
      detail: "",
      mobile: "conversation.contact.mobile",
    })
    // A value already given is never replaced.
    expect(
      autoFillInputs({ inputs, current: { account_id: "input.account_id" }, scope, spec })
        .account_id,
    ).toBe("input.account_id")
  })
})

describe("COLLECT presets", () => {
  it("covers a record id, a phone number, a name, a time slot and N digits", () => {
    const ids = COLLECT_PRESETS.map((p) => p.id)

    for (const id of ["record_id", "phone", "name", "time_slot", "digits"]) {
      expect(ids).toContain(id)
    }

    expect(DEFAULT_TRIES).toBe(3)
    const record = applyCollectPreset({
      config: { slot: { name: "x" } },
      preset: defined(collectPreset("record_id"), "collect preset record_id"),
    })

    expect(asObject(record.slot).pattern).toBe("\\b([A-Za-z]+(?:-[A-Za-z]+)*-\\d{2,})\\b")
    expect(asObject(record.slot).validate).toBe(
      "value.matches('^[A-Za-z]+(-[A-Za-z]+)*-[0-9]{2,}$')",
    )
    const phone = applyCollectPreset({
      config: { slot: { name: "x" } },
      preset: defined(collectPreset("phone"), "collect preset phone"),
    })

    expect(asObject(phone.slot).validate).toBe("value.matches('^[+]?[0-9]{7,15}$')")
    const digits = applyCollectPreset({
      config: { slot: { name: "x" } },
      preset: defined(collectPreset("digits"), "collect preset digits"),
      limit: "6",
    })

    expect(asObject(digits.slot).pattern).toBe("\\b\\d{6}\\b")
    expect(matchCollectPreset(digits)).toEqual({ preset: collectPreset("digits"), limit: "6" })
  })

  it("marks personal data", () => {
    const personal = COLLECT_PRESETS.filter((p) => p.personal).map((p) => p.id)

    expect(personal.toSorted()).toEqual(["email", "mobile", "name", "phone", "record_id"])
  })
})

const card = (s: JsonObject) =>
  storyOf({
    node: { id: "ask", type: "CHOOSE", config: asObject(asObject(s.nodes).ask) },
    doc: storyDoc(s, NO_VOCABULARY),
    vocabulary: NO_VOCABULARY,
  }).buttons

const panelAnswers = (s: JsonObject) =>
  readAnswers({ config: asObject(asObject(s.nodes).ask), spec: s }).answers.map((a) => a.label)

describe("answers typed as labels", () => {
  it("generates values from labels and keeps the labels in a template it reads back", () => {
    const answers = [
      { id: answerId("No answer", []), label: "No answer" },
      { id: answerId("Slow job", ["no_answer"]), label: "Slow job" },
    ]

    expect(answers.map((a) => a.id)).toEqual(["no_answer", "slow_job"])
    const written = writeAnswers({
      config: { save_as: "ctx.issue" },
      spec: { responses: {} },
      nodeId: "ask_issue",
      answers,
      translations: {
        hi: { no_answer: "जवाब नहीं" },
      },
    })

    expect(written.config.choices).toEqual(["no_answer", "slow_job"])
    expect(written.config.choice_labels).toBe("ask_issue_answers")
    const text = asObject(asObject(written.responses.ask_issue_answers).text)

    expect(asObject(text.en).default).toBe(
      "{% if item == 'no_answer' %}No answer{% elif item == 'slow_job' %}Slow job{% else %}{{ item }}{% endif %}",
    )
    const back = readAnswers({ config: written.config, spec: { responses: written.responses } })

    expect(back.answers).toEqual(answers)
    expect(back.translations.hi).toEqual({
      no_answer: "जवाब नहीं",
      slow_job: "Slow job",
    })
    expect(back.generated).toBe(true)
    expect(readLabelsTemplate("{{ item }}")).toBeNull()
  })

  it("the canvas card and the panel show the same answer labels (generated or hand-written)", () => {
    const answers = [
      { id: "no_answer", label: "No answer" },
      { id: "slow", label: "Slow job" },
    ]
    const written = writeAnswers({
      config: {},
      spec: { responses: {} },
      nodeId: "ask",
      answers,
      translations: {},
    })
    const spec: JsonObject = {
      nodes: { ask: { type: "CHOOSE", ...written.config } },
      responses: written.responses,
    }

    expect(card(spec)).toEqual(["No answer", "Slow job"])
    expect(panelAnswers(spec)).toEqual(card(spec))
    // A stored graph's hand-written lookup reads the same in both (and is not rewritten).
    const stored: JsonObject = {
      nodes: { ask: { type: "CHOOSE", choices: ["1", "5"], choice_labels: "rating_label" } },
      responses: {
        rating_label: {
          text: { en: { default: "{{ {'1': '1 - Poor', '5': '5 - Excellent'}[item] }}" } },
        },
      },
    }

    expect(card(stored)).toEqual(["1 - Poor", "5 - Excellent"])
    expect(panelAnswers(stored)).toEqual(card(stored))
    expect(
      readAnswers({ config: asObject(asObject(stored.nodes).ask), spec: stored }).generated,
    ).toBe(false)
  })

  it("routes each answer by its own exit, choice.<value>, never by its label", () => {
    const config = {
      choices: ["no_answer", "slow_job"],
      extra_options: [{ id: "menu", label: "m" }],
    }

    expect(chooseExitLabels(config)).toEqual(["choice.no_answer", "choice.slow_job", "option.menu"])
    const labels: OutgoingLabel[] = [
      { label: "choice.no_answer", form: "single", targets: [{ to: "check" }] },
      { label: "choice.slow_job", form: "single", targets: [{ to: "tell" }] },
      { label: "next", form: "single", targets: [{ to: "thanks" }] },
    ]

    // A removed answer's own exit goes with it; the others stay.
    expect(pruneAnswerExits(labels, ["no_answer"])?.map((g) => g.label)).toEqual([
      "choice.no_answer",
      "next",
    ])
    expect(pruneAnswerExits(labels, ["no_answer", "slow_job"])).toBeNull()
  })

  it('the question panel shows one row per answer and "any other answer" only while needed', () => {
    const cat = catalog()
    const forms = formsOf(catalogFixture())
    const written = writeAnswers({
      config: { save_as: "ctx.issue" },
      spec: { responses: {} },
      nodeId: "ask",
      answers: [
        { id: "no_answer", label: "No answer" },
        { id: "slow", label: "Slow job" },
      ],
      translations: {},
    })
    const spec: JsonObject = {
      nodes: { ask: { type: "CHOOSE", ...written.config } },
      responses: written.responses,
    }
    const render = (labels: OutgoingLabel[]) =>
      renderToStaticMarkup(
        createElement(NodeEditorPanel, {
          graphId: "g",
          spec,
          catalog: cat,
          canvasId: "ask",
          type: "CHOOSE",
          properties: nodePropertiesOf({
            id: "ask",
            config: written.config,
            plan: forms.CHOOSE ?? [],
          }),
          isNew: false,
          plan: forms.CHOOSE ?? [],
          labels,
          targets: [{ id: "check", label: "check", type: "FETCH" }],
          diagnostics: [],
          checkExpression: () => Promise.resolve({ valid: true, diagnostics: [] }),
          checkTemplate: () => Promise.resolve({ valid: true, diagnostics: [] }),
          onProperties: () => undefined,
          onEdges: () => undefined,
          onDelete: () => undefined,
          onClose: () => undefined,
        }),
      )
    const some = render([{ label: "choice.no_answer", form: "single", targets: [{ to: "check" }] }])

    expect(some).toContain("If they choose “No answer”")
    expect(some).toContain("If they choose “Slow job”")
    expect(some).toContain("Any other answer")
    expect(some).not.toContain("choice.")
    const all = render([
      { label: "choice.no_answer", form: "single", targets: [{ to: "check" }] },
      { label: "choice.slow", form: "single", targets: [{ to: "check" }] },
    ])

    expect(all).not.toContain("Any other answer")
  })

  it('a value split whose values are all routed needs no "anything else"', () => {
    const labels: OutgoingLabel[] = [
      { label: "A", form: "single", targets: [{ to: "x" }] },
      { label: "B", form: "single", targets: [{ to: "y" }] },
    ]

    expect(coversAll(labels, ["A", "B"])).toBe(true)
    expect(withCoveredDefault(labels, ["A", "B"]).map((g) => g.label)).toEqual([
      "A",
      "B",
      "default",
    ])
    expect(withCoveredDefault(labels, ["A", "B", "C"])).toBe(labels)
  })
})

describe("results saved automatically", () => {
  const cat = catalog()

  it("names the save after the node and declares the slot typed from the tool", () => {
    const spec: JsonObject = { nodes: {}, context: {} }
    const config = withSaveTarget({
      nodeId: "request_restart",
      nodeType: "ACT",
      config: { tool: RAISE.name },
      spec,
    })

    expect(config.save_as).toBe("ctx.request_restart")
    const out = withSavedSlots(
      { nodeId: "request_restart", nodeType: "ACT", config, spec, catalog: cat },
      spec,
    )

    expect(asObject(out.context).request_restart).toEqual({
      type: "gpucloud.RestartRequest",
      source: "ENTERPRISE",
      freshness: null,
      pii: false,
    })
    // A lookup saves per call.
    const fetch = withSaveTarget({
      nodeId: "check",
      nodeType: "FETCH",
      config: { calls: { lookup: { tool: CHECK.name } } },
      spec,
    })

    expect(asObject(asObject(fetch.calls).lookup).save_as).toBe("ctx.check")
    // A slot another node already fills gets a different name.
    const taken: JsonObject = { nodes: { other: { type: "ACT", save_as: "ctx.check" } } }

    expect(autoSlotName({ nodeId: "check", spec: taken })).toBe("check_2")
  })

  it("marks personal data and re-types a slot only this node fills", () => {
    const spec: JsonObject = { nodes: {}, context: {} }
    const mobile = withSavedSlots(
      {
        nodeId: "ask",
        nodeType: "COLLECT",
        config: { save_as: "ctx.mobile", slot: { type: "string" } },
        spec,
        catalog: cat,
      },
      spec,
    )

    expect(asObject(asObject(mobile.context).mobile).pii).toBe(true)
    const answered: JsonObject = {
      nodes: {},
      context: { issue: { type: "string", source: "CUSTOMER" } },
    }
    const retyped = withSavedSlots(
      {
        nodeId: "ask_issue",
        nodeType: "CHOOSE",
        config: { save_as: "ctx.issue", choices: ["no_answer", "slow"] },
        spec: answered,
        catalog: cat,
        refresh: true,
      },
      answered,
    )

    expect(asObject(asObject(retyped.context).issue).type).toBe("enum[no_answer, slow]")
  })

  it("SET remembers a new value by name, typed from its value", () => {
    expect(rememberedKey("Issue type")).toBe("ctx.issue_type")
    expect(rememberedKey("ctx.account.account_id")).toBe("ctx.account.account_id")
    const out = withRememberedSlots({
      nodeId: "remember",
      set: { "ctx.attempts": "3" },
      spec: { context: {} },
      catalog: cat,
    })

    expect(asObject(asObject(out.context).attempts).type).toBe("int")
  })
})

const panel = (type: "ACT" | "WAIT_EVENT", nodeId: string, spec: JsonObject) => {
  const forms = formsOf(catalogFixture())
  const config = asObject(asObject(spec.nodes)[nodeId])

  return renderToStaticMarkup(
    createElement(NodeEditorPanel, {
      graphId: "g",
      spec,
      catalog: catalog(),
      canvasId: nodeId,
      type,
      properties: nodePropertiesOf({ id: nodeId, config, plan: forms[type] ?? [] }),
      isNew: false,
      plan: forms[type] ?? [],
      labels: [],
      targets: [],
      diagnostics: [],
      checkExpression: () => Promise.resolve({ valid: true, diagnostics: [] }),
      checkTemplate: () => Promise.resolve({ valid: true, diagnostics: [] }),
      onProperties: () => undefined,
      onEdges: () => undefined,
      onDelete: () => undefined,
      onClose: () => undefined,
    }),
  )
}

describe("status updates wired from the connector declaration", () => {
  const TOOLS = [CHECK, RAISE]
  /** check → raise → wait, with no correlate and no wait key. */
  const SPEC: JsonObject = {
    nodes: {
      check: { type: "FETCH", edges: { next: "raise" } },
      raise: { type: "ACT", tool: RAISE.name, save_as: "ctx.raise", edges: { confirmed: "wait" } },
      wait: { type: "WAIT_EVENT", edges: { next: "done" } },
      done: { type: "COMPLETE" },
    },
  }

  it("reads the updates a write declares; a read declares none", () => {
    expect(callbacksOf(RAISE)).toEqual([
      {
        source: "restart_update",
        reference: "operation_no",
        title: "Restart updates from the data centre",
      },
    ])
    expect(callbacksOf(CHECK)).toEqual([])
    expect(updateLinks(SPEC, TOOLS)).toEqual([
      {
        nodeId: "raise",
        source: "restart_update",
        reference: "operation_no",
        slot: "raise",
        title: "Restart updates from the data centre",
        explicit: false,
      },
    ])
  })

  it("an explicit correlate wins over the tool's declaration", () => {
    const node = {
      type: "ACT",
      tool: RAISE.name,
      save_as: "ctx.r",
      correlate: { source: "maintenance", key: "result.x" },
    }

    expect(linksOfAct({ nodeId: "raise", node, tools: TOOLS })).toEqual([
      {
        nodeId: "raise",
        source: "maintenance",
        reference: "x",
        slot: "r",
        title: null,
        explicit: true,
      },
    ])
  })

  it("a wait picks the source the action before it links, and needs no key", () => {
    expect(deriveWait({ spec: SPEC, tools: TOOLS, sources: SOURCES, nodeId: "wait" })).toEqual({
      source: "restart_update",
      act: "raise",
      title: "Restart updates from the data centre",
    })
    expect(
      deriveWait({
        spec: SPEC,
        tools: TOOLS,
        sources: SOURCES,
        nodeId: "wait",
        source: "restart_update",
      })?.act,
    ).toBe("raise")
    // Nothing before it starts maintenance updates.
    expect(
      deriveWait({
        spec: SPEC,
        tools: TOOLS,
        sources: SOURCES,
        nodeId: "wait",
        source: "maintenance",
      }),
    ).toBeNull()
    // Where only the check comes before (the raise's own place): nothing links it there.
    expect(
      deriveWait({
        spec: SPEC,
        tools: TOOLS,
        sources: SOURCES,
        nodeId: "raise",
        source: "restart_update",
      }),
    ).toBeNull()
  })

  it("a wait not connected yet takes the one source linked anywhere", () => {
    const loose: JsonObject = {
      nodes: {
        ...asObject(SPEC.nodes),
        raise: { type: "ACT", tool: RAISE.name, save_as: "ctx.raise" },
      },
    }

    expect(upstreamOf(loose, "wait").size).toBe(0)
    expect(
      deriveWait({ spec: loose, tools: TOOLS, sources: SOURCES, nodeId: "wait" })?.source,
    ).toBe("restart_update")
    const two = linkForWait({
      spec: {
        nodes: {
          ...asObject(loose.nodes),
          pay: {
            type: "ACT",
            tool: "x",
            correlate: { source: "maintenance", key: "result.reference_id" },
          },
        },
      },
      tools: TOOLS,
      nodeId: "wait",
    })

    expect(two).toBeNull()
  })

  it("a test's update names the record the action saved; an explicit wait key still wins", () => {
    expect(eventKeyRef({ spec: SPEC, tools: TOOLS, source: "restart_update" })).toBe(
      "$raise.operation_no",
    )
    expect(eventKeyRef({ spec: SPEC, tools: [], source: "restart_update" })).toBeNull()
    const keyed: JsonObject = {
      nodes: {
        ...asObject(SPEC.nodes),
        wait: { type: "WAIT_EVENT", source: "restart_update", key: "ctx.other.no" },
      },
    }

    expect(eventKeyRef({ spec: keyed, tools: TOOLS, source: "restart_update" })).toBe("$other.no")
  })

  it("the action panel says the updates are linked, with no key fields; Advanced keeps a hand-made link", () => {
    const html = panel("ACT", "raise", SPEC)

    expect(html).toContain("Restart updates from the data centre are linked automatically.")
    expect(html).toContain('data-testid="action-updates-advanced"')
    expect(html).toContain("Link status updates by hand")
    expect(html).not.toContain("Which reference in the result")
    const byHand: JsonObject = {
      nodes: {
        ...asObject(SPEC.nodes),
        raise: {
          ...asObject(asObject(SPEC.nodes).raise),
          correlate: { source: "restart_update", key: "result.operation_no" },
        },
      },
    }
    const kept = panel("ACT", "raise", byHand)

    expect(kept).toContain("are linked by hand (Advanced).")
    expect(kept).not.toContain("linked automatically")
    expect(kept).toContain("Which reference in the result")
  })

  it("a wait defaults its key from the reference the action before it returns", () => {
    expect(
      defaultKey({ spec: SPEC, tools: TOOLS, source: "restart_update", nodeId: "wait" }),
    ).toEqual({
      key: "ctx.raise.operation_no",
      act: "raise",
      reference: "operation_no",
    })
    expect(keyChoices({ spec: SPEC, tools: TOOLS, source: "maintenance", nodeId: "wait" })).toEqual(
      [],
    )
    // An explicit correlate that is not a plain result field gives nothing to derive.
    const odd: JsonObject = {
      nodes: {
        ...asObject(SPEC.nodes),
        raise: {
          ...asObject(asObject(SPEC.nodes).raise),
          correlate: { source: "restart_update", key: "'x' + result.a" },
        },
      },
    }

    expect(
      defaultKey({ spec: odd, tools: TOOLS, source: "restart_update", nodeId: "wait" }),
    ).toBeNull()
    // An action that saves nothing under a name gives nothing either.
    const unsaved: JsonObject = {
      nodes: { ...asObject(SPEC.nodes), raise: { type: "ACT", tool: RAISE.name, edges: {} } },
    }

    expect(
      defaultKey({ spec: unsaved, tools: TOOLS, source: "restart_update", nodeId: "wait" }),
    ).toBeNull()
  })

  it("V037 reads in plain words and offers the default key as a one-click fix", () => {
    const d = {
      code: "V037",
      severity: "error" as const,
      yaml_path: "nodes.wait.key",
      message:
        "node 'wait' waits for 'restart_update' updates but names no `key`, so an update for an earlier run of the action could end it",
      hint: "set `key` to the reference the action returned",
    }
    const plain = plainDiagnostic({ d })

    expect(plain.sentence).toContain("does not say which request it waits for")
    expect(plain.sentence).not.toMatch(/`key`|ctx\./)
    const fix = defined(waitKeyFixFor({ spec: SPEC, tools: TOOLS, d }), "wait key fix")

    expect(fix.node).toBe("wait")
    expect(fix.choice.key).toBe("ctx.raise.operation_no")
    const fixed = withWaitKey({ spec: SPEC, node: "wait", key: fix.choice.key })

    expect(asObject(asObject(fixed.nodes).wait).key).toBe("ctx.raise.operation_no")
    // Nothing to derive: no fix, the sentence stays.
    expect(
      waitKeyFixFor({
        spec: SPEC,
        tools: TOOLS,
        d: { ...d, message: d.message.replace("restart_update", "maintenance") },
      }),
    ).toBeNull()
    expect(waitKeyFixFor({ spec: SPEC, tools: TOOLS, d: { ...d, code: "V032" } })).toBeNull()
  })

  it("a wait with no key shows the suggestion and waits for the author; with a key it says what it waits for", () => {
    const spec: JsonObject = {
      nodes: {
        ...asObject(SPEC.nodes),
        wait: { type: "WAIT_EVENT", source: "restart_update", edges: {} },
      },
    }
    const open = panel("WAIT_EVENT", "wait", spec)

    expect(open).toContain('data-testid="wait-key-suggested"')
    expect(open).toContain("Use this")
    expect(open).toContain("this operation no")
    expect(open).not.toContain("ctx.raise")
    const keyed = panel(
      "WAIT_EVENT",
      "wait",
      withWaitKey({ spec, node: "wait", key: "ctx.raise.operation_no" }),
    )

    expect(keyed).toContain('data-testid="wait-key-words"')
    expect(keyed).toContain("Show formula")
    expect(keyed).not.toContain("wait-key-suggested")
  })

  it("the wait panel names the request it follows", () => {
    const spec: JsonObject = {
      nodes: {
        ...asObject(SPEC.nodes),
        wait: { type: "WAIT_EVENT", source: "restart_update", edges: {} },
      },
    }
    const html = panel("WAIT_EVENT", "wait", spec)

    expect(html).toContain('data-testid="wait-linked"')
    expect(html).toContain("Waiting for updates on the request made in")
    expect(html).not.toContain("Which request")
    expect(html).not.toContain("wait-unlinked")
    const nothingBefore = panel("WAIT_EVENT", "wait", {
      nodes: {
        ...asObject(spec.nodes),
        wait: { type: "WAIT_EVENT", source: "maintenance", edges: {} },
      },
    })

    expect(nothingBefore).toContain('data-testid="wait-unlinked"')
  })

  it("the update's type is the source's payload type, and hints share its correlation", () => {
    expect(payloadType(SOURCES[2], TYPES)).toBe("gpucloud.RestartUpdate")
    const declared: EventSourceOut = {
      ...defined(SOURCES[2], "third source"),
      payload_model: null,
      payload_type: "gpucloud.Declared",
    }

    expect(payloadType(declared, TYPES)).toBe("gpucloud.Declared")
    expect(hintsFor(SOURCES, "restart_update")).toEqual([])
    expect(hintsFor(SOURCES, "maintenance")).toEqual(["rack_monitor"])
  })
})

describe("DECIDE rules in the node", () => {
  it("names the table after the step and types results by their values", () => {
    expect(
      policyIdFor({
        nodeId: "pick_followup",
        config: {},
        spec: { policies: { pick_followup: {} } },
      }),
    ).toBe("pick_followup_2")
    expect(commonType([true, "false"])).toBe("bool")
    expect(commonType(["1", 2.5])).toBe("decimal")
    expect(commonType(["'a'", 1])).toBeNull()
    const policy = {
      ...newPolicy(),
      rules: [
        { id: "R1", when: "ctx.x > 1", then: { result: 2 } },
        { id: "R2", when: "true", then: { result: 3 } },
      ],
    }

    expect(asObject(asObject(withInferredTypes(policy).output).result).type).toBe("int")
  })
})

describe("messages and the agent note", () => {
  it("writes a message per language; a cleared translation falls back to English", () => {
    let spec: JsonObject = { responses: {} }

    spec = withMessageText({ spec, responseId: "ask", language: "en", text: "Your account ID?" })
    spec = withMessageText({ spec, responseId: "ask", language: "hi", text: "आपका खाता नंबर?" })
    expect(messageText({ spec, responseId: "ask", language: "hi" })).toBe("आपका खाता नंबर?")
    spec = withMessageText({ spec, responseId: "ask", language: "hi", text: "" })
    expect(Object.keys(asObject(asObject(asObject(spec.responses).ask).text))).toEqual(["en"])
  })

  it("writes the agent's note from what the conversation keeps, safe when a value is missing", () => {
    const note = agentNote({
      context: { name: { type: "string" }, account: { type: "gpucloud.Account" } },
    })

    expect(note).toContain("{% if ctx.name is defined %}Name: {{ ctx.name }}")
    expect(note).not.toContain("ctx.account")
  })
})

describe("value entry", () => {
  it("offers only the ways of giving a value that fit the input", () => {
    expect(modesFor("string")).not.toContain("number")
    expect(modesFor("int")).not.toContain("text")
    expect(modesFor("gpucloud.Account")).toEqual(["field", "helper", "unknown", "formula"])
    expect(modesFor(null)).toContain("text")
  })

  it("never calls an empty input a typo", () => {
    expect(
      plainExpression({ problem: "expression '': syntax error at column 1", source: "" }),
    ).toBe("This still needs a value: choose where it comes from.")
  })
})
