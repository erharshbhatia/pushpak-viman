/**
 * What a node card says: the story of the node instead of its
 * id and type. A talk node shows what the bot says (the first ~80 characters, in the default
 * language) and its answer buttons; a lookup or action shows the business action and what it
 * saves; a wait says what it waits for and for how long; a BRANCH lists its decisions; an
 * ending says how it ends. The name is the node's `title` when it has one,
 * else derived from what the node does; the canvas then makes names unique and reads a
 * meaningful id when the derived name only says the kind (`node-names.ts`). The raw id
 * is never shown.
 *
 * Everything comes from the node's config, the document (responses, params, context) and the
 * catalog (tool titles and business errors when the catalog has them, else the tool name in
 * words; named types for the order of a switch's values). Pure; engine-generic.
 */

import { defined } from "@/shared/lib/defined"
import { lookup } from "@/shared/lib/guards"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { unreachable } from "@/shared/lib/unreachable"

import { agentTools } from "./agent-tools"
import { readLabelMap } from "./answer-labels"
import type { CompareOp, Condition, Rule, TimeOp } from "./condition/ast"
import { describeCondition } from "./condition/describe"
import { enumValues } from "./condition/fields"
import { parseCondition, parseFieldPath } from "./condition/parse"
import { dataScope, type NamedTypeFields, type ScopeEntry } from "./data-scope"
import { pathName } from "./details/details"
import { parseTemplate, type TemplatePart } from "./details/template"
import type { ExitContext } from "./exit-plan"
import { isGeneratedId, isOwnSlot, isPlaceholderName, ownResultWords, talkName } from "./name-words"
import { labelOfPath, wordScope } from "./scope-words"
import { specParams, specResponses } from "./spec"
import { durationText, firstChars, humanise, humaniseTool, pathWords } from "./words"

/** How many characters of a message a card shows. */
const MESSAGE_CHARS = 80

/** What the catalog says about one tool, in words (titles and error labels are optional). */
export interface ToolWords {
  title?: string | undefined
  businessErrors: { code: string; label?: string | undefined }[]
}

/** The catalog, as far as the cards need it. */
export interface StoryVocabulary {
  tools: ReadonlyMap<string, ToolWords>
  /** Named types (`acme.OrderUpdate` → fields), for the declared order of enum values. */
  namedTypes: readonly NamedTypeFields[]
  /** Subgraph ref (`find_account@1`) → its title. */
  subgraphs: ReadonlyMap<string, string>
  /** Plain labels of enum values, when the catalog has them: type or field → value → label. */
  valueLabels?: ReadonlyMap<string, Readonly<Record<string, string>>>
  /** Event source name (`instance_operation`) → its plain title ("Restart updates from the operations desk"). */
  eventSources?: ReadonlyMap<string, string>
}

/** No catalog words: tools, types and flows read from their ids. */
export const NO_VOCABULARY: StoryVocabulary = {
  tools: new Map(),
  namedTypes: [],
  subgraphs: new Map(),
}

/** The parts of the document the cards read, prepared once per document. */
export interface StoryDoc {
  responses: JsonObject
  params: JsonObject
  /** Every readable field with its type (context slots and their fields). */
  scope: readonly ScopeEntry[]
  /**
   * The same fields in the catalog's words ("ECC case › Stage", value labels), so cards name a
   * field as the panels do.
   */
  fields: readonly ScopeEntry[]
  /** The language messages are shown in (the author's default). */
  language: string
  /**
   * A detail's name as the message box's chip shows it, last part only ("ID", "Ticket
   * number"): cards and the names made from them never show a slot.
   */
  detailName?: (path: string) => string
}

/** The document as stories read it: responses, scope and worded fields. */
export function storyDoc(spec: JsonObject, vocabulary: StoryVocabulary): StoryDoc {
  const responses = specResponses(spec)
  const scope = dataScope({ spec, namedTypes: vocabulary.namedTypes })
  const fields = wordScope({
    scope,
    spec,
    vocabulary: {
      types: vocabulary.namedTypes,
      valueLabels: vocabulary.valueLabels ?? new Map(),
    },
  })

  return {
    responses,
    params: specParams(spec),
    scope,
    fields,
    language: defaultLanguage(responses),
    detailName: (path) =>
      inSentence(pathName({ path, spec, types: vocabulary.namedTypes }).split(" › ").pop() ?? path),
  }
}

/** A name as it reads inside a sentence: "quoted amount", but "ID" stays as it is. */
function inSentence(name: string): string {
  return /^[A-Z][a-z]/.test(name) ? name.charAt(0).toLowerCase() + name.slice(1) : name
}

/** A split case value in words: yes/no for a boolean, else the value made readable. */
function caseWord(value: string): string {
  if (value === "true") return "Yes"

  if (value === "false") return "No"

  return humanise(value)
}

/** `en` when any message has it, else the first language used. */
function defaultLanguage(responses: JsonObject): string {
  const seen: string[] = []

  for (const raw of Object.values(responses)) {
    for (const lang of Object.keys(asObject(asObject(raw).text)))
      if (!seen.includes(lang)) seen.push(lang)
  }

  return seen.includes("en") ? "en" : (seen[0] ?? "en")
}

/** What a story line says: an action, what it saves, a wait, a decision, an end or a note. */
export type StoryLineKind = "action" | "saves" | "wait" | "decide" | "end" | "note"

/** One line of a node's story. */
interface StoryLine {
  kind: StoryLineKind
  text: string
}

/** A node in plain words: its name, kind, message, buttons and lines. */
export interface Story {
  /** The node's name: its `title`, else derived from what it does. */
  title: string
  /** Small secondary badge: the kind of node in a word ("Talk", "Look up", ...). */
  kind: string
  /** What the bot says (cut to MESSAGE_CHARS), when it says something. */
  message: string | null
  /** Answer buttons, in order. */
  buttons: string[]
  lines: StoryLine[]
  /** Words and order for the node's exits. */
  exits: ExitContext
  /** A switch's values in declared order (all of them, connected or not), for the decision list. */
  cases: string[] | null
  /** Everything a search may match: name, message, buttons, actions. */
  searchText: string
}

/** A stored node, as stories read it. */
export interface StoryNode {
  id: string
  type: string
  config: JsonObject
}

const KIND = {
  COLLECT: "Talk",
  CONFIRM: "Talk",
  CHOOSE: "Talk",
  INFORM: "Talk",
  RESPOND: "Talk",
  FETCH: "Look up",
  ACT: "Action",
  SET: "Set",
  DECIDE: "Decide",
  // A split has its own badge, not the rules step's.
  BRANCH: "Split",
  WAIT_EVENT: "Wait",
  WAIT_TIMER: "Wait",
  HANDOFF: "Person",
  EXTRACT: "AI",
  AGENT: "AI",
  COMPLETE: "End",
  FAIL: "End",
  SUBGRAPH: "Reuse",
} satisfies Record<string, string>

/** A node type's kind in a word ("Talk", "Look up", …). */
function kindOf(type: string): string {
  return lookup(KIND, type) ?? "Step"
}

/** The node's own name when it has one (the optional `title`), else null. */
export function ownTitle(config: JsonObject): string | null {
  const title = config.title

  if (typeof title !== "string" || title.trim() === "") return null

  // A kind-of-step placeholder an earlier build saved as the name is not the author's.
  return isPlaceholderName(title) ? null : title.trim()
}

/**
 * A template's text for a card: `{{ ctx.order.order_no | x }}` → "‹order no›" (or the detail's
 * name, with `detailName`), blocks dropped. A value said in words (`{% if P == 'A' %}…`, the
 * Insert menu's "in words") reads as one detail, not as every label it may say.
 */
export function plainTemplate(text: string, detailName?: (path: string) => string): string {
  const named = (path: string) => {
    const words = detailName ? detailName(path) : pathWords(path).split(" ").slice(-2).join(" ")

    return `‹${words || "…"}›`
  }
  const read = (parts: readonly TemplatePart[]): string =>
    parts
      .map((part) => {
        switch (part.kind) {
          case "text":
            return part.text
          case "detail": {
            const path = part.path ?? /[A-Za-z_][\w.]*/.exec(part.source.slice(2))?.[0] ?? ""

            return named(path)
          }

          case "words":
            return named(part.path)
          case "when":
            return read(part.inner)
          case "tag":
            return " "
          default:
            return unreachable(part)
        }
      })
      .join("")

  return read(parseTemplate(text)).replace(/\s+/g, " ").trim()
}

/**
 * The plain text of response `id` in `doc.language` (else `en`, else any; default
 * channel, else any); "(written by AI) <instructions>" for an AI-written one; null when missing.
 */
export function responseText(doc: StoryDoc, id: unknown): string | null {
  if (typeof id !== "string" || id === "") return null

  const response = asObject(doc.responses[id])
  const byLang = (block: JsonValue | undefined): string | null => {
    const langs = asObject(block)
    const variants = asObject(langs[doc.language] ?? langs.en ?? Object.values(langs)[0])
    const text = variants.default ?? Object.values(variants)[0]

    return typeof text === "string" ? text : null
  }
  const text = byLang(response.text) ?? byLang(response.fallback)

  if (text) return plainTemplate(text, doc.detailName)

  if (typeof response.instructions === "string") return `(written by AI) ${response.instructions}`

  return null
}

/** `'UPI': 'UPI', 'CARD': 'Card'` pairs in a label template (a dict lookup), as a map. */
function templateLabels(doc: StoryDoc, id: unknown): Record<string, string> {
  if (typeof id !== "string") return {}

  const block = asObject(asObject(doc.responses[id]).text)
  const variants = asObject(block[doc.language] ?? block.en ?? Object.values(block)[0])
  const text = variants.default

  if (typeof text !== "string") return {}

  // The same reader as the node panel's answers (the generated template or a lookup).
  return readLabelMap(text)
}

const text = (v: JsonValue | undefined): string => (typeof v === "string" ? v : "")

/** The slot a `ctx.<slot>` save target names (`ctx.order` → `order`), else the text itself. */
function slotName(path: string): string {
  return /^ctx\.([A-Za-z0-9_]+)$/.exec(path.trim())?.[1] ?? path
}

/** "Support ticket updates" → "support ticket updates" (an acronym such as "GPU" is kept). */
function lowerFirst(words: string): string {
  return /^[A-Z][a-z]/.test(words) ? words.charAt(0).toLowerCase() + words.slice(1) : words
}

/** A duration field (`72h`, `params.wait`) in words, resolving a parameter to its value. */
function durationOf(doc: StoryDoc, value: JsonValue | undefined): string | null {
  const raw = text(value).trim()

  if (!raw) return null

  const param = /^params\.(\w+)$/.exec(raw)
  const literal = param ? text(doc.params[defined(param[1], "param[1]")]) : raw

  return durationText(literal)
}

/**
 * Where a value is saved, in words: `ctx.order` → "order". A value named after the node itself
 * (`ctx.collect_1`, `ctx.check_if_ticket_can_be_opened`) reads "the answer" / "the result":
 * the node's name already says what it is.
 */
function savesText(paths: readonly string[], node?: Pick<StoryNode, "id" | "type">): string | null {
  const words = paths.flatMap((p) => {
    const said = pathSaves(p, node)

    return said ? [said] : []
  })

  return words.length ? `saves: ${[...new Set(words)].join(", ")}` : null
}

/** What saving `p` reads as: the node's own result in words, else the path in words. */
function pathSaves(p: string, node?: Pick<StoryNode, "id" | "type">): string {
  const slot = /^ctx\.([A-Za-z0-9_]+)$/.exec(p.trim())?.[1]

  if (node && slot && isOwnSlot({ slot, nodeId: node.id })) return ownResultWords(node.type)

  return pathWords(p)
}

function toolWords(
  vocabulary: StoryVocabulary,
  tool: string,
): { title: string; errors: ToolWords["businessErrors"] } {
  const known = vocabulary.tools.get(tool)

  return { title: known?.title?.trim() || humaniseTool(tool), errors: known?.businessErrors ?? [] }
}

interface SwitchCasesInput {
  doc: StoryDoc
  vocabulary: StoryVocabulary
  switchText: string
}

/** A switch's field, its declared values and their labels (when the type is an enum). */
function switchCases({ doc, vocabulary, switchText }: SwitchCasesInput): {
  field: string
  values: string[] | null
  labels: Record<string, string>
} {
  const path = parseFieldPath(switchText) ?? switchText
  const entry = doc.scope.find((f) => f.path === path)
  const type = entry?.type ?? null
  const values = enumValues(type) ?? (type === "bool" ? ["true", "false"] : null)
  const labels = {
    ...vocabulary.valueLabels?.get(path),
    ...(type ? vocabulary.valueLabels?.get(type) : {}),
  }

  // The field as the split panel names it: "ECC case › Stage", not "get the ecc case stage".
  return { field: labelOfPath(doc.fields, path), values, labels }
}

/**
 * A guard (`when`) in words for a decision row: "If Order › Status is “Paid”". Given the
 * document's worded fields, fields read as the panels name them and values as the catalog's
 * words ("If the opt in opted in is yes").
 */
export function conditionText(when: JsonValue | undefined, fields?: readonly ScopeEntry[]): string {
  if (when === undefined || when === null) return "Otherwise"

  const source = typeof when === "string" ? when : JSON.stringify(when)

  if (source.trim() === "") return "If … (condition to set)"

  const parsed = parseCondition(source)
  const words = parsed.ok ? describeCondition(parsed.condition, fields) : ""

  return words ? `If ${words}` : "If a custom condition holds"
}

const OPPOSITE = {
  "==": "!=",
  "!=": "==",
  ">": "<=",
  ">=": "<",
  "<": ">=",
  "<=": ">",
} satisfies Record<CompareOp, CompareOp>

/** The time comparisons turned around (the subset of `OPPOSITE` a time rule can hold). */
const TIME_OPPOSITE = {
  ">": "<=",
  ">=": "<",
  "<": ">=",
  "<=": ">",
} satisfies Record<TimeOp, TimeOp>

/** One rule turned around ("exists" → "does not exist"), or null when it has no plain opposite. */
function oppositeRule(rule: Rule): Rule | null {
  switch (rule.kind) {
    case "compare":
    case "size":
      return { ...rule, op: OPPOSITE[rule.op] }
    case "in":
    case "exists":
    case "truthy":
    case "member":
    case "matches":
    case "within":
      return { ...rule, negated: !rule.negated }
    case "items":
      return rule.quantifier === "all"
        ? null
        : { ...rule, quantifier: rule.quantifier === "any" ? "none" : "any" }
    case "time":
      return { ...rule, op: TIME_OPPOSITE[rule.op] }
    default:
      return unreachable(rule)
  }
}

/**
 * The way out a step takes when its "run only if" condition does not hold, in words that read
 * forwards: "If Update › Tracking link does not exist". A condition with no plain opposite reads
 * "If this does not hold: …".
 */
export function skipText(
  guard: JsonValue | undefined,
  fields?: readonly ScopeEntry[],
): string | null {
  const source = typeof guard === "string" ? guard : ""

  if (source.trim() === "") return null

  const parsed = parseCondition(source)

  if (!parsed.ok) return null

  const condition: Condition = parsed.condition
  const single =
    condition.kind === "group" && condition.items.length === 1 && !condition.negated
      ? defined(condition.items[0], "condition.items[0]")
      : condition
  const turned = single.kind === "group" ? null : oppositeRule(single)

  if (turned) {
    const words = describeCondition(turned, fields)

    if (words) return `If ${words}`
  }

  const words = describeCondition(condition, fields)

  return words ? `If this does not hold: ${words}` : null
}

/**
 * Why a FAIL ends, for its card: typed words as written, a saved field by its label, any other
 * formula as "worked out when it happens" — never the expression itself.
 */
function reasonWords(doc: StoryDoc, raw: string): string | null {
  const source = raw.trim()

  if (!source) return null

  const quoted = /^(['"])([\s\S]*)\1$/.exec(source)

  if (quoted)
    return defined(quoted[2], "quoted[2]").trim()
      ? `Why: ${firstChars(defined(quoted[2], "quoted[2]").trim(), 60)}`
      : null

  if (/^(ctx|params|turn|conversation)\.[A-Za-z0-9_.]+$/.test(source))
    return `Why: ${labelOfPath(doc.fields, source)}`

  if (/^[A-Za-z][\w\s,.'-]*$/.test(source) && !source.includes("."))
    return `Why: ${firstChars(source, 60)}`

  return "Why: worked out when it happens"
}

interface StoryOfInput {
  node: StoryNode
  doc: StoryDoc
  vocabulary: StoryVocabulary
}

/** A node's story: what it says, does and saves, in plain words. */
export function storyOf({ node, doc, vocabulary }: StoryOfInput): Story {
  const { type, config } = node
  const lines: StoryLine[] = []
  const buttons: string[] = []
  const exits: ExitContext = { type }
  let message: string | null = null
  let derived: string
  let cases: string[] | null = null
  const line = (kind: StoryLineKind, value: string | null | undefined) => {
    if (value) lines.push({ kind, text: value })
  }

  switch (type) {
    case "INFORM":
    case "RESPOND": {
      message = responseText(doc, config.message)
      derived =
        talkName({ type, message }) ??
        (type === "INFORM" ? "Tell the customer" : "Reply to the customer")

      if (!message) line("note", "No message yet")

      break
    }

    case "CONFIRM": {
      message = responseText(doc, config.prompt)
      derived = talkName({ type, message }) ?? "Ask yes or no"
      buttons.push("Yes", "No")

      if (!message) line("note", "No question yet")

      break
    }

    case "COLLECT": {
      message = responseText(doc, config.prompt)
      const slot = asObject(config.slot)
      // A saved value the builder named after the node (`collect_1`) does not name the question.
      const named =
        [text(slot.name), slotName(text(config.save_as))].find(
          (n) => n && !isOwnSlot({ slot: n, nodeId: node.id }),
        ) ?? ""
      const what = named ? pathWords(named) : ""

      derived =
        talkName({ type, message }) ??
        (what ? `Ask for ${humanise(what).toLowerCase()}` : "Ask for a detail")

      if (typeof config.max_attempts === "number") exits.maxAttempts = config.max_attempts

      line("saves", savesText([text(config.save_as)].filter(Boolean), node))

      if (!message) line("note", "No question yet")

      break
    }

    case "CHOOSE": {
      message = responseText(doc, config.prompt)
      const saved = slotName(text(config.save_as))
      const what = saved && !isOwnSlot({ slot: saved, nodeId: node.id }) ? pathWords(saved) : ""

      derived = talkName({ type, message }) ?? (what ? `Pick ${what}` : "Offer a choice")
      const labels = templateLabels(doc, config.choice_labels)
      const choices = Array.isArray(config.choices)
        ? config.choices.flatMap((c) => {
            const choice = text(c)

            return choice ? [choice] : []
          })
        : []

      for (const c of choices) buttons.push(labels[c] ?? humanise(c))

      // Each fixed answer may have its own exit (`choice.<answer>`), shown by its button.
      exits.answers = choices
      exits.answerLabels = Object.fromEntries(choices.map((c) => [c, labels[c] ?? humanise(c)]))

      if (choices.length === 0 && config.options)
        line("note", `Options from: ${pathWords(text(config.options))}`)

      const extra = Array.isArray(config.extra_options) ? config.extra_options.map(asObject) : []
      const optionLabels: Record<string, string> = {}

      for (const option of extra) {
        const id = text(option.id)

        if (!id) continue

        const label = responseText(doc, option.label) ?? humanise(id)

        optionLabels[id] = label
        buttons.push(label)
      }

      exits.optionLabels = optionLabels
      line("saves", savesText([text(config.save_as)].filter(Boolean), node))

      if (!message) line("note", "No question yet")

      break
    }

    case "FETCH": {
      const calls = Object.values(asObject(config.calls)).map(asObject)
      const errors: ToolWords["businessErrors"] = []
      const titles: string[] = []

      for (const call of calls) {
        const tool = text(call.tool)

        if (!tool) continue

        const words = toolWords(vocabulary, tool)

        titles.push(words.title)

        for (const e of words.errors) if (!errors.some((x) => x.code === e.code)) errors.push(e)
      }

      exits.businessErrors = errors
      derived = titles[0] ?? "Look up data"

      if (titles.length > 1) line("action", `Also: ${titles.slice(1).join(", ")}`)

      if (titles.length === 0) line("note", "Pick what to look up")

      line(
        "saves",
        savesText(
          calls.flatMap((c) => {
            const slot = text(c.save_as)

            return slot ? [slot] : []
          }),
          node,
        ),
      )
      break
    }

    case "ACT": {
      const tool = text(config.tool)
      const words = tool ? toolWords(vocabulary, tool) : null

      derived = words?.title ?? "Do an action"

      if (!words) line("note", "Pick the action")

      line("saves", savesText([text(config.save_as)].filter(Boolean), node))
      break
    }

    case "SET": {
      const slots = Object.keys(asObject(config.set))

      derived = slots.length ? `Set ${slots.map(pathWords).join(", ")}` : "Set a value"
      break
    }

    case "DECIDE": {
      const policy = text(config.policy)

      derived =
        policy && !isGeneratedId(policy)
          ? `Decide: ${humanise(policy).toLowerCase()}`
          : "Decide by rules"
      line("saves", savesText([text(config.save_as)].filter(Boolean), node))
      break
    }

    case "BRANCH": {
      const switchOn = text(config.switch).trim()

      if (switchOn) {
        const found = switchCases({ doc, vocabulary, switchText: switchOn })

        derived = `Split by ${found.field}`
        cases = found.values
        exits.caseOrder = found.values ?? undefined
        exits.caseLabels = Object.fromEntries(
          (found.values ?? []).map((v) => [v, found.labels[v] ?? caseWord(v)]),
        )
        line("decide", derived)
      } else {
        derived = "Split the path"
      }

      break
    }

    case "WAIT_EVENT": {
      const source = text(config.source)
      const limit = durationOf(doc, config.timeout)
      const titled = source ? vocabulary.eventSources?.get(source) : undefined
      // One wording for the card's name and its line: the catalog's title of the source.
      const waited = titled ?? (source ? `${humanise(source).toLowerCase()} updates` : "an update")

      derived = `Wait for ${titled ? lowerFirst(titled) : waited}`
      line("wait", `Waits for: ${waited}`)

      if (limit) line("wait", `Gives up after ${limit}`)

      break
    }

    case "WAIT_TIMER": {
      const how = durationOf(doc, config.duration)

      derived = how ? `Wait ${how}` : "Wait for a time"
      line("wait", how ? `Waits ${how}, then continues` : "Waits, then continues")
      break
    }

    case "HANDOFF": {
      derived = "Hand to a person"
      const queue = text(config.queue)

      if (queue) line("action", `Team: ${humanise(queue).toLowerCase()}`)

      message = responseText(doc, config.message ?? config.customer_message)
      break
    }

    case "EXTRACT": {
      derived = "Read details with AI"
      line("saves", savesText([text(config.save_as)].filter(Boolean), node))
      break
    }

    case "AGENT": {
      derived = "Investigate with AI"
      const tools = agentTools(config.tools).map((t) => t.name)

      if (tools.length > 0)
        line(
          "action",
          `May look up: ${tools.map((t) => toolWords(vocabulary, t).title).join(", ")}`,
        )

      line("saves", savesText([text(config.save_as)].filter(Boolean), node))
      break
    }

    case "SUBGRAPH": {
      const ref = text(config.graph)

      derived =
        vocabulary.subgraphs.get(ref) ??
        (ref ? humanise(ref.split("@")[0] ?? ref) : "Run another flow")
      break
    }

    case "COMPLETE": {
      const outcome = text(config.outcome)

      derived = outcome ? `Finish: ${humanise(outcome).toLowerCase()}` : "Finish"
      line("end", outcome ? `Ends: ${humanise(outcome)}` : "Ends the flow")
      message = responseText(doc, config.message)
      break
    }

    case "FAIL": {
      derived = "Ends with a problem"
      line("end", reasonWords(doc, text(config.reason)))
      break
    }

    default:
      derived = humanise(type)
  }

  const title = ownTitle(config) ?? derived

  // A split named after its field already says "Split by …": no second line saying it again.
  if (type === "BRANCH" && title === derived) {
    for (let i = lines.length - 1; i >= 0; i--)
      if (defined(lines[i], "lines[i]").kind === "decide") lines.splice(i, 1)
  }

  // A named lookup or action still says which business action it does ("Open ticket" →
  // "Does: Create support ticket").
  if (
    (type === "FETCH" || type === "ACT") &&
    title !== derived &&
    !lines.some((l) => l.kind === "note")
  ) {
    lines.unshift({ kind: "action", text: `Does: ${derived}` })
  }

  const shown = message ? firstChars(message, MESSAGE_CHARS) : null
  const searchText = [title, message ?? "", ...buttons, ...lines.map((l) => l.text)]
    .join(" \n ")
    .toLowerCase()

  return { title, kind: kindOf(type), message: shown, buttons, lines, exits, cases, searchText }
}
