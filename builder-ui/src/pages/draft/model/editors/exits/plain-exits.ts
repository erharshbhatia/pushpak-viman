/**
 * Each exit of a node as the start of a plain sentence, for the panel's "where it goes" rows:
 * "When they give a valid answer → [step]", "After 3
 * wrong tries → [step]", "If the system refuses: Already has an open ticket → [step]". The
 * raw label stays the data; nothing here is shown as a code. Engine-generic. Pure.
 */

import { exitText } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"

import { BUSINESS_ERROR } from "./reasons"

/** What naming a way out needs: the node type, its config and label lookups. */
export interface ExitWordsContext {
  type: string
  config: JsonObject
  /** A refusal reason's label (`business_error.<code>`), from the tool catalog. */
  reasonLabel?: (code: string) => string
  /** An extra option's text (`option.<id>`), when the editor knows it. */
  optionLabel?: (id: string) => string
}

/**
 * The words for `label` on this node: the canvas drawer's and the cards' words (`exitText`, the one
 * exit vocabulary), with the panel's extra facts (a refusal's catalog label, an option's text).
 */
export function exitWords(label: string, context: ExitWordsContext): string {
  const { type, config } = context

  if (label.startsWith(BUSINESS_ERROR)) {
    const reason = context.reasonLabel?.(label.slice(BUSINESS_ERROR.length))

    if (reason) return reason
  }

  if (label.startsWith("option.")) {
    const text = context.optionLabel?.(label.slice("option.".length))

    if (text) return text
  }

  const tries = config.max_attempts

  return exitText(label, { type, maxAttempts: typeof tries === "number" ? tries : undefined })
}
