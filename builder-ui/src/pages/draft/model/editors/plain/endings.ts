/**
 * "How it ends" in plain words. The engine has no fixed list of outcomes:
 * a graph names its own (`interface.outcomes`, or the outcome of each finish step), so the choices
 * are the endings this graph already has plus a few common ones. The stored code is made from the
 * words the author picks; nobody types it.
 */

import { humanise, specNodes } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"

/** An ending to offer: its code and its words. */
export interface EndingChoice {
  code: string
  label: string
}

/** Common endings offered next to the graph's own. */
export const COMMON_ENDINGS: readonly string[] = [
  "HANDLED",
  "ESCALATED",
  "DECLINED",
  "ABANDONED",
  "EXPIRED",
]

/** The code for an ending the author names in words ("Sent to field team" -> SENT_TO_FIELD_TEAM). */
export function endingCode(words: string): string {
  return words
    .trim()
    .replace(/[^A-Za-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .toUpperCase()
}

interface EndingChoicesInput {
  spec: JsonObject
  declared: readonly string[]
  current: string
}

/** The endings to offer: declared ones, ones other finish steps use, the current one, then common ones. */
export function endingChoices({ spec, declared, current }: EndingChoicesInput): EndingChoice[] {
  const codes: string[] = [...declared]

  for (const { type, outcome } of specNodes(spec)) {
    if (type === "COMPLETE" && outcome !== null && outcome !== "") codes.push(outcome)
  }

  if (current !== "") codes.push(current)

  codes.push(...COMMON_ENDINGS)

  return [...new Set(codes)].map((code) => ({ code, label: humanise(code) }))
}
