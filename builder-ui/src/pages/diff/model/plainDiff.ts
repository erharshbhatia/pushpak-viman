/**
 * The diff in plain words: "The message in ‘Tell ticket number’ changed",
 * "Added ‘Ask for feedback’", "How customers start it changed", with the message wording before
 * and after. Cards are named by their canvas title, never by id; field paths, section keys and
 * `+0 −0 ~0` counts stay in the developer details. Pure: two documents and their diff in, lines
 * out.
 */

import {
  cardsSaying,
  SECTION_WORDS,
  nodeNameIn,
  specResponse,
  specResponses,
} from "@/entities/flow"
import type { FieldChange, GraphDiff, NodeDiff } from "@/entities/flow"
import { lookup } from "@/shared/lib/guards"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { unreachable } from "@/shared/lib/unreachable"

export interface PlainChange {
  kind: "added" | "removed" | "changed"
  text: string
  /** The card the change is about, to focus on the canvas; null for a workflow setting. */
  nodeId: string | null
  /** The message wording before and after, when a message changed. */
  before?: string
  after?: string
}

/** What a changed node field is, in words. */
const FIELD_WORDS = {
  title: "its name",
  description: "its note",
  message: "its message",
  prompt: "its question",
  choices: "its answers",
  choice_labels: "its answers",
  options: "its extra answers",
  tool: "its action",
  input: "what it sends",
  save_as: "where it keeps the answer",
  slot: "what it asks for",
  policy: "its rules",
  graph: "the part it uses",
  outcome: "how it ends",
  output: "what it gives back",
  max_attempts: "how many tries it allows",
  prompt_ttl: "how long it waits",
  timeout: "how long it waits",
  idempotency_key: "its duplicate prevention",
  requires_confirmation: "whether the customer confirms first",
  edges: "where it goes next",
} satisfies Record<string, string>

function fieldWords(fields: readonly FieldChange[]): string[] {
  const words = fields.map(
    (f) => lookup(FIELD_WORDS, f.path.split(/[.[]/)[0] ?? "") ?? "its settings",
  )

  return [...new Set(words)]
}

function list(words: readonly string[]): string {
  if (words.length <= 1) return words[0] ?? ""

  return `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`
}

interface NodeLineInput {
  node: NodeDiff
  a: JsonObject
  b: JsonObject
}

function nodeLine({ node, a, b }: NodeLineInput): PlainChange {
  const name = nodeNameIn(node.kind === "removed" ? a : b, node.id)

  if (node.kind === "added") return { kind: "added", text: `Added ‘${name}’`, nodeId: node.id }

  if (node.kind === "removed")
    return { kind: "removed", text: `Removed ‘${name}’`, nodeId: node.id }

  if (node.typeBefore)
    return { kind: "changed", text: `‘${name}’ is now a different kind of card`, nodeId: node.id }

  const words = node.edgesOnly ? ["where it goes next"] : fieldWords(node.fields)

  return { kind: "changed", text: `‘${name}’ changed: ${list(words)}`, nodeId: node.id }
}

/** One language's wording: its default channel, else its first. */
function channelWording(byChannel: JsonValue | undefined): string | undefined {
  const channels = asObject(byChannel)
  const value = channels.default ?? Object.values(channels)[0]

  return typeof value === "string" ? value : undefined
}

/** A message's default English wording (else its first wording), for before and after. */
export function wordingOf(spec: JsonObject, key: string): string | undefined {
  const response = specResponse(spec, key)
  const text = asObject(response.text)

  if (text.en !== undefined) return channelWording(text.en)

  const first = Object.values(text)[0]

  if (first !== undefined) return channelWording(first)

  return typeof response.instructions === "string" ? response.instructions : undefined
}

interface MessageChangeInput {
  inA: boolean
  inB: boolean
}

/** New when only the second version has the message, removed when only the first has it. */
function messageChange({ inA, inB }: MessageChangeInput): PlainChange["kind"] {
  if (!inA) return "added"

  return inB ? "changed" : "removed"
}

/** The sentence for a message change, naming the cards that say it when there are any. */
function messageText(kind: PlainChange["kind"], where: string): string {
  switch (kind) {
    case "added":
      return where ? `New message in ${where}` : "A new message"
    case "removed":
      return where ? `The message of ${where} was removed` : "A message was removed"
    case "changed":
      return where ? `The message in ${where} changed` : "A message changed"
    default:
      return unreachable(kind)
  }
}

interface MessageLinesInput {
  keys: readonly string[]
  a: JsonObject
  b: JsonObject
}

function messageLines({ keys, a, b }: MessageLinesInput): PlainChange[] {
  return keys.flatMap((key): PlainChange[] => {
    const inB = specResponses(b)[key] !== undefined
    const inA = specResponses(a)[key] !== undefined
    const cards = cardsSaying(inB ? b : a, key)
    const where = cards.map((id) => `‘${nodeNameIn(inB ? b : a, id)}’`).join(", ")
    const before = inA ? wordingOf(a, key) : undefined
    const after = inB ? wordingOf(b, key) : undefined
    const kind = messageChange({ inA, inB })
    const text = messageText(kind, where)

    return [
      {
        kind,
        text,
        nodeId: cards[0] ?? null,
        ...(before !== undefined ? { before } : {}),
        ...(after !== undefined ? { after } : {}),
      },
    ]
  })
}

interface PlainChangesInput {
  diff: GraphDiff
  a: JsonObject
  b: JsonObject
}

/**
 * Every change between `a` and `b`: cards first, then messages and workflow settings in the
 * diff's section order.
 */
export function plainChanges({ diff, a, b }: PlainChangesInput): PlainChange[] {
  const out = diff.nodes.map((node) => nodeLine({ node, a, b }))
  const listed = new Set(diff.nodes.map((n) => n.id))

  for (const source of new Set(diff.edges.map((e) => e.source))) {
    if (listed.has(source)) continue

    out.push({
      kind: "changed",
      text: `‘${nodeNameIn(b, source)}’ changed: where it goes next`,
      nodeId: source,
    })
  }

  for (const section of diff.sections) {
    if (section.section === "graph" && section.fields.every((f) => f.path === "version")) continue

    if (section.section === "responses") {
      const keys = [...new Set(section.fields.flatMap((f) => f.path.split(/[.[]/)[0] || []))]

      out.push(...messageLines({ keys, a, b }))
      continue
    }

    const text =
      section.section === "entry"
        ? "Where it starts changed"
        : (lookup(SECTION_WORDS, section.section) ?? "A setting changed")

    out.push({ kind: section.kind, text, nodeId: null })
  }

  return out
}

/** The cards whose message changed (not changed themselves), to mark on the canvas too. */
export function cardsWithChangedMessages(
  changes: readonly PlainChange[],
  diff: GraphDiff,
): string[] {
  const marked = new Set(diff.nodes.map((n) => n.id))

  return [
    ...new Set(
      changes.flatMap((c) => {
        if (c.before === undefined && c.after === undefined) return []

        return c.nodeId && !marked.has(c.nodeId) ? [c.nodeId] : []
      }),
    ),
  ]
}

/** "version 2", or "your draft". */
export function sideLabel(side: number | "draft"): string {
  return side === "draft" ? "your draft" : `version ${side}`
}
