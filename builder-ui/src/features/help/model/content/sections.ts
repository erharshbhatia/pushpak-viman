/**
 * One topic per graph-level section (graph-format §2-§9). The one-line summary is the
 * Settings panel's own (`entities/flow/model/settings-help.ts`), so the panel and the guide say the
 * same thing; field entries carry the engine schema definition they describe (`SECTION_DEFS`),
 * which the guide reads live for required, options and defaults, and a unit test checks against.
 */

import { SECTIONS, type SectionKey, SECTION_HELP } from "@/entities/flow"

import { sectionTopic } from "../../lib/refs"
import {
  entry,
  example,
  field,
  mistakes,
  ordered,
  p,
  type Block,
  type HelpEntry,
  type HelpTopic,
} from "../types"

/** The `$defs` entry of the graph schema each section's items are (none for scalar maps). */
export const SECTION_DEFS: Record<SectionKey, string | null> = {
  graph: "GraphManifest",
  intents: "IntentSpec",
  params: null,
  context: "ContextSlotSpec",
  types: "TypeDeclSpec",
  responses: "ResponseSpec",
  policies: "PolicySpec",
  prompts: null,
  defaults: "DefaultsSpec",
  interface: "InterfaceSpec",
  requires: "RequiresSpec",
}

/** Nested definitions documented under a field: `rules.when` is `PolicyRuleSpec.when`. */
export const NESTED_DEFS: Partial<Record<SectionKey, Record<string, string>>> = {
  types: { fields: "FieldSpec" },
  policies: { rules: "PolicyRuleSpec", output: "FieldSpec" },
  interface: { inputs: "FieldSpec" },
}

interface FieldText {
  title?: string
  text: string
  more?: Block[]
}

interface SectionHelp {
  configure: string[]
  fields: Record<string, FieldText>
  example: Block
  mistakes: Block
  extra?: HelpEntry[]
}

const HELP: Record<SectionKey, SectionHelp> = {
  graph: {
    configure: [
      "Settings → About: the name (the title), what it does and the owner. The id is made from the name when the workflow is created and is shown only under Advanced.",
      "Connectors are worked out on every save from the tools and connector types the graph uses (read only under Advanced).",
      'The entry is the first node placed on the canvas, or the one marked "Make this the start" (read only under Advanced).',
    ],
    fields: {
      id: {
        text: "The graph id: lowercase letters, digits and underscores, unique per tenant. Callers pin it as `id@version`. Fixed once the graph is first stored.",
      },
      version: {
        text: "The version number. The builder sets it when you publish (the next number, never reused); you never type it.",
      },
      kind: {
        text: "`ROOT` (customers start it) or `SUBGRAPH` (only a `SUBGRAPH` node enters it). Fixed for the graph id.",
      },
      title: { text: "The human name shown in the library, in traces and to the routing model." },
      description: {
        text: "What the graph does, in a sentence. Shown in the library and to subgraph callers.",
      },
      owner: { text: "The team that owns the graph. Free text, for people." },
      connectors: {
        text: "The connector packages whose types, tools and functions the graph uses. The builder works them out on every save from each tool's package and each type's namespace (tools named `crm.*` may belong to a package with another name), so nobody types them. A type, tool or function from a connector not listed here fails V005 or V007.",
      },
      entry: {
        title: "entry (Entry node)",
        text: "The node every traversal of this graph starts at. It must exist (V002); every other node must be reachable from it or from `defaults.on_prompt_expired` (V003).",
      },
    },
    example: example({
      graph: "resolution_check@1",
      path: ["graph"],
      yaml: `id: resolution_check
version: 1
kind: SUBGRAPH
title: Check whether the problem is solved
description: Ask whether the advice helped, and hand back the next check that was not tried
owner: support-desk`,
    }),
    mistakes: mistakes(
      {
        code: "B001",
        text: "The document's `graph.id` or `graph.kind` differs from the draft (for example after pasting another graph's YAML).",
      },
      { code: "V002", text: "The entry names a node that was renamed or deleted." },
      {
        code: "V005",
        text: "A connector type or function is used but its connector is not listed under connectors.",
      },
    ),
  },
  intents: {
    configure: [
      'Settings → How customers start this (workflows customers start). "Add another way to start" adds one more.',
      '"What the customer wants": a short, specific name for the request, such as “Report a slow job”. The bot reads it to understand customers, so say what makes this request different from others.',
      '"What customers might say": one phrase per line, in each language customers use ("Add a language…"). Write the words customers really use; twenty or more per language help the bot understand them.',
      '"Show on the main menu as": the entry customers can pick from the main menu. "Already on the menu" lists the entries live workflows use. Leave it empty to keep this off the menu.',
    ],
    fields: {
      id: {
        title: "Request code (made for you)",
        text: 'A code made from "What the customer wants" and kept unique, so two live workflows never answer the same request. You never type it. (For developers: `id`, unique among live workflows; going live is refused on a clash.)',
      },
      description: {
        title: "What the customer wants",
        text: "A short, specific name for the request, in plain words. The bot reads it to understand which workflow a customer means. (For developers: `description`.)",
      },
      examples: {
        title: "What customers might say",
        text: "Phrases customers really use to ask for this, one per line, in each language they use. The more real phrases, the better the bot understands; twenty or more per language are best. (For developers: `examples`, by language code.)",
      },
      buttons: {
        title: "Main menu entry (made for you)",
        text: "Puts this way to start on the main menu, so customers can pick it without typing. The code is made from the label; you never type it. (For developers: `buttons`, the menu entry codes.)",
      },
      menu_label: {
        title: "Show on the main menu as",
        text: "The words customers see on the main menu for this way to start, kept exactly as you type them, in each language customers use. Without a label in their language they see the English one, else the workflow’s name. WhatsApp shows 20 characters on a menu button, so keep it short. (For developers: `menu_label`, by language code.)",
      },
      about: {
        title: "How the bot names this request",
        text: "Optional: a short phrase that finishes “we’ll come to … once this is done”, such as “restarting your instance”. One line, at most 60 characters. (For developers: `about`; V043.)",
      },
    },
    example: example({
      graph: "emergency@1",
      path: ["intents"],
      yaml: `  - id: DATA_HALL_EMERGENCY
    description: Smoke, fire, water, sparks or an injured person in a data hall or rack
    buttons:
      - menu.emergency
    examples:
      en:
        - There is smoke coming from my rack
        - Water is dripping on the servers`,
      caption: "abridged: the stored intent has more examples",
    }),
    mistakes: mistakes(
      { code: "V013", text: "A root graph with no intents, or an intent with no examples." },
      {
        code: "B002",
        text: "Another graph's active version already serves the intent. Publishing is allowed; activating is refused (`INTENT_CLASH`).",
      },
      {
        code: "V035",
        text: "A menu label longer than 20 characters: WhatsApp cuts it short on a menu button.",
      },
    ),
  },
  params: {
    configure: [
      'Settings → Advanced → Shared numbers and settings. "Add param", then a name, a kind (string, number, boolean) and a value.',
      "Read a param anywhere as `params.<name>` in expressions and templates.",
    ],
    fields: {
      value: {
        title: "name and value",
        text: "A named constant: a limit, a count, a duration written as text (`24h`). Change a param instead of editing nodes when a number is a business choice. Durations written as text are converted where a duration is expected (`timeout: params.wait`), or explicitly with `duration(params.window)`.",
      },
    },
    example: example({
      graph: "find_account@1",
      path: ["params"],
      yaml: `max_id_tries: 3`,
    }),
    mistakes: mistakes({
      code: "V005",
      text: "An expression reads `params.x` but no param `x` is declared.",
    }),
  },
  context: {
    configure: [
      'Settings → Advanced → Information this workflow keeps: a summary that links to the node that saves each slot; "Edit here" shows one row per slot: name, type, source, freshness and the PII flag. Renaming a slot renames every `ctx.<slot>` that reads it.',
      "Type takes a type expression (suggested from primitives, connector types and `local.*` types).",
      "Freshness is empty (never stale), a class, or a duration such as `15m`.",
    ],
    fields: {
      type: {
        text: "A type expression: a primitive (`string`, `int`, `bool`, `decimal`, `date`, `datetime`, `duration`), `enum[A, B]`, `list<T>`, `map<string, T>`, a connector type (`ns.Type`), `engine.Counter`, or `local.Name` from [Types](section-types).",
      },
      source: {
        text: "Where values come from: `ENTERPRISE`, `CUSTOMER`, `MODEL` or `COMPUTED`. Responses state consequential facts only from `ENTERPRISE` or `COMPUTED` slots. See [Facts](concepts#facts).",
      },
      freshness: {
        text: "How long a value stays valid: `REALTIME` (this wake only), `NEAR` (60 s), `SLOW` (1 h), `STATIC` (24 h) or a duration. Past it the value reads as `UNKNOWN`. See [Freshness](concepts#freshness).",
      },
      pii: { text: "Personal data: redacted in logs and exports. See [PII](concepts#pii)." },
      pattern: {
        text: "Optional: the form of a value the customer gives (a regular expression matched in full). A value read from a message for this slot must match it.",
      },
      describe: {
        text: "Optional: what this value is, in plain words, for the model that reads messages.",
      },
    },
    example: example({
      graph: "resolution_check@1",
      path: ["context"],
      yaml: `untried:
  type: list<string>
  source: COMPUTED
next_check:
  type: string
  source: COMPUTED`,
    }),
    mistakes: mistakes(
      {
        code: "V006",
        text: "A node saves to or reads a ctx path that is not declared here, or reads it before any path has written it.",
      },
      {
        code: "V010",
        text: "A guard reads a `REALTIME` (or otherwise freshness-limited) slot after a question or wait, so it may be `UNKNOWN`, and the node has no `unknown` edge.",
      },
      {
        code: "V005",
        text: "The type names a connector type whose connector is not in `graph.connectors`, or a `local.*` type that is not declared.",
      },
    ),
  },
  types: {
    configure: [
      'Settings → Advanced → Types, "Edit here". "Add type" adds `local.<Name>`; then add its fields with a type and a required flag.',
      "Use local types for `EXTRACT` schemas, `AGENT` outputs and structured context slots.",
    ],
    fields: {
      fields: {
        text: "The fields of the type, each a type expression and whether it is required.",
      },
      "fields.type": {
        title: "fields → type",
        text: "The field's type expression (same forms as a context slot's type).",
      },
      "fields.required": {
        title: "fields → required",
        text: "Whether the field must be present (default true). An optional field a model leaves empty is absent, so `has(ctx.x.field)` is false.",
      },
    },
    example: example({
      graph: "find_account@1",
      path: ["types"],
      yaml: `ScreenshotRead:
  fields:
    account_id:
      type: string
      required: true
    confidence:
      type: decimal
      required: true`,
    }),
    mistakes: mistakes({
      code: "V005",
      text: "A slot or schema names `local.X` but no type `X` is declared here.",
    }),
  },
  responses: {
    configure: [
      'Settings → Advanced → Messages. Each message is titled by the card that says it. Pick the mode, then write the text per language (picked from the list); "Different words on one channel" adds a text for one channel.',
      'Customer details are inserted as chips with "Insert detail" (or "Remember something new"); "Template text" shows the Jinja underneath, checked as you type, with completion of filters, `ctx.*` and `params.*`.',
      "For `LLM_PHRASED` also write the instructions, tick the saved details it may state facts from (the evidence), and write a fallback.",
    ],
    fields: {
      mode: {
        text: "`TEMPLATE`: the text is a Jinja template rendered from ctx. `LLM_PHRASED`: a model phrases the message from instructions and evidence; the engine checks every number, date, amount and identifier in it against the evidence and sends the fallback otherwise.",
      },
      text: {
        text: "Template text per language (`en`, …) and per channel (`default`, `whatsapp`, …). Lookup falls back channel → `default`, language → `en`. See [Templates](templates).",
      },
      instructions: { text: "`LLM_PHRASED` only: what the model should say and must not say." },
      evidence: { text: "`LLM_PHRASED` only: the ctx paths the model may state facts from." },
      attachments: {
        text: "`TEMPLATE` only: an expression that gives a list of `{media_id, file_name}` records to send with the reply, or `[]`.",
      },
      fallback: {
        text: "`LLM_PHRASED` only: the template sent when the phrased text cannot be verified or the model fails.",
      },
    },
    example: example({
      graph: "resolution_check@1",
      path: ["responses"],
      yaml: `ask_solved:
  mode: TEMPLATE
  text:
    en:
      default: Did that solve the problem?`,
      caption: "abridged: one of the graph's responses",
    }),
    mistakes: mistakes(
      {
        code: "V011",
        text: "A node names a response id that does not exist, or a template reads an undeclared variable or uses an unknown filter.",
      },
      { code: "V011", text: "`LLM_PHRASED` without `evidence` or without a `fallback`." },
      {
        text: "A template reads an optional value without `is defined`: a missing variable is an error at run time, never a blank.",
      },
    ),
  },
  policies: {
    configure: [
      'Settings → Advanced → Rules tables, "Edit here". Each policy is a decision table: declare its output columns, then add rules.',
      "Rules are tried top to bottom (reorder with the arrows); each has an id, a `when` (CEL, checked live) and a value per output column.",
      "Each value cell follows its column's type: text for `string` (no quotes needed), a dropdown for an `enum`, a checkbox for `bool`, a number for `int`/`decimal`; ƒ switches a cell to a formula (e.g. `params.code`). Formula cells are checked live.",
      'A last rule with `when: true` is pinned at the bottom as "Otherwise" (add one with the "Add Otherwise row" button).',
      'The "If data is missing" row (`on_unknown`) is used when a rule reads an `UNKNOWN` value.',
    ],
    fields: {
      output: {
        text: "The output fields every rule sets, with types. The `DECIDE` node saves the outputs to its `save_as` slot.",
      },
      "output.type": { title: "output → type", text: "The type of the output column." },
      "output.required": {
        title: "output → required",
        text: "Whether every rule must set this column.",
      },
      rules: { text: "The rows, in order. The first rule whose `when` holds wins." },
      "rules.id": {
        title: "rules → id",
        text: "The rule id, recorded with every decision (scenarios assert it with `decisions`).",
      },
      "rules.when": {
        title: "rules → when",
        text: 'A CEL condition. End with a catch-all rule (`when: "true"`).',
      },
      "rules.then": {
        title: "rules → then",
        text: "The output values. In the table each cell is typed by its column (text, enum, yes/no, number) and ƒ makes it a formula; stored as CEL (text as a quoted literal).",
      },
      on_unknown: {
        text: "The outputs to use when a rule reads an `UNKNOWN` value. Required (V010). The node's `unknown` edge is taken only if the policy itself cannot be evaluated.",
      },
    },
    example: example({
      graph: "restart_instance@1",
      path: ["policies", "cooldown"],
      yaml: `output:
  blocked:
    type: bool
    required: true
  until:
    type: datetime
    required: false
  expired:
    type: bool
    required: true
rules:
  - id: C1_RESTING
    when: ctx.restarts.count >= params.max_restarts && now < ctx.restarts.last_event_at + 
      duration(string(params.cooldown_minutes) + 'm')
    then:
      blocked: true
      until: ctx.restarts.last_event_at + duration(string(params.cooldown_minutes) + 'm')
      expired: false
  - id: C2_RESTED
    when: ctx.restarts.count >= params.max_restarts
    then:
      blocked: false
      expired: true
  - id: C3_FREE
    when: 'true'
    then:
      blocked: false
      expired: false
on_unknown:
  blocked: true
  expired: false`,
      caption: "abridged: one output column and one rule's outputs left out",
    }),
    mistakes: mistakes(
      { code: "V010", text: "A policy without `on_unknown`." },
      {
        code: "V005",
        text: "A rule's `when` or `then` does not compile or reads an undeclared path.",
      },
      { text: "No catch-all last rule: when nothing matches, the decision has no outputs." },
    ),
  },
  prompts: {
    configure: [
      'Settings → Advanced → AI instructions, "Edit here". "Add prompt", name it, and write the instructions.',
      "EXTRACT (`prompt`) and AGENT (`goal`) nodes refer to prompts by name.",
    ],
    fields: {
      text: {
        title: "name and text",
        text: "Plain instructions for the model: what to read, what to return, how to report confidence. The output shape comes from the node (`schema`, `output`), not from the prompt.",
      },
    },
    example: example({
      graph: "find_account@1",
      path: ["prompts"],
      yaml: `read_screenshot: "The image is a screenshot of a cloud dashboard. Find the account ID; it starts with
  \\"AK-\\".\\nReturn it exactly as shown with your confidence from 0 to 1. If you cannot read one, return\\n\\
  a confidence below 0.4.\\n"`,
    }),
    mistakes: mistakes({
      text: "A node names a prompt that does not exist (validation reports the unknown name).",
    }),
  },
  defaults: {
    configure: [
      'Settings → Where and when (root graphs only): "If the customer stops replying, wait [24] [hours]" sets the prompt TTL; Advanced → When the customer stops replying picks the node that takes over.',
    ],
    fields: {
      prompt_ttl: {
        title: "If the customer stops replying, wait",
        text: "How long a question waits for the customer’s answer before it closes politely, for example 24 hours. A card that asks may set its own wait. (For developers: `prompt_ttl`.)",
      },
      on_prompt_expired: {
        title: "When the customer stops replying, go to",
        text: "The card that takes over when a question is not answered in time, even one asked inside a reusable part. It should tell the customer truthfully what happened and then finish. (For developers: `on_prompt_expired`.)",
      },
      allow_prefetch_data: {
        text: "On unless set to false: look-ups may use data fetched ahead for this customer while it is fresh. Switch it off to always ask the connector.",
      },
      on_human_request: {
        text: "Optional, root graphs only: the node that takes over when the customer asks for a person during this workflow. It must reach a sink (V038).",
      },
    },
    example: example({
      graph: "restart_instance@1",
      path: ["defaults"],
      yaml: `prompt_ttl: 12h
on_prompt_expired: expired_close`,
    }),
    mistakes: mistakes({
      code: "V017",
      text: "A root graph without `prompt_ttl` or `on_prompt_expired`, or the node does not exist or cannot reach a sink.",
    }),
  },
  interface: {
    configure: [
      "Settings → Advanced → What other workflows pass in and get back (subgraphs only): typed inputs, typed outputs, and the outcome codes.",
      "Callers pass inputs in their `SUBGRAPH` node's `input`; each outcome becomes an edge label on that node.",
    ],
    fields: {
      inputs: {
        text: "What callers pass, each with a type and a required flag. Read inside the subgraph as `input.<name>`.",
      },
      "inputs.type": { title: "inputs → type", text: "The input's type expression." },
      "inputs.required": { title: "inputs → required", text: "Whether every caller must pass it." },
      outputs: {
        text: "What the subgraph returns: its `COMPLETE` nodes set them in `output`, and the caller saves them (`save_as`).",
      },
      outcomes: {
        text: "The outcome codes the subgraph can end with (the `outcome` of its `COMPLETE` nodes). Every caller needs an edge for each (V012).",
      },
    },
    example: example({
      graph: "handoff@1",
      path: ["interface"],
      yaml: `inputs:
  topic:
    type: string
    required: false
outcomes:
  - STAYED
  - WITH_ENGINEER`,
    }),
    mistakes: mistakes(
      { code: "V013", text: "A subgraph without an interface." },
      {
        code: "V012",
        text: "A caller lacks an edge for one of the outcomes (add the outcome, then update every caller).",
      },
    ),
  },
  requires: {
    configure: [
      'Settings → Where and when: "Where can customers use this?" ticks the channels (all by default, which stores an empty list). Advanced → Who can use it sets the assurance level.',
    ],
    fields: {
      assurance: {
        title: "Who can use it",
        text: "How sure we must be of who the customer is before it starts: anyone; their phone or chat matches a customer record; or verified with a one-time code. Reusable parts do not have it: they run for whoever their workflow runs for. (For developers: `L0`, `L1`, `L2`; see [Assurance](concepts#assurance).)",
      },
      channels: {
        title: "Where can customers use this?",
        text: "The places customers can reach this workflow, such as Website chat or WhatsApp. All of them by default, including places added later. (For developers: `channels`; an empty list means every channel.)",
      },
    },
    example: example({
      graph: "restart_instance@1",
      path: ["requires"],
      yaml: `assurance: L1
channels:
  - WEB
  - WHATSAPP
  - CLI`,
    }),
    mistakes: mistakes({
      text: "Leaving channels empty when the graph only works where buttons are available.",
    }),
  },
}

function fieldEntries(section: SectionKey, help: SectionHelp): HelpEntry[] {
  const def = SECTION_DEFS[section]
  const nested = NESTED_DEFS[section] ?? {}

  return Object.entries(help.fields).map(([name, text]) => {
    const [head = name, child] = name.split(".")
    const owner = child !== undefined ? nested[head] : def
    const fieldEntry = field({
      anchor: name,
      title: text.title ?? name,
      blocks: [p(text.text), ...(text.more ?? [])],
    })

    if (owner) fieldEntry.schema = { scope: "section", def: owner, field: child ?? head }

    return fieldEntry
  })
}

/**
 * Each section's guide title in the words Settings uses: the blocks an
 * author sees first, then Advanced. The YAML key is a search keyword only.
 */
export const SECTION_TITLES: Record<SectionKey, string> = {
  graph: "About this workflow",
  intents: "How customers start this",
  requires: "Where and who",
  defaults: "When the customer stops replying",
  responses: "Messages",
  params: "Shared numbers and settings",
  context: "Information the workflow keeps",
  types: "Kinds of record",
  policies: "Rules tables",
  prompts: "AI instructions",
  interface: "What a reusable part takes and gives back",
}

/** The sections an author meets in Settings; the rest are for developers. */
const SECTION_GROUP: Record<SectionKey, "Settings" | "For developers"> = {
  graph: "Settings",
  intents: "Settings",
  requires: "Settings",
  defaults: "Settings",
  responses: "Settings",
  interface: "Settings",
  params: "For developers",
  context: "For developers",
  types: "For developers",
  policies: "For developers",
  prompts: "For developers",
}

function sectionTopicOf(section: SectionKey): HelpTopic {
  const help = HELP[section]

  return {
    id: sectionTopic(section),
    group: SECTION_GROUP[section],
    title: SECTION_TITLES[section],
    summary: SECTION_HELP[section],
    entries: [
      entry({
        anchor: "configure",
        title: "How to configure it",
        blocks: [ordered(...help.configure)],
      }),
      entry({
        anchor: "field-list",
        title: "Field by field (for developers)",
        blocks: [
          p(
            `What each field of ${section === "graph" ? "the graph header" : `\`${section}\``} means in the saved document.`,
          ),
        ],
        extra: { keywords: [section] },
      }),
      ...fieldEntries(section, help),
      entry({ anchor: "example", title: "Example", blocks: [help.example] }),
      entry({ anchor: "mistakes", title: "Common mistakes", blocks: [help.mistakes] }),
      ...(help.extra ?? []),
    ],
  }
}

/** One topic per graph-level section, in `SECTIONS` order. */
export const SECTION_TOPICS: readonly HelpTopic[] = SECTIONS.map(sectionTopicOf)

/** The field names each section topic documents (for the "?" coverage test). */
export function sectionFieldNames(section: SectionKey): readonly string[] {
  return Object.keys(HELP[section].fields)
}
