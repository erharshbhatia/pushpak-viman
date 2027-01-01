/** What a change to a graph touched, in words: the cards that say a message, a settings section's name. */
import { type JsonObject } from "@/shared/lib/json"

import { specNodes } from "./spec"

/** Node fields that name a message (a response key). */
export const MESSAGE_FIELDS = [
  "message",
  "prompt",
  "customer_message",
  "summary",
  "retry_prompt",
  "exhausted_message",
]

/** The cards that say the message `key`. */
export function cardsSaying(spec: JsonObject, key: string): string[] {
  return specNodes(spec).flatMap(({ id, stored: node }) => {
    return MESSAGE_FIELDS.some((f) => node[f] === key) || node.choice_labels === key ? [id] : []
  })
}

/** A change to each settings section, in words. */
export const SECTION_WORDS = {
  graph: "The name or description changed",
  intents: "How customers start it changed",
  requires: "Where customers can use it changed",
  defaults: "How long it waits for a reply changed",
  params: "A shared setting changed",
  policies: "A rules table changed",
  prompts: "An AI instruction changed",
  context: "The information it keeps changed",
  types: "A kind of record changed",
  interface: "What it takes or gives back changed",
} satisfies Record<string, string>
