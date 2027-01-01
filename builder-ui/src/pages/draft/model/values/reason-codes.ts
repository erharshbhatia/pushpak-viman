/**
 * HANDOFF reason codes as tags: the stored CEL list of strings (`['A', 'B']`) read
 * as codes and written back, and suggestions gathered from the codes other graphs use. Pure.
 */

import { parseStringList, stringListLiteral, specNodes } from "@/entities/flow"
import type { JsonObject, JsonValue } from "@/shared/lib/json"

/** The codes of a stored value, or null when it is an expression the tag input cannot show. */
export function readReasonCodes(value: JsonValue | undefined): string[] | null {
  if (value === undefined || value === null || value === "") return []

  if (typeof value !== "string") return null

  return parseStringList(value)
}

/** The CEL list of strings the engine reads for `codes`. */
export function writeReasonCodes(codes: readonly string[]): string {
  return stringListLiteral(codes)
}

/** A code as authors write them: upper case, words joined by `_`. */
export function normaliseCode(text: string): string {
  return text
    .trim()
    .toUpperCase()
    .replace(/[^A-Z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
}

/** Every reason code the HANDOFF nodes of `specs` use, sorted, without duplicates. */
export function reasonCodesIn(specs: readonly JsonObject[]): string[] {
  const found = new Set<string>()

  for (const spec of specs) {
    for (const { type, stored } of specNodes(spec)) {
      if (type !== "HANDOFF") continue

      for (const code of readReasonCodes(stored.reason_codes) ?? []) found.add(code)
    }
  }

  return [...found].toSorted()
}

/** `codes` with `code` added, or taken out when it is already there (a suggestion chip's click). */
export function toggleCode(codes: readonly string[], code: string): string[] {
  return codes.includes(code) ? codes.filter((c) => c !== code) : [...codes, code]
}
