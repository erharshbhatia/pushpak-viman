/** Field definitions shared by several node types. */
import type { FieldDef } from "../types"

/**
 * Where the result is saved: set and declared automatically (`autofill/save-slot.ts`),
 * so it is only edited under More options.
 */
export const SAVE_AS: FieldDef = {
  kind: "ctxPath",
  path: ["save_as"],
  label: "Saved as (advanced)",
  help: "Saved automatically under the step’s name; change it only to save into another value.",
  advanced: true,
}

/** What a question asks. */
export const PROMPT: FieldDef = {
  kind: "ref",
  source: "response",
  path: ["prompt"],
  label: "What the bot asks",
}

/** How long a question waits for an answer. */
export const PROMPT_TTL: FieldDef = {
  kind: "duration",
  path: ["prompt_ttl"],
  label: "If the customer doesn’t answer within…",
  help: "Then the step takes its “If time runs out” way out (the graph’s default otherwise).",
  advanced: true,
}

/** The fields every question has. */
export const QUESTION_FIELDS: readonly FieldDef[] = [PROMPT, PROMPT_TTL]
