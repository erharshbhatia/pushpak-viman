/**
 * A brand-new workflow is valid by construction (V017): a main workflow
 * must say where a question goes when the customer stops replying (`defaults.on_prompt_expired`,
 * INVARIANTS 15d), and that place must end the conversation. The builder fills it in itself:
 * as soon as the workflow has its first step and no such place, it adds a polite closing reply
 * ("When the customer stops replying") leading to an ending ("Closed: no reply"), and points the
 * setting at it. Both are ordinary cards the author can reword or replace; Settings → Where and
 * when offers the plain choice. Only an unset setting is filled: one the author pointed at a
 * card that was later deleted is reported, not silently replaced. Pure.
 */

import {
  nodeIdFromName,
  slugify,
  uniqueMachineId as uniqueId,
  nodeIds,
  specDefaults,
  specHeader,
  specResponses,
} from "@/entities/flow"
import { asObject, type JsonObject } from "@/shared/lib/json"

/** What the closing reply says to a customer who stopped replying. */
export const EXPIRY_TEXT =
  "We haven’t heard back from you, so we’ve closed this chat for now. Message us any time to start again."
/** The closing reply's card name. */
export const EXPIRY_REPLY_TITLE = "When the customer stops replying"
/** The ending's card name. */
export const EXPIRY_END_TITLE = "Closed: no reply"
/** The ending's outcome code. */
export const EXPIRY_OUTCOME = "NO_REPLY"
/**
 * The cards' ids are their names' slugs, the ids the canvas gives a new node from its name
 * (`entities/flow/model/document.ts assignIds`), so the setting names the same card on the canvas and in the
 * document.
 */
export const EXPIRY_REPLY = slugify(EXPIRY_REPLY_TITLE)
/** The ending's id (see `EXPIRY_REPLY`). */
export const EXPIRY_END = slugify(EXPIRY_END_TITLE)
/** The response id of the closing reply's message. */
export const EXPIRY_MESSAGE = "no_reply"

function isRoot(spec: JsonObject): boolean {
  const kind = specHeader(spec).stored.kind

  return kind === undefined || kind === null || kind === "ROOT"
}

/** Whether the workflow needs the closing cards added: a main workflow with steps and no setting. */
export function needsExpiryEnding(spec: JsonObject): boolean {
  if (!isRoot(spec)) return false

  if (nodeIds(spec).length === 0) return false

  const target = specDefaults(spec).on_prompt_expired

  return target === undefined || target === null || target === ""
}

/** One closing card: its id, its type and its document entry. */
export interface ClosingCard {
  id: string
  type: string
  config: JsonObject
}

/** The closing cards for `spec`, and `spec` with them and the setting pointing at them. */
export interface ClosingCards {
  spec: JsonObject
  reply: ClosingCard
  end: ClosingCard
}

function buildClosingCards(spec: JsonObject): ClosingCards {
  const taken = nodeIds(spec)
  const responses = specResponses(spec)
  const replyId = nodeIdFromName({
    name: EXPIRY_REPLY_TITLE,
    taken,
    fallback: "respond",
  })
  const endId = nodeIdFromName({
    name: EXPIRY_END_TITLE,
    taken: [...taken, replyId],
    fallback: "complete",
  })
  const message = uniqueId(EXPIRY_MESSAGE, Object.keys(responses))
  const reply: ClosingCard = {
    id: replyId,
    type: "RESPOND",
    config: { type: "RESPOND", title: EXPIRY_REPLY_TITLE, message, edges: { next: endId } },
  }
  const end: ClosingCard = {
    id: endId,
    type: "COMPLETE",
    config: { type: "COMPLETE", title: EXPIRY_END_TITLE, outcome: EXPIRY_OUTCOME },
  }
  const ended: JsonObject = {
    ...spec,
    defaults: { prompt_ttl: "24h", ...asObject(spec.defaults), on_prompt_expired: replyId },
    responses: {
      ...responses,
      [message]: {
        mode: "TEMPLATE",
        text: { en: { default: EXPIRY_TEXT } },
        evidence: [],
        fallback: null,
        instructions: null,
      },
    },
    nodes: { ...asObject(spec.nodes), [replyId]: reply.config, [endId]: end.config },
  }

  return { spec: ended, reply, end }
}

/** The workflow with the closing reply, the ending, and the setting pointing at them. */
export function addExpiryEnding(spec: JsonObject): JsonObject {
  return buildClosingCards(spec).spec
}

/** The closing cards a workflow needs (for drawing them on the canvas); null when it needs none. */
export function closingCards(spec: JsonObject): ClosingCards | null {
  return needsExpiryEnding(spec) ? buildClosingCards(spec) : null
}
