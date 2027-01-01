/**
 * One-click fixes for two findings about "after too many tries" (friction #5):
 *
 * - A loop that could run forever (V015). The engine bounds a loop by a counter: a step that
 *   writes a `ctx` value and a BRANCH whose guard compares it (`>=`) and leaves the loop
 *   (graph-format.md, V015). The fix puts both in front of the loop's busiest step: every
 *   way back into it goes through "Count a try", then "Too many tries?", which sends the
 *   conversation to the chosen ending or hand-off after N tries and otherwise carries on.
 * - A question with no exit for "after too many tries" (V016, COLLECT's `exhausted`): the
 *   exit is connected to the chosen destination.
 *
 * Each apply is one document edit, so the page's undo takes it back in one step. Pure and
 * engine-generic: destinations are existing hand-offs (HANDOFF) and endings (COMPLETE), or
 * the shared "Conversation ended" ending made on demand.
 */
import {
  CONVERSATION_END,
  CONVERSATION_END_TITLE,
  conversationEndConfig,
  isConversationEnd,
  offersConversationEnd,
  addNode,
  connectExit,
  incomingOf,
  outgoingOf,
  withOutgoing,
  type FlowCopy,
  displayNameOf,
  retarget,
  hasNode,
  specNodes,
  specContext,
} from "@/entities/flow"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject } from "@/shared/lib/json"

/** How many tries the fix offers before leaving the loop. */
export const DEFAULT_TRIES = 3
/** The destination value meaning "make the shared ending". */
export const NEW_ENDING = "+new"

/** Where a conversation goes after too many tries, as the picker offers it. */
export interface Destination {
  /** A node id, or `NEW_ENDING`. */
  value: string
  /** In plain words. */
  label: string
}

/** The fix a finding offers: a counter in front of a loop, or the missing exit. */
export type TriesFix =
  | { kind: "loop"; members: string[]; hub: string }
  | { kind: "exhausted"; node: string }

/** The steps a V015 message names. */
export function loopMembers(message: string): string[] {
  const m = /unbounded cycle through (.+)/.exec(message)

  return m ? defined(m[1], "m[1]").split(/,\s*/) : []
}

/** The fix a finding offers, or null when it has none (or its steps are gone from the document). */
export function triesFixFor(
  spec: JsonObject,
  d: { code: string; message: string },
): TriesFix | null {
  if (d.code === "V015") {
    const members = loopMembers(d.message).filter((id) => hasNode(spec, id))

    if (members.length === 0) return null

    const inside = new Set(members)
    let hub = defined(members[0], "members[0]")
    let best = -1

    for (const id of members) {
      const n = incomingOf(spec, id).filter((e) => inside.has(e.source)).length

      if (n > best) [hub, best] = [id, n]
    }

    return { kind: "loop", members, hub }
  }

  if (d.code === "V016") {
    const m = /node '([^']+)' is missing required edge label 'exhausted'/.exec(d.message)

    const node = m?.[1]

    return node !== undefined && hasNode(spec, node) ? { kind: "exhausted", node } : null
  }

  return null
}

/** Where a conversation can end up: existing hand-offs first (the default), then endings, then a new ending. */
export function destinations(copy: FlowCopy): Destination[] {
  const out: Destination[] = []
  const nodes = specNodes(copy.spec)

  for (const type of ["HANDOFF", "COMPLETE"]) {
    for (const { id, type: nodeType } of nodes) {
      if (nodeType !== type) continue

      const name = displayNameOf({ spec: copy.spec, layout: copy.layout, id })

      out.push({
        value: id,
        label: type === "HANDOFF" ? `Hand to a person: ${name}` : `End: ${name}`,
      })
    }
  }

  const hasShared = nodes.some(({ id, type, stored }) =>
    isConversationEnd({ id, type, config: stored }),
  )

  if (offersConversationEnd(copy.spec) && !hasShared)
    out.push({ value: NEW_ENDING, label: "+ New ending" })

  return out
}

function withDestination(copy: FlowCopy, dest: string): { copy: FlowCopy; to: string } {
  if (dest !== NEW_ENDING) return { copy, to: dest }

  if (hasNode(copy.spec, CONVERSATION_END)) return { copy, to: CONVERSATION_END }

  const config = conversationEndConfig()
  const { type: _type, title, ...rest } = config
  const added = addNode(copy, {
    type: "COMPLETE",
    // The shared ending's config always carries CONVERSATION_END_TITLE.
    title: typeof title === "string" ? title : CONVERSATION_END_TITLE,
    config: rest,
    id: CONVERSATION_END,
  })

  return { copy: added.copy, to: added.id }
}

function freeCounter(spec: JsonObject): string {
  const taken = new Set(Object.keys(specContext(spec)))

  for (let n = 1; ; n++) if (!taken.has(`tries_${n}`)) return `tries_${n}`
}

interface ApplyLoopFixInput {
  copy: FlowCopy
  fix: Extract<TriesFix, { kind: "loop" }>
  tries: number
  dest: string
}

/** The loop fix: after `tries` goes round, the conversation goes to `dest`. One edit. */
export function applyLoopFix({ copy, fix, tries, dest }: ApplyLoopFixInput): FlowCopy {
  const target = withDestination(copy, dest)
  const counter = freeCounter(target.copy.spec)
  const limit = Math.max(1, Math.floor(tries))
  const branch = addNode(target.copy, {
    type: "BRANCH",
    title: "Too many tries?",
    config: {
      edges: { next: [{ when: `ctx.${counter} >= ${limit}`, to: target.to }, { to: fix.hub }] },
    },
  })
  const count = addNode(branch.copy, {
    type: "SET",
    title: "Count a try",
    config: {
      set: { [`ctx.${counter}`]: `has(ctx.${counter}) ? ctx.${counter} + 1 : 1` },
      edges: { next: branch.id },
    },
  })
  let spec = count.copy.spec

  for (const source of new Set(incomingOf(spec, fix.hub).map((e) => e.source))) {
    if (!fix.members.includes(source)) continue

    spec = withOutgoing({
      spec,
      nodeId: source,
      labels: retarget({ labels: outgoingOf(spec, source), from: fix.hub, to: count.id }),
    })
  }

  spec = {
    ...spec,
    context: { ...asObject(spec.context), [counter]: { type: "int", source: "COMPUTED" } },
  }

  return { spec, layout: count.copy.layout }
}

interface ApplyExhaustedFixInput {
  copy: FlowCopy
  node: string
  dest: string
}

/** The question fix: its "after too many tries" exit goes to `dest`. One edit. */
export function applyExhaustedFix({ copy, node, dest }: ApplyExhaustedFixInput): FlowCopy {
  const target = withDestination(copy, dest)

  return {
    spec: connectExit({
      spec: target.copy.spec,
      source: node,
      label: "exhausted",
      target: target.to,
    }),
    layout: target.copy.layout,
  }
}
