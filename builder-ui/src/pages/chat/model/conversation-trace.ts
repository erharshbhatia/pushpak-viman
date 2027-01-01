/**
 * The per-turn trace: for every outbound message, how the turn it answers was
 * bound — layer, act, policy rule, shortcut, target graph, traversal id — from the message's
 * `meta` (`BindingRecord`). Replies written without a turn (the opening greeting,
 * background outcomes) are `system` rows with no binding.
 *
 * Preview feeds add two facts to `meta`: `target_ref`, the exact graph the reply came from
 * (`id@3`, or `id@draft:7` for the draft), and `node_id`, the node that asks the reply's question.
 */
import { lookup } from "@/shared/lib/guards"

import type { ChatMessage, MessageMeta } from "../api/chat"

/** `meta` as preview feeds send it; `/v1/chat` leaves the two extra fields out. */
type TraceMeta = MessageMeta & { target_ref?: string | null; node_id?: string | null }

/** One reply in the trace: when, what, and how its turn was bound. */
export interface TraceRow {
  messageId: string
  at: string
  text: string
  source: "turn" | "system"
  layer: string | null
  act: string | null
  policyRule: string | null
  shortcut: string | null
  /** Root graph id the turn went to (the binding's target, or the graph of the traversal). */
  targetGraph: string | null
  traversalId: string | null
  /** The exact version or draft revision (previews only). */
  targetRef: string | null
  /** The node that asks the reply's question (previews only). */
  nodeId: string | null
}

/** One trace row per reply (outbound message), in feed order. */
export function traceRows(messages: readonly ChatMessage[]): TraceRow[] {
  const graphOf = traversalGraphs(messages)

  return messages.flatMap((m): TraceRow[] => {
    if (m.direction !== "out") return []

    const meta: TraceMeta | null = m.meta ?? null
    const traversalId = meta?.traversal_id ?? null

    return [
      {
        messageId: m.id,
        at: m.at,
        text: m.text ?? "",
        source: meta?.source ?? "system",
        layer: meta?.layer ?? null,
        act: meta?.act ?? null,
        policyRule: meta?.policy_rule ?? null,
        shortcut: meta?.shortcut ?? null,
        targetGraph:
          meta?.target_graph ?? (traversalId ? (graphOf.get(traversalId) ?? null) : null),
        traversalId,
        targetRef: meta?.target_ref ?? null,
        nodeId: meta?.node_id ?? null,
      },
    ]
  })
}

/** Traversal id → root graph id, from every bound turn that names both. */
function traversalGraphs(messages: readonly ChatMessage[]): Map<string, string> {
  const out = new Map<string, string>()

  for (const m of messages) {
    const id = m.meta?.traversal_id
    const graph = m.meta?.target_graph

    if (id && graph) out.set(id, graph)
  }

  return out
}

/** An act's line, given the title of the workflow it went to. */
type ActWords = (title: string) => string

/**
 * Keyed by what the engine decided to do with a turn (the action kinds of
 * engine/conversation/plan.py), then the acts of chats stored by older engines. `act` is a plain
 * string in the API, so others fall back.
 */
const ACT_WORDS = {
  Start: (title) => `Started ‘${title}’`,
  PauseAndStart: (title) => `Started ‘${title}’ and kept the earlier request for later`,
  StartObjective: (title) => `Started ‘${title}’`,
  Replace: (title) => `Started ‘${title}’ again, for something different`,
  Retry: (title) => `Tried ‘${title}’ again`,
  Resume: (title) => `Back to ‘${title}’`,
  ConfirmRepeat: () => "Asked whether to go on with an earlier request",
  StartEmergency: (title) => `An emergency: started ‘${title}’`,
  StartVoiceHandoff: () => "Passed to voice support",
  Deliver: () => "An answer to the question",
  Jump: () => "Back to an earlier menu",
  Back: () => "Back to the question before",
  Cancel: () => "The customer stopped",
  Close: () => "The customer ended the chat",
  PassHumanRequest: () => "The customer asked for a person",
  PersonUnavailable: () => "The customer asked for a person, but none is available for this",
  PostToAgent: () => "Passed to the person who has the chat",
  PostToTeam: () => "Passed to the team that has the request",
  Clarify: () => "Asked which request the customer meant",
  Reask: () => "Asked again, because the message did not answer the question",
  Help: () => "The customer asked what the bot can do",
  CannotHelp: () => "No workflow does what the customer asked",
  Decline: () => "Declined by the safety rules",
  LanguageChange: () => "The customer asked for another language",
  Menu: () => "Showed the menu",
  ABANDONED: () => "The message could not be handled, so the bot apologised",
  NEW_INTENT: (title) => `Started ‘${title}’`,
  RESUME: (title) => `Back to ‘${title}’`,
  ANSWER: () => "An answer to the question",
  CORRECTION: () => "A correction to an earlier answer",
  CANCEL: () => "The customer stopped",
  HUMAN_REQUEST: () => "The customer asked for a person",
  SMALL_TALK: () => "Small talk",
  UNCLEAR: () => "Not understood, so the bot asked again",
  MENU: () => "The customer asked for the menu",
} satisfies Record<string, ActWords>

/** The rule of a reply written when no model answered; its act alone would blame the customer. */
const MODEL_DOWN = "model_down"

/**
 * One plain line per reply: what the customer's turn was understood as
 * and how ("understood by AI", or "a button or an exact answer" for the
 * shortcuts), or "An automatic message" for replies with no turn (the opening, an update after
 * a system event or a timer). The binding fields stay under "Engineering details".
 */
export function explainRow(row: TraceRow, titleOf: (graphId: string) => string): string {
  if (row.source !== "turn")
    return "An automatic message (the opening, or after an update or a timer)"

  if (row.policyRule === MODEL_DOWN)
    return "The AI model did not answer, so the message could not be read"

  const title = row.targetGraph ? titleOf(row.targetGraph) : "a workflow"
  const what = row.act
    ? (lookup(ACT_WORDS, row.act)?.(title) ?? "A customer turn")
    : "A customer turn"

  return `${what}${howWords(row.layer)}`
}

/** How a turn was understood, by the layer that read it (`Source` in engine/conversation/understanding.py). */
const LAYER_WORDS = {
  model: " (understood by AI)",
  AGENT: " (understood by AI)",
  form: " (a button or an exact answer, no AI needed)",
  SHORTCUT: " (a button or an exact answer, no AI needed)",
  screen: " (found by the safety check)",
} satisfies Record<string, string>

/** How a turn was understood; nothing when nothing read it. */
function howWords(layer: string | null): string {
  return layer ? (lookup(LAYER_WORDS, layer) ?? "") : ""
}
