/**
 * Response modes in plain words: "Fixed wording" for `TEMPLATE`,
 * "AI-phrased (with fixed fallback)" for `LLM_PHRASED`. An AI-phrased response needs a
 * fallback, so switching to it copies the text into an empty fallback. Pure.
 */
import { asObject, type JsonObject } from "@/shared/lib/json"

/** Plain names for the response modes (the stored value is the enum). */
export const MODE_LABELS = {
  TEMPLATE: "Fixed wording",
  LLM_PHRASED: "AI-phrased (with fixed fallback)",
} satisfies Record<string, string>

/** The response after a mode change: AI-phrased needs a fallback, so an empty one starts as the text. */
export function withMode(response: JsonObject, mode: string): JsonObject {
  const next: JsonObject = { ...response, mode }
  const fallbackEmpty =
    next.fallback === null ||
    next.fallback === undefined ||
    Object.keys(asObject(next.fallback)).length === 0

  if (mode === "LLM_PHRASED" && fallbackEmpty && next.text !== null && next.text !== undefined) {
    next.fallback = structuredClone(next.text)
  }

  return next
}
