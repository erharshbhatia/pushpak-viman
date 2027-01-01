import { defined } from "@/shared/lib/defined"
/**
 * Plain-language errors: a
 * validation diagnostic or a live-check error becomes one plain sentence ("‘Ask: Which
 * problem?’ needs to say where it goes for “When they pick an answer”"). Nodes are called by
 * their names (`entities/flow/model/node-names.ts`) when the caller passes them, exits by their
 * plain words, and an empty canvas is asked for a first step. The code and the engine's message are
 * kept apart (`code`, `detail`) for a developer's tooltip; screens show only the sentence. Every
 * validation code has a sentence; the engine's common messages (CEL syntax, unknown names, missing
 * fields, schema patterns) get specific ones. Every sentence names its subject: a field by its
 * label, a shared setting, saved detail or message by its name, given `FindingWords`. Pure: no
 * React.
 */
import { lookup } from "@/shared/lib/guards"

import { nodeIdOfPath } from "./document"
import { exitText } from "./exit-plan"
import { humanize } from "./ids"

/** A validation finding as the engine reports it. */
export interface DiagnosticLike {
  code: string
  message: string
  severity?: "error" | "warning"
  yaml_path?: string
  hint?: string | null
  /** Set by `anchorFindings` on a value read before every path saved it: where to fix it. */
  skip?: { reader: string; value: string; node: string; exit: string }
}

/** A finding in plain words, with the engine's own message kept. */
interface PlainMessage {
  /** The plain sentence, shown first. */
  sentence: string
  code: string
  /** The engine's own message (and hint), shown second. */
  detail: string
  /** The node the finding is about, when it is about one. */
  node: string | null
}

/**
 * What a sentence may name besides nodes: a node field's label (a tool input's catalog
 * title, a panel field's label), a message's text, an action's title. All optional: without
 * them a sentence falls back to plain words made from the path.
 */
export interface FindingWords {
  /** The label of a node's field, by the path inside the node (`['input', 'account_id']`). */
  fieldLabel?: (nodeId: string, path: readonly (string | number)[]) => string | null
  /** A message's text (English), by its response id. */
  messageText?: (responseId: string) => string | null
  /** An action's title, by its tool name. */
  toolTitle?: (tool: string) => string | null
}

/** What a missing node field means, finishing "‘node’ needs …". */
const FIELD_NEEDS = {
  slot: "to know where to save the answer",
  save_as: "to know where to save the result",
  tool: "an action picked from the list",
  prompt: "a question to ask",
  message: "a message to send",
  goal: "a goal (a prompt)",
  policy: "at least one rule",
  graph: "a ready-made flow to run",
  source: "something to wait for",
  duration: "to know how long to wait",
  reason_codes: "at least one reason",
  queue: "a team to hand the customer to",
  summary: "a note for the person who takes over",
  reason: "a reason",
  outcome: "an outcome",
  set: "at least one value to set",
  key: "an action to follow: tick “Keep this flow updated about it” on the action that starts it",
  schema: "a schema (a type to fill)",
  from: "something to read from",
  calls: "at least one tool call",
  tools: "at least one tool",
  max_iterations: "a step limit",
  token_budget: "a size budget",
  output: "at least one output field",
  input: "its inputs",
  idempotency_key: "a duplicate-prevention key",
  entry: "a first step",
  type: "a kind of step",
  name: "a name",
  options: "a list of options",
  option_id: "a text for each extra button",
  option_label: "a text for each extra button",
  timeout: "a timeout",
} satisfies Record<string, string>

/** Everything after the expression and before the column, for expression messages. */
interface ExpressionParts {
  source: string | null
  problem: string
  column: number | null
}

interface ExpressionPartsInput {
  message: string
  source?: string | null
}

/** `expression 'x': problem (column 3)` (compile), `problem (in 'x')` (lint), or bare. */
function expressionParts({ message, source }: ExpressionPartsInput): ExpressionParts {
  const compile = /^expression (['"])([\s\S]*)\1: ([\s\S]*?)(?: \(column (\d+)\))?$/.exec(message)

  if (compile)
    return {
      source: defined(compile[2], "compile[2]"),
      problem: defined(compile[3], "compile[3]"),
      column: compile[4] ? Number(compile[4]) : null,
    }

  const lint = /^([\s\S]*?) \(in (['"])([\s\S]*)\2\)$/.exec(message)

  if (lint)
    return {
      source: defined(lint[3], "lint[3]"),
      problem: defined(lint[1], "lint[1]"),
      column: columnOf(defined(lint[1], "lint[1]")),
    }

  return { source: source ?? null, problem: message, column: columnOf(message) }
}

function columnOf(text: string): number | null {
  const match = /column (\d+)/.exec(text)

  return match ? Number(match[1]) : null
}

const q = (name: string) => `‘${name}’`

/** A lone `=` (not `==`, `!=`, `<=`, `>=`) outside quotes. */
function hasLoneEquals(source: string): boolean {
  return /(^|[^=!<>])=($|[^=])/.test(stripStrings(source))
}

function stripStrings(source: string): string {
  return source.replace(/'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*"/g, "''")
}

interface CountInput {
  text: string
  ch: string
}

function count({ text, ch }: CountInput): number {
  return text.split(ch).length - 1
}

interface PlainExpressionInput {
  problem: string
  source: string | null
}

/** Plain words for a CEL problem (compile or reference), given the source when known. */
export function plainExpression({ problem, source }: PlainExpressionInput): string | null {
  const unknownName = /unknown name '([^']+)'/.exec(problem)

  if (unknownName) {
    const name = defined(unknownName[1], "unknownName[1]")

    if (/^[A-Za-z_][A-Za-z0-9_]*$/.test(name) && !["ctx", "params", "input"].includes(name)) {
      return `${q(name)} is not a field this workflow knows. Text values need quotes — or pick Text mode.`
    }

    return `${q(name)} is not something this workflow can read.`
  }

  if (/syntax error|could not be rewritten/.test(problem)) {
    // An empty input is not a typo: nothing was chosen yet.
    if ((source !== null && source.trim() === "") || /expression ''/.test(problem)) {
      return "This still needs a value: choose where it comes from."
    }

    if (source !== null) {
      const plain = stripStrings(source)

      if (
        count({ text: source.replace(/\\./g, ""), ch: "'" }) % 2 === 1 ||
        count({ text: source.replace(/\\./g, ""), ch: '"' }) % 2 === 1
      ) {
        return "A quote is not closed: text starts and ends with the same quote mark."
      }

      if (hasLoneEquals(source)) return "Use == to compare (a single = is not allowed)."

      if (/\b(and|or|not)\b/.test(plain)) return "Use && for “and”, || for “or”, and ! for “not”."

      if (count({ text: plain, ch: "(" }) !== count({ text: plain, ch: ")" }))
        return "A bracket ( ) is not closed."

      if (count({ text: plain, ch: "[" }) !== count({ text: plain, ch: "]" }))
        return "A bracket [ ] is not closed."

      if (
        /[A-Za-z0-9_]\s+[A-Za-z_]/.test(plain.trim()) ||
        /^[A-Za-z][^.()'"]*\s/.test(source.trim())
      ) {
        return "Text values need quotes — or pick Text mode."
      }

      if (/[+\-*/&|<>=]\s*$/.test(source.trim()))
        return "The formula ends in the middle: something is missing after the last operator."
    }

    const column = columnOf(problem)

    return column !== null
      ? `This formula has a typo near character ${column}.`
      : "This formula has a typo."
  }

  const unknownFunction = /unknown function '([^']+)'/.exec(problem)

  if (unknownFunction)
    return `There is no function ${q(defined(unknownFunction[1], "unknownFunction[1]"))} — check the ƒ list for the right name.`

  const param = /unknown parameter 'params\.([^']+)'/.exec(problem)

  if (param)
    return `There is no parameter ${q(defined(param[1], "param[1]"))} — add it under Settings → Parameters.`

  const input = /unknown input 'input\.([^']+)'/.exec(problem)

  if (input)
    return `There is no input ${q(defined(input[1], "input[1]"))} — add it under Settings → Interface.`

  const undeclared = /reads undeclared ctx\.([A-Za-z0-9_]+)/.exec(problem)

  if (undeclared)
    return `${q(`ctx.${defined(undeclared[1], "undeclared[1]")}`)} is not declared — add it under Settings → Context.`

  const noField = /(\S+) has no field '([^']+)'( \(select an item by index\))?/.exec(problem)

  if (noField) {
    return noField[3]
      ? `${q(defined(noField[2], "noField[2]"))} belongs to each item of a list — pick one item first, e.g. [0].`
      : `${q(defined(noField[1], "noField[1]").replace(/^'|'$/g, ""))} has no field ${q(defined(noField[2], "noField[2]"))}.`
  }

  if (/is not a list; it cannot be indexed/.test(problem))
    return "Only a list can be picked from with [ ]."

  if (/too deeply nested/.test(problem))
    return "This formula is nested too deeply — split it into steps."

  const expects = /(\w+)\(\) expects (.+)/.exec(problem)

  if (expects) return `${expects[1]}() needs ${expects[2]}.`

  if (/message types and leading-dot names/.test(problem)) return "Names cannot start with a dot."

  return null
}

/** One finding as a rule reads it: the engine's message, the step it is on, where in it. */
interface RuleInput {
  message: string
  node: string | null
  path: string
  words: FindingWords
}

type Rule = (finding: RuleInput) => string | null

const NODE_ID_RULE: Rule = ({ message: m }) => {
  const id = /node id '([^']+)' must be lowercase/.exec(m)

  return id
    ? `Rename ${q(defined(id[1], "id[1]"))}: node names use lowercase letters, digits and _ only.`
    : null
}

const MISSING_FIELD_RULE: Rule = ({ message: m, node }) => {
  const missing = /missing required field '([^']+)'/.exec(m)

  if (!missing) return null

  const field = defined(missing[1], "missing[1]")
  const needs = lookup(FIELD_NEEDS, field) ?? `a value for ${q(humanize(field).toLowerCase())}`

  return node ? `${q(node)} needs ${needs}.` : `This needs ${needs}.`
}

interface ExitWordsInput {
  label: string
  type: string | undefined
}

/** An exit (edge label) in the words its card uses, for a node of `type` when known. */
function exitWords({ label, type }: ExitWordsInput): string {
  return `“${exitText(label, { type: type ?? "" })}”`
}

/** Code-specific rules, tried in order; the first sentence found wins. */
const RULES = {
  V001: [
    NODE_ID_RULE,
    MISSING_FIELD_RULE,
    // A list question with no answers: the engine's "CHOOSE needs 'options'…".
    ({ message: m, node }) =>
      /CHOOSE needs 'options'/.test(m)
        ? `${node ? q(node) : "This question"} needs at least one answer.`
        : null,
    ({ message: m, node }) =>
      /CHOOSE takes either/.test(m)
        ? `${node ? q(node) : "This question"} takes its answers from a fixed list or from saved data, not both.`
        : null,
    ({ message: m }) =>
      /TEMPLATE response needs 'text'/.test(m) ? "This message has no text yet." : null,
    ({ message: m }) => {
      const unknown = /unknown field '([^']+)'/.exec(m)

      return unknown
        ? `${q(defined(unknown[1], "unknown[1]"))} is not a setting here (a typo?).`
        : null
    },
    ({ message: m }) =>
      /pattern '\^ctx/.test(m) ? "This needs the name of a saved detail." : null,
    ({ message: m }) => (/should match pattern/.test(m) ? "This is not in the right form." : null),
    ({ message: m }) => {
      const type = /unknown node type '([^']+)'/.exec(m)

      return type
        ? `${q(defined(type[1], "type[1]"))} is not a kind of step the builder knows.`
        : null
    },
    ({ message: m }) => (/node needs a 'type'/.test(m) ? "This step needs a kind." : null),
    ({ message: m }) =>
      /should be a valid (integer|number)/.test(m) ? "This needs a number." : null,
    ({ message: m }) => (/should be a valid boolean/.test(m) ? "This needs yes or no." : null),
    ({ message: m }) => (/should be a valid string/.test(m) ? "This needs text." : null),
    ({ message: m }) =>
      /should have at least 1 character/.test(m) ? "This cannot be empty." : null,
    ({ message: m }) => {
      const bound = /should be (greater|less) than( or equal to)? ([\d.]+)/.exec(m)

      return bound
        ? `This needs a number ${bound[1] === "greater" ? "of at least" : "of at most"} ${bound[3]}.`
        : null
    },
    ({ message: m, path }) => {
      if (!/should have at least 1 item/.test(m)) return null

      // An empty canvas: `nodes` must not be empty.
      return path === "nodes" || path === ""
        ? "Add a first step on the canvas."
        : "Add at least one."
    },
    ({ message: m }) =>
      /(else|without `?when`?)/.test(m)
        ? "Only the last branch can be the “else” (no condition)."
        : null,
  ],
  V002: [
    ({ message: m }) => {
      const edge = /edge '([^']+)' of '([^']+)' points to unknown node '([^']+)'/.exec(m)

      if (edge)
        return `${q(defined(edge[2], "edge[2]"))} goes to a step that no longer exists (${exitWords({ label: defined(edge[1], "edge[1]"), type: undefined })}).`

      const entry = /entry node '([^']+)' does not exist/.exec(m)

      return entry ? "The first step no longer exists: use “Make this the start” on a card." : null
    },
  ],
  V003: [
    ({ message: m }) => {
      const node = /node '([^']+)' is unreachable/.exec(m)

      return node
        ? `Nothing leads to ${q(defined(node[1], "node[1]"))}: connect a step to it, or delete it.`
        : null
    },
  ],
  V004: [
    ({ message: m }) => {
      const node = /node '([^']+)' cannot reach/.exec(m)

      return node
        ? `${q(defined(node[1], "node[1]"))} never reaches a finish: say what happens after it.`
        : null
    },
  ],
  V005: [
    ({ message: m }) => {
      const parts = expressionParts({ message: m })

      return plainExpression({ problem: parts.problem, source: parts.source })
    },
    ({ message: m }) =>
      /connector/.test(m)
        ? "This uses a connector the workflow does not list (Settings → General)."
        : null,
  ],
  V006: [
    ({ message: m }) => {
      const declared = /(ctx\.[A-Za-z0-9_]+|\S+) is not declared in 'context'/.exec(m)

      if (declared)
        return `${q(defined(declared[1], "declared[1]"))} is not declared — add it under Settings → Context.`

      const before = /ctx\.([A-Za-z0-9_]+) is read by (.+) but is not written on every path/.exec(m)

      if (before)
        return `${q(`ctx.${defined(before[1], "before[1]")}`)} is read before every path has saved it. Save it earlier on every path, or send the path that skips it somewhere else.`

      const undeclared = /reads undeclared ctx\.([A-Za-z0-9_]+)/.exec(m)

      return undeclared
        ? `${q(`ctx.${defined(undeclared[1], "undeclared[1]")}`)} is not declared — add it under Settings → Context.`
        : null
    },
  ],
  V007: [
    ({ message: m, words }) => {
      const title = (tool: string) => words.toolTitle?.(tool) ?? tool
      const noInput = /tool '([^']+)' has no input '([^']+)'/.exec(m)

      if (noInput)
        return `${q(title(defined(noInput[1], "noInput[1]")))} has no detail called ${q(humanize(defined(noInput[2], "noInput[2]")))}.`

      const needs = /(?:tool )?'([^']+)' needs input '([^']+)'/.exec(m)

      if (needs)
        return `${q(title(defined(needs[1], "needs[1]")))} needs ${q(humanize(defined(needs[2], "needs[2]")))}.`

      const unknown = /unknown tool '([^']+)'/.exec(m)

      if (unknown)
        return `The action ${q(defined(unknown[1], "unknown[1]"))} is not available here: pick one from the list.`

      const connector = /tool '([^']+)' belongs to connector '([^']+)'/.exec(m)

      return connector
        ? `${q(title(defined(connector[1], "connector[1]")))} belongs to a system this workflow does not use yet.`
        : null
    },
  ],
  V008: [
    () =>
      "This action is on the wrong kind of step: a look-up only reads, an action changes something.",
  ],
  V009: [
    ({ message: m }) => {
      const key = /ACT node '([^']+)' has no idempotency_key/.exec(m)

      if (key) return `${q(defined(key[1], "key[1]"))} needs a duplicate-prevention key.`

      const confirm = /ACT node '([^']+)' requires confirmation/.exec(m)

      return confirm
        ? `Every path into ${q(defined(confirm[1], "confirm[1]"))} must pass a “yes” from a Confirm first.`
        : null
    },
  ],
  V010: [
    ({ message: m, node }) => {
      // Named by the card that uses the rules table, never "Policy '…'".
      const policy = /policy '([^']+)' has no on_unknown/.exec(m)

      if (policy)
        return `${q(node ?? humanize(defined(policy[1], "policy[1]")))} needs a rule for when information is missing (an “If data is missing” row).`

      const unknown = /condition of '([^']+)' can be UNKNOWN/.exec(m)

      return unknown
        ? `${q(defined(unknown[1], "unknown[1]"))} may not know the answer: say where it goes when information is missing.`
        : null
    },
  ],
  V011: [
    ({ message: m }) => {
      const response = /unknown (response|prompt) '([^']+)'/.exec(m)

      if (response)
        return `There is no ${response[1]} ${q(defined(response[2], "response[2]"))} — add it under Settings or pick one from the list.`

      const variable = /template reads unknown variable '([^']+)'/.exec(m)

      if (variable)
        return `The message uses ${q(defined(variable[1], "variable[1]"))}, which it cannot read.`

      const slot = /template reads undeclared ctx\.([A-Za-z0-9_]+)/.exec(m)

      if (slot)
        return `The message uses ${q(`ctx.${defined(slot[1], "slot[1]")}`)}, which is not declared (Settings → Context).`

      const filter = /unknown filter '([^']+)'/.exec(m)

      if (filter) return `There is no filter ${q(defined(filter[1], "filter[1]"))}.`

      if (/LLM_PHRASED response needs 'evidence'/.test(m))
        return "A model-phrased message needs evidence to rely on."

      if (/LLM_PHRASED response needs a 'fallback'/.test(m))
        return "A model-phrased message needs a fixed fallback text."

      const evidence = /evidence '([^']+)' is not a declared ctx path/.exec(m)

      return evidence
        ? `The evidence ${q(defined(evidence[1], "evidence[1]"))} is not a declared field.`
        : null
    },
  ],
  V012: [
    ({ message: m }) => {
      const pin = /subgraph reference '([^']+)' must pin a version/.exec(m)

      if (pin) return `Pick a version for ${q(defined(pin[1], "pin[1]"))}.`

      const outcome = /SUBGRAPH node '([^']+)' has no edge for outcome '([^']+)'/.exec(m)

      if (outcome)
        return `${q(defined(outcome[1], "outcome[1]"))} needs to say where it goes when it ends as ${q(humanize(defined(outcome[2], "outcome[2]")))}.`

      const unknown = /unknown subgraph '([^']+)'/.exec(m)

      if (unknown)
        return `There is no published reusable part ${q(defined(unknown[1], "unknown[1]"))}.`

      const notSub = /'([^']+)' is not a subgraph/.exec(m)

      if (notSub) return `${q(defined(notSub[1], "notSub[1]"))} is not a reusable part.`

      const noInput = /'([^']+)' has no input '([^']+)'/.exec(m)

      if (noInput)
        return `${q(defined(noInput[1], "noInput[1]"))} has no input ${q(defined(noInput[2], "noInput[2]"))}.`

      const needs = /'([^']+)' needs input '([^']+)'/.exec(m)

      if (needs)
        return `${q(defined(needs[1], "needs[1]"))} needs the input ${q(defined(needs[2], "needs[2]"))}.`

      return /recursive subgraphs/.test(m)
        ? "These reusable parts use each other in a circle."
        : null
    },
  ],
  V013: [
    // The way customers start it, in Settings words.
    ({ message: m }) =>
      /a ROOT graph must declare intents/.test(m)
        ? "Add what customers might say to start this, or put it on the main menu (Settings → How customers start this)."
        : null,
    ({ message: m }) =>
      /needs at least one example/.test(m)
        ? "Add at least one thing a customer might say to start this (Settings → How customers start this)."
        : null,
    ({ message: m }) =>
      /SUBGRAPH must declare an interface|interface\.outcomes must list/.test(m)
        ? "Say how this reusable part ends: add a Finish card on the canvas."
        : null,
    ({ message: m, node }) => {
      const outcome = /outcome '([^']+)' is not in interface\.outcomes/.exec(m)

      return outcome
        ? `${node ? q(node) : "A Finish card"} ends as ${q(humanize(defined(outcome[1], "outcome[1]")))}, which is not a way this reusable part can end.`
        : null
    },
    ({ message: m, node }) => {
      const output = /output '([^']+)' is not in interface\.outputs/.exec(m)

      return output
        ? `${node ? q(node) : "A Finish card"} gives back ${q(humanize(defined(output[1], "output[1]")))}, which this reusable part does not list.`
        : null
    },
  ],
  V014: [
    ({ message: m }) => {
      const tool = /tool '([^']+)' is (\w+) in '([^']+)'/.exec(m)

      return tool
        ? `The action ${q(defined(tool[1], "tool[1]"))} is not ready on this server yet.`
        : null
    },
  ],
  V015: [
    ({ message: m }) => {
      const cycle = /unbounded cycle through (.+)/.exec(m)

      if (!cycle) return null

      const steps = defined(cycle[1], "cycle[1]")
        .split(/,\s*/)
        .map((id) => q(id))

      return `The loop through ${steps.join(", ")} could run forever: let it end after a number of tries.`
    },
  ],
  // Builder checks (`pages/draft/model/graph/local-checks.ts`): the detail by its name, never its
  // slot.
  B101: [
    ({ message: m }) => {
      const button = /extra option '[^']+' \((.+)\) of '[^']+' has no edge/.exec(m)

      return button
        ? `The “${defined(button[1], "button[1]")}” button goes nowhere: say where it goes (another step, or “End the conversation”).`
        : null
    },
  ],
  B102: [
    ({ message: m }) => {
      const detail =
        /ctx\.[A-Za-z0-9_]+ \((.+)\) is read by '[^']+' but no step before it saves it/.exec(m)

      return detail
        ? `“${defined(detail[1], "detail[1]")}” is used here, but no step before this one fills it: add a lookup before it.`
        : null
    },
  ],
  V016: [
    ({ message: m }) => {
      const missing = /(?:(\w+) )?node '([^']+)' is missing required edge label '([^']+)'/.exec(m)

      if (missing) {
        return `${q(defined(missing[2], "missing[2]"))} needs to say where it goes for ${exitWords({ label: defined(missing[3], "missing[3]"), type: missing[1] })}.`
      }

      const sink = /node '([^']+)' is a sink and has no edges/.exec(m)

      if (sink)
        return `${q(defined(sink[1], "sink[1]"))} ends the conversation, so nothing can come after it.`

      const skip = /node '([^']+)' has a guard, so it needs a 'skip' edge/.exec(m)

      if (skip)
        return `${q(defined(skip[1], "skip[1]"))} only runs on a condition, so say where to go when it does not run.`

      const notAllowed = /(?:(\w+) )?node '([^']+)' does not allow edge label '([^']+)'/.exec(m)

      return notAllowed
        ? `${q(defined(notAllowed[2], "notAllowed[2]"))} cannot go anywhere by ${exitWords({ label: defined(notAllowed[3], "notAllowed[3]"), type: notAllowed[1] })}.`
        : null
    },
    ({ message: m }) => {
      const generic = /(\w+) node '([^']+)' needs (.+?);/.exec(m)

      return generic ? `${q(defined(generic[2], "generic[2]"))} needs ${generic[3]}.` : null
    },
  ],
  V024: [
    ({ message: m, node, path }) => {
      const code = /business error '([^']+)'/.exec(m)

      if (!code) return null

      const label =
        /\.edges\.(.+)$/.exec(path)?.[1] ?? `business_error.${defined(code[1], "code[1]")}`

      return `${node ? q(node) : "This step"} has an exit for ${exitWords({ label, type: undefined })}, a reason its action never gives, so it is never taken.`
    },
  ],
  V026: [
    ({ message: m, node }) => {
      const read = /template reads '([^']+)', but (\S+) has no field '([^']+)'/.exec(m)

      if (!read) return null

      const detail = defined(read[1], "read[1]")
        .replace(/^ctx\./, "")
        .split(".")
        .map(humanize)
        .join(" › ")
      const owner = humanize(
        defined(read[2], "read[2]").split(".").pop() ?? defined(read[2], "read[2]"),
      )
      const where = node ? `The message of ${q(node)}` : "A message"

      return `${where} uses ${q(detail)}, which a saved ${q(owner)} does not have: pick a detail it has.`
    },
  ],
  V037: [
    ({ message: m, node }) => {
      const wait = /^node '([^']+)' waits for '[^']+' updates but names no `key`/.exec(m)

      if (!wait) return null

      return `${q(node ?? defined(wait[1], "wait[1]"))} does not say which request it waits for, so an update about an earlier request could end it: pick the request it follows.`
    },
  ],
  V044: [
    ({ message: m, node, words }) => {
      const open = /^the model could choose whose data '([^']+)' reads: (.+) not bound$/.exec(m)

      if (!open) return null

      const tool = defined(open[1], "open[1]")
      const inputs = defined(open[2], "open[2]")
        .split(", ")
        .map((name) => q(humanize(name)))

      return `${node ? `In ${q(node)}, the` : "The"} AI could choose whose data ${q(words.toolTitle?.(tool) ?? tool)} reads: give a fixed value for ${inputs.join(" and ")}.`
    },
  ],
  V045: [
    ({ message: m, words }) => {
      const unknown = /^tool '([^']+)' has no input '([^']+)'$/.exec(m)

      if (!unknown) return null

      const tool = defined(unknown[1], "unknown[1]")

      return `${q(words.toolTitle?.(tool) ?? tool)} has no input called ${q(humanize(defined(unknown[2], "unknown[2]")))}: remove that fixed value.`
    },
    ({ message: m, words }) => {
      const wrong = /^input '([^']+)' of (\S+) is .+, but .+$/.exec(m)

      if (!wrong) return null

      const tool = defined(wrong[2], "wrong[2]")

      return `The value fixed for ${q(humanize(defined(wrong[1], "wrong[1]")))} of ${q(words.toolTitle?.(tool) ?? tool)} is the wrong kind: pick another value.`
    },
  ],
  V031: [
    ({ message: m, words }) => {
      const unused = /^(context slot|param|type|policy|response|prompt) '([^']+)' is not used/.exec(
        m,
      )

      if (!unused) return null

      const kind = defined(unused[1], "unused[1]")
      const name = defined(unused[2], "unused[2]")
      const tail = "remove it, or use it on a card."

      if (kind === "context slot")
        return `The saved detail ${q(humanize(name))} is not used by any card: ${tail}`

      if (kind === "param")
        return `The shared setting ${q(humanize(name))} is not used by any card: ${tail}`

      if (kind === "type")
        return `The record kind ${q(humanize(name))} is not used: remove it (Settings → Advanced).`

      if (kind === "policy")
        return `The rules table ${q(humanize(name))} is not used by any card: ${tail}`

      const text = words.messageText?.(name)?.trim()
      const shown = text
        ? `“${text.length > 48 ? `${text.slice(0, 47)}…` : text}”`
        : q(humanize(name))

      return `The message ${shown} is not used by any card: ${tail}`
    },
  ],
} satisfies Record<string, readonly Rule[]>

/** One sentence per code, for messages no specific rule covers. */
export const CODE_SENTENCES = {
  V001: "This is not filled in correctly.",
  V002: "A step goes to a step that no longer exists.",
  V003: "Nothing leads to this step.",
  V004: "This path never reaches a finish.",
  V005: "This formula does not work as written.",
  V006: "A saved detail is used before anything saves it.",
  V007: "An action or one of its details does not match what the system offers.",
  V008: "This action is on the wrong kind of step: a look-up only reads, an action changes something.",
  V009: "An action needs to know what makes a request the same one, and a “yes” first when it asks for one.",
  V010: "Information might be missing here, and nothing says what happens then.",
  V011: "A message is missing or has a mistake.",
  V012: "The reusable part is not set up correctly.",
  V013: "Say how customers start this (Settings → How customers start this), or, for a reusable part, add a Finish card.",
  V014: "An action is not ready on this server yet.",
  V015: "A loop could run forever.",
  V016: "This step has the wrong exits.",
  V017: "Say what happens when the customer stops replying (Settings → Where and when).",
  V018: "A reply while waiting must come back to the wait.",
  V019: "This case can never match: the field never takes that value.",
  V020: "This rules table sets a result it does not have, or a value outside its list.",
  V021: "A value passed to (or saved from) the reusable part is of the wrong kind.",
  V022: "This kind of step ignores a time limit, so the setting does nothing here.",
  V023: "This compares or counts something of the wrong kind (for example counting a single record).",
  V024: "This exit is for a reason the action never gives, so it is never taken.",
  V025: "Another step has the same name, so the two cannot be told apart.",
  V026: "This message reads a detail the saved value does not have, so it cannot be written.",
  V027: "This channel is not one customers can use, so it is never used.",
  V028: "Customers are unlikely to reach this: it needs a description and example phrases.",
  V029: "This message is empty.",
  V030: "A name the builder made has spaces: rename the step or message to fix it.",
  V031: "Nothing uses this: remove it, or use it on a card.",
  V032: "Nothing before this wait starts these updates, so none can arrive.",
  V037: "This wait does not say which request it waits for: pick the request it follows.",
  V038: "The step for “the customer asks for a person” is missing or leads nowhere: pick a step that hands over.",
  V039: "A value this workflow takes from or gives to others does not match: check its name and type.",
  V040: "“When the answer is already known” is not complete: add the keep-or-change question, or check where the value comes from.",
  V041: "The customer may not see a carried-over value before an action uses it: ask whether to keep it.",
  V042: "A reusable part cannot set the chat status: set it where the workflow ends.",
  V043: "How the bot names this request is not fit for customers: use a short phrase in plain words.",
  V044: "The AI could choose whose data a tool reads: fix that input for the tool in this step.",
  V045: "A value fixed for a tool does not fit it: remove it or pick another value.",
  V046: "What the customer said decides whose data a tool reads: use a value that a lookup returned.",
  V047: "This would give the AI personal data: leave it out, or pass only the fields it needs.",
  V034: "A placeholder the builder added is still here: name it or give it a value.",
  V035: "WhatsApp cuts this menu label short (it shows 20 characters on a menu button), or the label is empty.",
  B001: "This draft belongs to another workflow.",
  B101: "A button goes nowhere: say where it goes.",
  B102: "A message uses a detail no step before it fills: add a lookup before it.",
  B002: "Another live workflow already starts on the same request.",
  B003: "This uses a retired version of a reusable part.",
  SCENARIO: "A test is not written correctly.",
} satisfies Record<string, string>

/** Node id → name, for sentences that name nodes (`entities/flow/model/node-names.ts`). */
export type NodeNames = ReadonlyMap<string, string>

/**
 * The sentence with every quoted node id (‘check_lock’) replaced by the node's name, and every
 * quoted `ctx` path (‘ctx.account.account_id’) read as words (‘Account › Account ID’).
 */
function nameNodes(sentence: string, names: NodeNames | undefined): string {
  return sentence.replace(/‘([^’]+)’/g, (whole, inner: string) => {
    const named = names?.get(inner)

    if (named !== undefined) return q(named)

    const path = /^ctx\.([A-Za-z0-9_.]+)$/.exec(inner)

    if (path) return q(defined(path[1], "path[1]").split(".").map(humanize).join(" › "))

    return whole
  })
}

/** The path inside a node (`nodes.x.input.account_id` → `['input', 'account_id']`), or null off a node. */
export function nodeFieldPath(yamlPath: string): (string | number)[] | null {
  const match = /^nodes\.[^.[\]]+(.*)$/.exec(yamlPath)

  if (!match) return null

  const out: (string | number)[] = []

  for (const part of defined(match[1], "match[1]").matchAll(/\.([^.[\]]+)|\[(\d+)\]/g)) {
    out.push(part[1] !== undefined ? part[1] : Number(part[2]))
  }

  return out
}

/** What a finding off a node is about, in words (`params.ticket_window` → the shared setting). */
function graphSubject(path: string, words: FindingWords): string | null {
  const section = /^([a-z_]+)(?:\.([^.[\]]+))?/.exec(path)

  if (!section) return null

  const name = section[2] ? humanize(section[2]) : null

  switch (section[1]) {
    case "params":
      return name ? `The shared setting ${q(name)}` : "Shared settings"
    case "context":
      return name ? `The saved detail ${q(name)}` : "Saved details"
    case "types":
      return name ? `The record kind ${q(name)}` : "Record kinds"
    case "policies":
      return name ? `The rules table ${q(name)}` : "Rules tables"
    case "responses":
    case "prompts": {
      const text = section[2] ? words.messageText?.(section[2])?.trim() : null

      if (text) return `The message “${text.length > 48 ? `${text.slice(0, 47)}…` : text}”`

      return name ? `The message ${q(name)}` : "Messages"
    }

    case "intents":
      return "How customers start this"
    case "defaults":
      return "Where and when"
    case "graph":
      return "About this workflow"
    case undefined:
    default:
      return null
  }
}

/** Whether a sentence already names something (a quoted name or label). */
const NAMES_SOMETHING = /[‘“]|Settings →/

interface PlainDiagnosticInput {
  d: DiagnosticLike
  source?: string | null
  names?: NodeNames
  words?: FindingWords
}

/**
 * The plain sentence for a diagnostic (validation or live check), code and detail second. A
 * sentence that names nothing gets its subject in front: the field's
 * label for a finding on a node's field ("‘Account ID’ still needs a value…"), the
 * setting, detail or message for one about the workflow as a whole.
 */
export function plainDiagnostic({
  d,
  source,
  names,
  words = {},
}: PlainDiagnosticInput): PlainMessage {
  const path = d.yaml_path ?? ""
  const node = nodeIdOfPath(path)
  const detail = d.hint ? `${d.message} (${d.hint})` : d.message
  let sentence: string | null = null

  if (d.skip) {
    const { reader, value, node: at, exit } = d.skip

    sentence = `${q(value)} is used by ${q(reader)}, but one way there skips saving it: “${exit}” on ${q(at)}. To fix it, send that way out to a step that handles the missing value, or save ${q(value)} before it.`
  }

  if (
    !sentence &&
    source !== undefined &&
    source !== null &&
    (d.code === "V005" || d.code === "V006")
  ) {
    const parts = expressionParts({ message: d.message, source })

    sentence = plainExpression({ problem: parts.problem, source: parts.source })
  }

  for (const rule of lookup(RULES, d.code) ?? []) {
    if (sentence) break

    sentence = rule({ message: d.message, node, path, words })
  }

  if (!sentence && d.code !== "V005") {
    // A message of one code can carry another's wording (a missing field reported at a node).
    sentence = MISSING_FIELD_RULE({ message: d.message, node, path, words })
  }

  let plain = sentence ?? lookup(CODE_SENTENCES, d.code) ?? d.message

  if (!NAMES_SOMETHING.test(plain)) plain = withSubject({ sentence: plain, path, node, words })

  return { sentence: nameNodes(plain, names), code: d.code, detail, node }
}

interface WithSubjectInput {
  sentence: string
  path: string
  node: string | null
  words: FindingWords
}

/** "This still needs a value…" → "‘Account ID’ still needs a value…" (or "Label: …"). */
function withSubject({ sentence, path, node, words }: WithSubjectInput): string {
  let subject: string | null = null

  if (node !== null) {
    const inside = nodeFieldPath(path) ?? []

    if (inside.length > 0) subject = words.fieldLabel?.(node, inside) ?? fieldWords(inside)
  } else {
    subject = graphSubject(path, words)
  }

  if (!subject) return sentence

  const quoted = NAMES_SOMETHING.test(subject) ? subject : q(subject)
  const rest =
    /^(?:This|It)(?: (?!still\b)[a-z]+)? ((?:needs|cannot|is|still|does|has|reads) .*)$/.exec(
      sentence,
    )

  if (rest) return `${quoted} ${rest[1]}`

  return `${quoted}: ${sentence.charAt(0).toLowerCase()}${sentence.slice(1)}`
}

/** A field path in words when no label is known: the last named part (`input.account_id` → "Account ID"). */
function fieldWords(path: readonly (string | number)[]): string | null {
  const named = path.toReversed().find((p): p is string => typeof p === "string" && p !== "edges")

  return named ? humanize(named) : null
}

/**
 * A finding that is not a validation code (a test scenario's) as one sentence: the
 * engine's common shape messages get the same words as V001; anything else keeps its message.
 */
export function plainFinding(message: string): string {
  for (const rule of RULES.V001 ?? []) {
    const sentence = rule({ message, node: null, path: "scenario", words: {} })

    if (sentence && rule !== NODE_ID_RULE && rule !== MISSING_FIELD_RULE) return sentence
  }

  return MISSING_FIELD_RULE({ message, node: null, path: "scenario", words: {} }) ?? message
}

/** The findings about one node (or about the graph as a whole). */
interface NodeGroup<D> {
  /** The node id, or null for findings about the graph as a whole. */
  node: string | null
  items: D[]
}

/** Findings grouped by node (graph-level first), keeping their order inside each group. */
export function groupByNode<D extends { yaml_path: string }>(items: readonly D[]): NodeGroup<D>[] {
  const groups = new Map<string | null, D[]>()

  for (const item of items) {
    const node = nodeIdOfPath(item.yaml_path)

    groups.set(node, [...(groups.get(node) ?? []), item])
  }

  const graph = groups.get(null)
  const out: NodeGroup<D>[] = graph ? [{ node: null, items: graph }] : []

  for (const [node, list] of groups) if (node !== null) out.push({ node, items: list })

  return out
}
