// @vitest-environment jsdom
/**
 * Conversation polish, the pure parts. Templates cut into words and detail chips and
 * written back losslessly; details by friendly name (with "in words" for coded values); the
 * V011 case found in a message; extra buttons like answers (generated ids, no empty labels, their
 * own exit dot); generated ids never contain spaces (V030); a new workflow's closing cards
 * (V017); Settings → Advanced messages named by card; translation drafts for button labels.
 */
import { cleanup, render, screen } from "@testing-library/react"
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { describe, expect, it } from "vitest"

import { configuredExits, optionExits } from "@/entities/flow/model/catalog-exits"
import {
  chipLabel,
  insertableDetails,
  newSlotName,
  pathName,
  undeclaredPaths,
  withRememberedSlot,
  type DetailType,
} from "@/entities/flow/model/details/details"
import { parseTemplate } from "@/entities/flow/model/details/template"
import { assignIds, nodePropertiesOf } from "@/entities/flow/model/document"
import { labelsResponseId } from "@/pages/draft/model/editors/answers/answers"
import {
  addExtra,
  emptyExtras,
  readExtras,
  removeExtra,
} from "@/pages/draft/model/editors/answers/extras"
import { missingLabels } from "@/pages/draft/model/editors/answers/translate-labels"
import { messageText } from "@/pages/draft/model/editors/inline/message"
import { newResponseId } from "@/pages/draft/model/editors/inline/model"
import {
  addExpiryEnding,
  closingCards,
  EXPIRY_END,
  EXPIRY_REPLY,
  needsExpiryEnding,
  EXPIRY_MESSAGE,
} from "@/pages/draft/model/graph/expiry-ending"
import {
  channelName,
  messagesByCard,
  messageTitle,
  messageUses,
} from "@/pages/draft/model/settings/message-labels"
import { ExpiryPanel } from "@/pages/draft/ui/settings/panels/ExpiryPanel"
import type { SettingsScope } from "@/pages/draft/ui/settings/panels/props"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject } from "@/shared/lib/json"

import { openList } from "./support/select"

const TYPES: DetailType[] = [
  {
    name: "acme.Update",
    fields: [
      {
        name: "status",
        type: "string",
        title: "Status",
        enum_labels: { ENGINEER_ASSIGNED: "Engineer assigned", DONE: "Fixed" },
      },
      { name: "ref_no", type: "string", title: "Reference number" },
    ],
  },
]

const SPEC: JsonObject = {
  graph: { id: "g", version: 1, kind: "ROOT", title: "G" },
  context: {
    account_id: { type: "string", source: "CUSTOMER" },
    update: { type: "acme.Update", source: "ENTERPRISE" },
    due_on: { type: "date", source: "ENTERPRISE" },
    problem: { type: "enum[unreachable, slowdown]", source: "CUSTOMER" },
  },
  params: { retry_limit: 3 },
  nodes: {},
}

const parts = (text: string) => parseTemplate(text).filter((p) => p.kind !== "text")

describe("templates as words and chips", () => {
  const samples = [
    "We found Account ID {{ ctx.account_id }} from your last chat.",
    "Due {{ ctx.due_on | date }}. Tries: {{ params.retry_limit }}",
    "{% if ctx.update.status == 'ENGINEER_ASSIGNED' %}Engineer assigned{% elif ctx.update.status == 'DONE' %}Fixed{% else %}{{ ctx.update.status }}{% endif %}",
    "The customer needs help.\n\n{% if ctx.account_id is defined %}Account ID: {{ ctx.account_id }}\n{% endif %}",
    "{% for x in ctx.items %}{{ x }}{% endfor %} and {{ ctx.a + 1 }}",
    "Unclosed {{ ctx.account_id and more",
    "{%- if ctx.a -%}A{%- endif -%}",
    "",
  ]

  it("names a plain path, a filter, a coded value in words and a when-known line", () => {
    const labels = (text: string) =>
      parts(text).map((p) => chipLabel({ part: p, spec: SPEC, types: TYPES }))

    expect(labels(defined(samples[0], "first sample"))).toEqual(["Account ID"])
    expect(labels(defined(samples[1], "second sample"))).toEqual([
      "Due on (as a date)",
      "Retry limit",
    ])
    expect(defined(parts(defined(samples[2], "third sample"))[0], "first part").kind).toBe("words")
    expect(labels(defined(samples[2], "third sample"))).toEqual(["Update › Status (in words)"])
    expect(labels(defined(samples[3], "fourth sample"))).toEqual([
      "Account ID: ‹Account ID› (when known)",
    ])
    expect(labels(defined(samples[4], "fifth sample"))).toEqual([
      "for each…",
      "X",
      "end",
      "a value worked out by a formula",
    ])
    expect(labels(defined(samples[5], "sixth sample"))).toEqual([])
  })
})

describe("details by friendly name", () => {
  it("lists saved details with field titles, values in words, the customer, the date, settings", () => {
    const items = insertableDetails({
      spec: SPEC,
      types: TYPES,
      options: { filters: ["date", "datetime", "inr"] },
    })
    const names = items.map((i) => i.name)

    expect(names).toEqual([
      "Account ID",
      "Update › Status (in words)",
      "Update › Status (as a code)",
      "Update › Reference number",
      "Due on",
      "Problem (in words)",
      "Problem (as a code)",
      "Customer’s mobile number",
      "Today’s date",
      "The time now",
      "Retry limit",
    ])
    expect(
      defined(
        items.find((i) => i.name === "Due on"),
        "detail Due on",
      ).source,
    ).toBe("{{ ctx.due_on | date }}")
    expect(
      defined(
        items.find((i) => i.name === "Update › Status (in words)"),
        "detail Update › Status (in words)",
      ).source,
    ).toContain("Engineer assigned")
    expect(
      defined(
        items.find((i) => i.name === "Problem (in words)"),
        "detail Problem (in words)",
      ).source,
    ).toContain("== 'slowdown' %}Slowdown")

    // Nothing an author would read as code.
    for (const name of names) expect(name).not.toMatch(/ctx\.|\{\{|_/)
  })

  it("offers this option on a per-option label", () => {
    expect(
      insertableDetails({ spec: SPEC, types: TYPES, options: { locals: ["item"] } })[0],
    ).toMatchObject({
      name: "This option",
    })
  })

  it("finds what a message reads that nothing saves (V011) and declares it on request", () => {
    const text =
      "Your slot {{ ctx.preferred_time }} and Account ID {{ ctx.account_id }} and {{ ctx.update.ref_no }}"

    expect(undeclaredPaths(text, SPEC)).toEqual(["ctx.preferred_time"])
    expect(pathName({ path: "ctx.preferred_time", spec: SPEC, types: TYPES })).toBe(
      "Preferred time",
    )
    const slot = newSlotName("Preferred time", SPEC)

    expect(slot).toBe("preferred_time")
    const next = withRememberedSlot({ spec: SPEC, slot })

    expect(asObject(next.context).preferred_time).toEqual({
      type: "string",
      source: "COMPUTED",
      freshness: null,
      pii: false,
    })
    expect(undeclaredPaths(text, next)).toEqual([])
    expect(newSlotName("Account ID", SPEC)).toBe("account_id_2")
  })
})

describe("extra buttons like answers", () => {
  const spec: JsonObject = {
    ...SPEC,
    responses: {},
    nodes: { ask_issue: { type: "CHOOSE", choices: ["unreachable"] } },
  }
  const config: JsonObject = { type: "CHOOSE", choices: ["unreachable"] }

  it("one text box: the id and the response are generated; a blank button is not stored", () => {
    expect(addExtra({ config, spec, nodeId: "ask_issue", text: "   " })).toBeNull()
    const added = defined(
      addExtra({
        config,
        spec,
        nodeId: "Offer a list to choose from",
        text: "Main menu",
      }),
      "extra option added to the list step",
    )

    expect(added.id).toBe("main_menu")
    expect(added.config.extra_options).toEqual([
      { id: "main_menu", label: "offer_a_list_to_choose_from_main_menu_button" },
    ])
    expect(
      messageText({ spec: added.spec, responseId: "offer_a_list_to_choose_from_main_menu_button" }),
    ).toBe("Main menu")
    expect(readExtras({ config: added.config, spec: added.spec })).toEqual([
      { id: "main_menu", label: "offer_a_list_to_choose_from_main_menu_button", text: "Main menu" },
    ])
    // An id never clashes with an answer.
    expect(
      defined(
        addExtra({ config, spec, nodeId: "ask_issue", text: "Unreachable" }),
        "extra option added to ask_issue",
      ).id,
    ).toBe("unreachable_2")
  })

  it("removing a button removes its words and its exit", () => {
    const added = defined(
      addExtra({ config, spec, nodeId: "ask_issue", text: "Main menu" }),
      "extra option added to ask_issue",
    )
    const labels = [
      { label: "next", form: "single" as const, targets: [{ to: "a", when: null }] },
      { label: "option.main_menu", form: "single" as const, targets: [{ to: "menu", when: null }] },
    ]
    const removed = removeExtra({
      config: added.config,
      spec: added.spec,
      nodeId: "ask_issue",
      id: "main_menu",
      labels,
    })

    expect(removed.config.extra_options).toEqual([])
    expect(asObject(removed.spec.responses)).toEqual({})
    expect(defined(removed.labels, "removed labels").map((l) => l.label)).toEqual(["next"])
  })

  it("flags buttons an older editor left without words", () => {
    const old: JsonObject = { ...config, extra_options: [{ id: "Main menu", label: "" }] }

    expect(emptyExtras({ config: old, spec })).toHaveLength(1)
  })

  it("each button has its own exit dot on the card", () => {
    expect(
      optionExits([
        { id: "main_menu", label: "x" },
        { id: "", label: "y" },
      ]),
    ).toEqual(["option.main_menu"])
    expect(optionExits(JSON.stringify([{ id: "back" }]))).toEqual(["option.back"])
    expect(
      configuredExits({
        label: "q",
        choices: '["a"]',
        extra_options: '[{"id":"menu","label":"m"}]',
      }),
    ).toEqual(["choice.a", "option.menu"])
  })
})

describe("a brand-new workflow is valid (V030, V017)", () => {
  it("generated message ids never contain spaces", () => {
    expect(
      newResponseId({ nodeId: "Offer a list to choose from", path: ["prompt"], taken: [] }),
    ).toBe("offer_a_list_to_choose_from_prompt")
    expect(newResponseId({ nodeId: "ask_issue", path: ["prompt"], taken: [] })).toBe(
      "ask_issue_prompt",
    )
    expect(newResponseId({ nodeId: "Reply to the customer", path: ["message"], taken: [] })).toBe(
      "reply_to_the_customer",
    )
    expect(
      labelsResponseId({ nodeId: "Offer a list to choose from", config: {}, responses: [] }),
    ).toBe("offer_a_list_to_choose_from_answers")
  })

  it("the first step brings the closing cards, once", () => {
    const blank: JsonObject = {
      graph: { id: "n", version: 1, kind: "ROOT" },
      defaults: { prompt_ttl: "24h" },
      nodes: {},
    }

    expect(needsExpiryEnding(blank)).toBe(false)
    const one: JsonObject = { ...blank, entry: "ask", nodes: { ask: { type: "CHOOSE" } } }

    expect(needsExpiryEnding(one)).toBe(true)
    const cards = defined(closingCards(one), "closing cards")
    const ended = cards.spec

    expect(EXPIRY_REPLY).toBe("when_the_customer_stops_replying")
    expect(EXPIRY_END).toBe("closed_no_reply")
    expect(cards.reply.id).toBe(EXPIRY_REPLY)
    expect(cards.end).toMatchObject({ id: EXPIRY_END, config: { type: "COMPLETE" } })
    expect(asObject(ended.defaults)).toEqual({ prompt_ttl: "24h", on_prompt_expired: EXPIRY_REPLY })
    expect(asObject(ended.nodes)[EXPIRY_REPLY]).toMatchObject({
      type: "RESPOND",
      edges: { next: EXPIRY_END },
    })
    expect(asObject(ended.nodes)[EXPIRY_END]).toMatchObject({
      type: "COMPLETE",
      outcome: "NO_REPLY",
    })
    expect(messageText({ spec: ended, responseId: EXPIRY_MESSAGE })).toContain("closed this chat")
    expect(ended.entry).toBe("ask")
    expect(closingCards(ended)).toBeNull()
    // A reusable part has no pending-question setting; one pointed at a deleted card is reported, not replaced.
    expect(needsExpiryEnding({ ...one, graph: { kind: "SUBGRAPH" } })).toBe(false)
    expect(needsExpiryEnding({ ...one, defaults: { on_prompt_expired: "gone" } })).toBe(false)
    // Ids taken by the author's own cards are not reused.
    const taken = addExpiryEnding({ ...one, nodes: { [EXPIRY_REPLY]: { type: "RESPOND" } } })

    expect(asObject(taken.defaults).on_prompt_expired).toBe(`${EXPIRY_REPLY}_2`)
  })

  it("the closing cards keep their ids when the canvas writes the document", () => {
    // Drawn with id and label = the card id and the card's name: the save path gives the same id.
    const one: JsonObject = {
      graph: { kind: "ROOT" },
      entry: "ask",
      nodes: { ask: { type: "CHOOSE" } },
    }
    const cards = defined(closingCards(one), "closing cards")
    const drawn = [cards.reply, cards.end].map((card) => ({
      id: card.id,
      position: { x: 0, y: 0 },
      data: {
        type: card.type,
        properties: nodePropertiesOf({ id: card.id, config: card.config, plan: [] }),
      },
    }))
    const { ids } = assignIds({ nodes: drawn, baseNodes: asObject(one.nodes) })

    expect(ids.get(cards.reply.id)).toBe(cards.reply.id)
    expect(ids.get(cards.end.id)).toBe(cards.end.id)
  })

  it("Settings → Where and when offers the plain choice", async () => {
    const scope: SettingsScope = {
      graphId: "g",
      kind: "ROOT",
      schema: undefined,
      filters: [],
      typeOptions: [],
      nodeIds: ["ask", "no_reply", "closed_no_reply"],
      nodeNames: {
        ask: "Which problem?",
        no_reply: "When the customer stops replying",
        closed_no_reply: "Closed",
      },
      channels: [],
    }
    const spec = addExpiryEnding({ graph: { kind: "ROOT" }, nodes: { ask: { type: "CHOOSE" } } })
    const html = renderToStaticMarkup(
      createElement(ExpiryPanel, { spec, onChange: () => {}, scope }),
    )

    expect(html).toContain("Say goodbye and close the chat")
    render(createElement(ExpiryPanel, { spec, onChange: () => {}, scope }))
    const choices = await openList(screen.getByTestId("expiry-choice-select"))

    expect(choices.textContent).toContain("Which problem?")
    cleanup()
    expect(html).not.toContain("on_prompt_expired")
    const dangling = renderToStaticMarkup(
      createElement(ExpiryPanel, {
        spec: { ...spec, defaults: { on_prompt_expired: "gone" } },
        onChange: () => {},
        scope,
      }),
    )

    expect(dangling).toContain("The card it went to was removed")
  })
})

describe("Settings → Advanced messages by card", () => {
  const spec: JsonObject = {
    responses: {
      ask_issue_prompt: {},
      ask_issue_answers: {},
      menu_button: {},
      spare: {},
      note: {},
    },
    nodes: {
      ask_issue: {
        type: "CHOOSE",
        prompt: "ask_issue_prompt",
        choice_labels: "ask_issue_answers",
        extra_options: [{ id: "menu", label: "menu_button" }],
      },
      handoff: { type: "HANDOFF", summary: "note" },
    },
  }
  const names = { ask_issue: "Which problem?", handoff: "Hand to a person" }

  it("titles each message by what its card does with it", () => {
    expect(messageTitle({ spec, name: "ask_issue_prompt", nodeNames: names })).toBe(
      "What ‘Which problem?’ asks",
    )
    expect(messageTitle({ spec, name: "ask_issue_answers", nodeNames: names })).toBe(
      "Answer buttons of ‘Which problem?’",
    )
    expect(messageTitle({ spec, name: "menu_button", nodeNames: names })).toBe(
      "Extra button of ‘Which problem?’",
    )
    expect(messageTitle({ spec, name: "note", nodeNames: names })).toBe(
      "Note for the agent in ‘Hand to a person’",
    )
    expect(messageTitle({ spec, name: "spare", nodeNames: names })).toBe("Not used by any card yet")
    expect(messageUses(spec, "menu_button")).toEqual([
      { node: "ask_issue", field: "extra_options" },
    ])
    expect(messagesByCard(spec)).toEqual([
      "ask_issue_prompt",
      "ask_issue_answers",
      "menu_button",
      "note",
      "spare",
    ])
  })

  it("names channels", () => {
    expect(channelName("default")).toBe("Every channel")
    expect(channelName("WHATSAPP")).toBe("WhatsApp")
  })
})

describe("translating button labels", () => {
  it("drafts only labels that have English words and no translation yet", () => {
    const missing = missingLabels(
      { english: { a: "Unreachable", b: "Slowdown", c: " " }, written: { hi: { a: "पहुँच नहीं" } } },
      ["en", "hi", "bn", "xx"],
    )

    expect(missing).toEqual({ hi: ["b"], bn: ["a", "b"] })
  })
})
