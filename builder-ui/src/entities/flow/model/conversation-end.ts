/**
 * "End the conversation": any exit of a main workflow can
 * end the conversation without the author adding a Finish card or typing an outcome. The exit
 * goes to one shared ending, made the first time it is picked: a Finish card named
 * "Conversation ended" with a fixed outcome. It is an ordinary card the author can rename or
 * replace. A reusable part has no such choice: its outcomes are what its callers route on.
 * Pure and engine-generic.
 */
import type { JsonObject } from "@/shared/lib/json"

import { slugify } from "./ids"
import { specHeader } from "./spec"

/** The name of the ending that closes a conversation. */
export const CONVERSATION_END_TITLE = "Conversation ended"
/** The outcome that ending finishes with. */
export const CONVERSATION_END_OUTCOME = "CONVERSATION_ENDED"
/** The ending's id: its name's slug, as the canvas makes ids from names. */
export const CONVERSATION_END = slugify(CONVERSATION_END_TITLE)

/** The ending's document entry. */
export function conversationEndConfig(): JsonObject {
  return { type: "COMPLETE", title: CONVERSATION_END_TITLE, outcome: CONVERSATION_END_OUTCOME }
}

/** Whether "End the conversation" is offered: in a main workflow only. */
export function offersConversationEnd(spec: JsonObject): boolean {
  const kind = specHeader(spec).stored.kind

  return kind === undefined || kind === null || kind === "ROOT"
}

interface IsConversationEndInput {
  id: string
  type: string
  config?: JsonObject
}

/** Whether a node is the shared ending (by id, or a Finish card with its outcome). */
export function isConversationEnd({ id, type, config = {} }: IsConversationEndInput): boolean {
  if (type !== "COMPLETE") return false

  return id === CONVERSATION_END || config.outcome === CONVERSATION_END_OUTCOME
}
