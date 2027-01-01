/**
 * The node details drawer's words: "What it does" in one plain sentence and the settings in
 * plain words. Read-only; every value comes from the stored node, the document's responses and
 * the catalog.
 */

import {
  storyOfNode,
  responseText,
  storyDoc,
  agentTools,
  type StoryVocabulary,
  humaniseCode as humanise,
  type NodeSpec,
} from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

/** One setting in the drawer: its label, and its value as text, chips or a quote. */
export interface Setting {
  label: string
  text?: string
  chips?: string[]
  quote?: boolean
}

/** A step in plain words: what it does, its settings, and notes for the author. */
export interface Described {
  sentence: string
  settings: Setting[]
  notes: string[]
}

const str = (v: JsonValue | undefined): string => (typeof v === "string" ? v : "")

/** The words for an expression's root: none for `ctx`, "setting" for `params`, else the root. */
function exprHead(root: string): string[] {
  if (root === "ctx") return []

  return [root === "params" ? "setting" : root]
}

/** An expression in plain words: `ctx.account.id` → "account › id", `'OPEN'` → "OPEN". */
export function exprWords(expr: string): string {
  const e = expr.trim()
  const lit = /^'([^']*)'$/.exec(e)

  if (lit) return `“${lit[1]}”`

  if (/^(ctx|params|turn|conversation|item|result)\.[\w.]+$/.test(e)) {
    const parts = e.split(".")
    const head = exprHead(defined(parts[0], "parts[0]"))

    return [...head, ...parts.slice(1)].map((p) => p.replace(/_/g, " ")).join(" › ")
  }

  return e.length > 70 ? `${e.slice(0, 68)}…` : e
}

function inputChips(input: JsonValue | undefined): string[] {
  return Object.entries(asObject(input)).map(
    ([k, v]) => `${k.replace(/_/g, " ")}: ${exprWords(str(v) || JSON.stringify(v))}`,
  )
}

interface DescribeInput {
  node: NodeSpec
  spec: JsonObject
  vocabulary: StoryVocabulary
}

interface MsgInput {
  key: string
  label: string
}

/** The drawer's words for step `id`: "What it does", its settings and notes. */
export function describe({ node: read, spec, vocabulary }: DescribeInput): Described {
  const doc = storyDoc(spec, vocabulary)
  const story = storyOfNode({ node: read, doc, vocabulary })
  const { type, stored: node } = read
  const settings: Setting[] = []
  const notes: string[] = []
  const msg = ({ key, label }: MsgInput) => {
    const t = responseText(doc, node[key])

    if (t) settings.push({ label, text: t, quote: true })

    return t
  }
  const toolTitle = (tool: string) =>
    vocabulary.tools.get(tool)?.title ?? humanise(tool.split(".").pop() ?? tool)
  const saves = () => {
    const s = str(node.save_as)

    if (s) settings.push({ label: "Saves the result as", chips: [exprWords(s)] })
  }
  let sentence: string

  switch (type) {
    case "INFORM":
    case "RESPOND":
      sentence = "Sends the customer a message, then goes on."
      msg({ key: "message", label: "Message" })
      break
    case "CONFIRM":
      sentence = "Asks the customer a yes-or-no question and goes on by the answer."
      msg({ key: "prompt", label: "Question" })
      settings.push({ label: "Answers", chips: ["Yes", "No"] })
      break
    case "CHOOSE": {
      const n = story.buttons.length

      sentence = n
        ? `Asks the customer to pick one of ${n} answers, and goes on by the answer.`
        : `Asks the customer to pick from a list (${exprWords(str(node.options)) || "worked out at run time"}).`
      msg({ key: "prompt", label: "Question" })

      if (n) settings.push({ label: "Answers", chips: story.buttons })

      saves()
      break
    }

    case "COLLECT": {
      const slot = asObject(node.slot)
      const what = str(slot.name) || exprWords(str(node.save_as))

      sentence = `Asks the customer for ${what ? what.replace(/_/g, " ") : "a detail"} and keeps the answer.`
      msg({ key: "prompt", label: "Question" })

      if (typeof node.max_attempts === "number")
        settings.push({ label: "Tries", text: `Gives up after ${node.max_attempts} tries` })

      saves()
      break
    }

    case "FETCH": {
      const calls = Object.values(asObject(node.calls)).map(asObject)
      const titles = calls.map((c) => toolTitle(str(c.tool)))

      sentence = `Looks up: ${titles.join("; ") || "nothing yet"}. Goes on by what it finds.`

      for (const c of calls) {
        settings.push({ label: "Looks up", text: toolTitle(str(c.tool)) })
        const chips = inputChips(c.input)

        if (chips.length) settings.push({ label: "With", chips })

        if (str(c.save_as))
          settings.push({ label: "Saves it as", chips: [exprWords(str(c.save_as))] })
      }

      break
    }

    case "ACT": {
      const tool = str(node.tool)

      sentence = `Does “${toolTitle(tool)}” in the business system, then goes on by whether it worked.`
      settings.push({ label: "Action", text: toolTitle(tool) })
      const chips = inputChips(node.input)

      if (chips.length) settings.push({ label: "With", chips })

      if (node.requires_confirmation === true)
        notes.push("Only runs after the customer has confirmed.")

      saves()
      break
    }

    case "SET": {
      const set = asObject(node.set)

      sentence = `Remembers ${Object.keys(set).length === 1 ? "a value" : `${Object.keys(set).length} values`} for later steps.`
      settings.push({
        label: "Sets",
        chips: Object.entries(set).map(
          ([k, v]) => `${exprWords(k)} = ${exprWords(str(v) || JSON.stringify(v))}`,
        ),
      })
      break
    }

    case "BRANCH": {
      const on = str(node.switch)

      sentence = on
        ? `Picks the way on by ${exprWords(on)}.`
        : "Picks the way on by checking conditions, in order; the first that holds wins."

      if (story.cases?.length)
        settings.push({ label: "Cases", chips: story.cases.map((c) => humanise(c)) })

      break
    }

    case "DECIDE":
      sentence = `Decides by the rules in “${humanise(str(node.policy) || "policy")}”.`
      settings.push({ label: "Rules", text: humanise(str(node.policy)) })
      saves()
      break
    case "WAIT_EVENT": {
      const src = str(node.source)
      const title = vocabulary.eventSources?.get(src) ?? `${humanise(src)} updates`

      sentence = `Waits for ${title.charAt(0).toLowerCase()}${title.slice(1)}; the customer may write meanwhile.`
      settings.push({ label: "Waits for", text: title })

      if (str(node.key)) settings.push({ label: "Matched by", chips: [exprWords(str(node.key))] })

      if (str(node.timeout))
        settings.push({ label: "Gives up after", chips: [exprWords(str(node.timeout))] })

      saves()
      break
    }

    case "WAIT_TIMER":
      sentence = "Waits for a while, then goes on."
      settings.push({ label: "Waits", chips: [exprWords(str(node.duration))] })
      break
    case "SUBGRAPH": {
      const ref = str(node.graph)

      sentence = `Runs the reusable flow “${vocabulary.subgraphs.get(ref) ?? humanise(ref.split("@")[0] ?? ref)}”, and goes on by how it ended.`
      settings.push({
        label: "Reusable flow",
        text: vocabulary.subgraphs.get(ref) ?? humanise(ref.split("@")[0] ?? ref),
      })
      const chips = inputChips(node.input)

      if (chips.length) settings.push({ label: "Hands it", chips })

      break
    }

    case "HANDOFF":
      sentence = `Hands the conversation to a person${str(node.queue) ? ` in ${humanise(str(node.queue)).toLowerCase()}` : ""}.`

      if (str(node.queue)) settings.push({ label: "Team", text: humanise(str(node.queue)) })

      if (str(node.sla)) settings.push({ label: "Answer expected within", text: str(node.sla) })

      msg({ key: "customer_message", label: "Tells the customer" })
      break
    case "COMPLETE":
      sentence = `Ends the conversation${str(node.outcome) ? ` with the outcome “${humanise(str(node.outcome))}”` : ""}.`
      msg({ key: "message", label: "Last message" })
      break
    case "FAIL":
      sentence = "Ends the conversation as something that went wrong."

      if (str(node.reason)) settings.push({ label: "Reason", text: str(node.reason) })

      break
    case "EXTRACT":
      sentence = "Reads details out of what the customer wrote, with AI."
      saves()
      break
    case "AGENT": {
      sentence = "Lets the AI look things up by itself and saves what it found."

      const tools = agentTools(node.tools)

      if (tools.length)
        settings.push({
          label: "May look up",
          text: tools.map((t) => toolTitle(t.name)).join(", "),
        })

      for (const { name, bind } of tools) {
        const bound = inputChips(bind)

        if (bound.length > 0) settings.push({ label: `Fixed for ${toolTitle(name)}`, chips: bound })
      }

      const chips = inputChips(node.input)

      if (chips.length) settings.push({ label: "Starts from", chips })

      if (str(node.timeout))
        settings.push({ label: "Gives up after", chips: [exprWords(str(node.timeout))] })

      saves()
      break
    }

    default:
      sentence = story.title
  }

  for (const line of story.lines) if (line.kind === "note") notes.push(line.text)

  if (str(node.description)) notes.push(str(node.description).trim())

  return { sentence, settings, notes }
}
