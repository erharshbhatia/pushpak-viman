/**
 * Messages in Settings → Advanced, named by the card that says them: "What ‘Ask for account ID’ asks",
 * "Answer buttons of ‘Which problem?’", not `ask_cid_prompt`;
 * channels by their friendly names ("Every channel", "WhatsApp"), not `default`. Pure.
 */

import { channelLabel, nodeIds, specResponses } from "@/entities/flow"
import { specNodes } from "@/entities/flow"
import { lookup } from "@/shared/lib/guards"
import { asObject, type JsonObject } from "@/shared/lib/json"

/** How a card uses a message, by the field that names it. */
const ROLE = {
  message: (c) => `What ‘${c}’ says`,
  prompt: (c) => `What ‘${c}’ asks`,
  retry_prompts: (c) => `What ‘${c}’ says after a wrong answer`,
  choice_labels: (c) => `Answer buttons of ‘${c}’`,
  option_label: (c) => `Button texts of ‘${c}’`,
  extra_options: (c) => `Extra button of ‘${c}’`,
  summary: (c) => `Note for the agent in ‘${c}’`,
  customer_message: (c) => `What ‘${c}’ tells the customer`,
} satisfies Record<string, (card: string) => string>

/** One card's use of a message: the card and the field that names it. */
export interface MessageUse {
  node: string
  field: string
}

/** The node fields that hold one message name each, in the order a card's uses are listed. */
const NAMED_FIELDS = [
  "message",
  "prompt",
  "choice_labels",
  "option_label",
  "summary",
  "customer_message",
] as const

/** The cards that use message `name`, and how. */
export function messageUses(spec: JsonObject, name: string): MessageUse[] {
  const out: MessageUse[] = []

  for (const { id, stored: node } of specNodes(spec)) {
    for (const field of NAMED_FIELDS) {
      if (node[field] === name) out.push({ node: id, field })
    }

    if (Object.values(asObject(node.retry_prompts)).includes(name))
      out.push({ node: id, field: "retry_prompts" })

    const extras = Array.isArray(node.extra_options) ? node.extra_options : []

    if (extras.some((o) => asObject(o).label === name))
      out.push({ node: id, field: "extra_options" })
  }

  return out
}

/**
 * `messageUses` for every message in `spec.responses`, in one pass over the cards: each list
 * equals `messageUses(spec, name)`.
 */
export function usesByMessage(spec: JsonObject): Map<string, MessageUse[]> {
  const out = new Map<string, MessageUse[]>()

  for (const name of Object.keys(specResponses(spec))) out.set(name, [])

  for (const { id, stored: node } of specNodes(spec)) {
    for (const field of NAMED_FIELDS) {
      const value = node[field]

      if (typeof value === "string") out.get(value)?.push({ node: id, field })
    }

    // A card lists each message once per field, however many retries or extras repeat it.
    for (const value of new Set(Object.values(asObject(node.retry_prompts)))) {
      if (typeof value === "string") out.get(value)?.push({ node: id, field: "retry_prompts" })
    }

    const extras = Array.isArray(node.extra_options) ? node.extra_options : []

    for (const label of new Set(extras.map((o) => asObject(o).label))) {
      if (typeof label === "string") out.get(label)?.push({ node: id, field: "extra_options" })
    }
  }

  return out
}

interface MessageTitleInput {
  spec: JsonObject
  name: string
  nodeNames: Readonly<Record<string, string>>
}

/** The message's title: what the first card using it does with it, plus "and N more". */
export function messageTitle({ spec, name, nodeNames }: MessageTitleInput): string {
  return titleFromUses(messageUses(spec, name), nodeNames)
}

/** `messageTitle` from the message's uses, already found (see `usesByMessage`). */
export function titleFromUses(
  uses: readonly MessageUse[],
  nodeNames: Readonly<Record<string, string>>,
): string {
  const first = uses[0]

  if (!first) return "Not used by any card yet"

  const role = lookup(ROLE, first.field) ?? ((c: string) => `Used by ‘${c}’`)
  const title = role(nodeNames[first.node] ?? first.node)
  const others = new Set(uses.slice(1).flatMap((u) => (u.node === first.node ? [] : [u.node]))).size

  return others > 0 ? `${title} (and ${others} more ${others === 1 ? "card" : "cards"})` : title
}

/** A channel key in words: `default` is every channel. */
export function channelName(key: string): string {
  return key === "default" ? "Every channel" : channelLabel(key)
}

/**
 * The message ids in the order of the cards that use them (unused ones last). Pass `uses` when
 * `usesByMessage(spec)` is already at hand.
 */
export function messagesByCard(
  spec: JsonObject,
  uses: ReadonlyMap<string, readonly MessageUse[]> = usesByMessage(spec),
): string[] {
  const names = Object.keys(specResponses(spec))
  const index = new Map(nodeIds(spec).map((id, i) => [id, i]))
  // A message's place is its first card's: uses are listed in card order.
  const rank = (name: string) => {
    const first = uses.get(name)?.[0]

    if (!first) return Number.MAX_SAFE_INTEGER

    return index.get(first.node) ?? Number.MAX_SAFE_INTEGER
  }

  return names.toSorted((a, b) => rank(a) - rank(b))
}
