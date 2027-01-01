import { defined } from "@/shared/lib/defined"
/**
 * COLLECT presets: the common kinds of answer a COLLECT
 * asks for — an account or instance ID, a phone number, a name, an email, an amount, a
 * date, a preferred time, a number of N digits, yes/no, free text, a photo — each filling the
 * slot's type, extract, pattern and validate and the node's accept, so an author never writes
 * a regular expression or a validator for them. A preset says whether the answer is personal
 * data (the saved slot is marked). `matchCollectPreset` says which preset a stored node is (or
 * null: custom). New questions allow 3 tries. Pure: no React.
 */
import type { JsonObject, JsonValue } from "@/shared/lib/json"
import { asObject } from "@/shared/lib/json"

/** How a COLLECT takes the value out of the answer (the slot's `extract`). */
export type Extract = "auto" | "pattern" | "model" | "none"

/** The extract options in plain words (engine: `nodes/extraction.py`, `model_slot_extraction.py`). */
export const EXTRACT_WORDS = {
  auto: "Automatic: take the part that matches the pattern (the whole answer when there is no pattern); only if that finds nothing, the AI model looks for the value.",
  pattern: "Pattern only: take the part of the answer that matches the pattern; no AI model.",
  model:
    "AI model first: the model reads the answer and proposes the value; if it fails, the pattern is used. The check below still decides.",
  none: "Whole answer: take the answer exactly as typed; no pattern, no AI model.",
} as const satisfies Record<Extract, string>

/** One kind of answer a COLLECT can ask for, with everything it fills. */
export interface CollectPreset {
  id: string
  label: string
  /** What it does, in one line. */
  summary: string
  type: string
  extract: Extract
  /** A Python regular expression searched in the answer (the slot `pattern`), or null; it may
   * depend on the limit (a number of N digits). */
  pattern: string | null | ((limit: string) => string | null)
  accept: readonly ("text" | "attachment")[]
  /** The `validate` for the preset's limit (`limit`: free text's characters, an amount's maximum). */
  validate: (limit: string) => string | null
  /** Reads a stored `validate` back: the limit it was built with ('' for none), or null. */
  readValidate: (validate: string | null) => string | null
  /** The limit's label, when the preset has one. */
  limitLabel?: string
  /** The answer is personal data (mobile, email, name): its slot is marked `pii`. */
  personal?: boolean
}

/** Tries a new question allows before it gives up. */
export const DEFAULT_TRIES = 3

function patternOf(preset: CollectPreset, limit: string): string | null {
  return typeof preset.pattern === "function" ? preset.pattern(limit) : preset.pattern
}

const exactly =
  (expected: string | null) =>
  (validate: string | null): string | null =>
    validate === expected ? "" : null

const MAX_NUMBER = /^(?:\d+(?:\.\d+)?|params\.[A-Za-z_][A-Za-z0-9_]*)$/

const DIGITS = /^[1-9]\d?$/

/** Every COLLECT preset, in the picker's order. */
export const COLLECT_PRESETS: readonly CollectPreset[] = [
  {
    id: "free_text",
    label: "Free text",
    summary: "The whole answer as typed, not empty, optionally up to a number of characters.",
    type: "string",
    extract: "none",
    pattern: null,
    accept: ["text"],
    validate: (n) =>
      /^\d+$/.test(n.trim()) ? `size(value) > 0 && size(value) <= ${n.trim()}` : "size(value) > 0",
    readValidate: (v) => {
      if (v === "size(value) > 0") return ""

      const m = /^size\(value\) > 0 && size\(value\) <= (\d+)$/.exec(v ?? "")

      return m ? defined(m[1], "m[1]") : null
    },
    limitLabel: "Up to (characters; optional)",
  },
  {
    id: "record_id",
    label: "Account or instance ID",
    summary: "Letters, a dash and digits, such as AK-1001 or gpu-nil-01, found in the answer.",
    type: "string",
    extract: "pattern",
    pattern: "\\b([A-Za-z]+(?:-[A-Za-z]+)*-\\d{2,})\\b",
    accept: ["text"],
    validate: () => "value.matches('^[A-Za-z]+(-[A-Za-z]+)*-[0-9]{2,}$')",
    readValidate: exactly("value.matches('^[A-Za-z]+(-[A-Za-z]+)*-[0-9]{2,}$')"),
    personal: true,
  },
  {
    id: "phone",
    label: "Phone number",
    summary: "A phone number of 7 to 15 digits, with or without a leading +, found in the answer.",
    type: "string",
    extract: "pattern",
    pattern: "\\+?\\b\\d{7,15}\\b",
    accept: ["text"],
    validate: () => "value.matches('^[+]?[0-9]{7,15}$')",
    readValidate: exactly("value.matches('^[+]?[0-9]{7,15}$')"),
    personal: true,
  },
  {
    id: "name",
    label: "Name",
    summary: 'A person’s name; the AI model reads answers such as "it’s Sam Lee".',
    type: "string",
    extract: "model",
    pattern: null,
    accept: ["text"],
    validate: () => "size(value) > 1 && size(value) <= 80",
    readValidate: exactly("size(value) > 1 && size(value) <= 80"),
    personal: true,
  },
  {
    id: "time_slot",
    label: "Preferred time slot",
    summary:
      'When the customer would like to be called, e.g. "tomorrow morning"; the AI model reads it.',
    type: "string",
    extract: "model",
    pattern: null,
    accept: ["text"],
    validate: () => "size(value) > 0",
    readValidate: exactly("size(value) > 0"),
  },
  {
    id: "digits",
    label: "N-digit number",
    summary: "A number with exactly the given count of digits, found anywhere in the answer.",
    type: "string",
    extract: "pattern",
    pattern: (n) => (DIGITS.test(n.trim()) ? `\\b\\d{${n.trim()}}\\b` : "\\d+"),
    accept: ["text"],
    validate: (n) =>
      DIGITS.test(n.trim()) ? `value.matches('^[0-9]{${n.trim()}}$')` : "value.matches('^[0-9]+$')",
    readValidate: (v) => {
      if (v === "value.matches('^[0-9]+$')") return ""

      const m = /^value\.matches\('\^\[0-9\]\{([1-9]\d?)\}\$'\)$/.exec(v ?? "")

      return m ? defined(m[1], "m[1]") : null
    },
    limitLabel: "How many digits",
  },
  {
    id: "mobile",
    label: "Mobile number (any 10 digits)",
    summary: "A 10-digit mobile number, found anywhere in the answer.",
    type: "string",
    extract: "pattern",
    pattern: "\\d{10}",
    accept: ["text"],
    validate: () => "value.matches('^[0-9]{10}$')",
    readValidate: exactly("value.matches('^[0-9]{10}$')"),
    personal: true,
  },
  {
    id: "email",
    label: "Email",
    summary: "An email address, found anywhere in the answer.",
    type: "string",
    extract: "pattern",
    pattern: "[^@\\s]+@[^@\\s]+\\.[^@\\s]+",
    accept: ["text"],
    validate: () => "value.matches('^[^@ ]+@[^@ ]+[.][^@ ]+$')",
    readValidate: exactly("value.matches('^[^@ ]+@[^@ ]+[.][^@ ]+$')"),
    personal: true,
  },
  {
    id: "amount",
    label: "Amount",
    summary: "A positive amount (a decimal number), optionally up to a maximum.",
    type: "decimal",
    extract: "auto",
    pattern: null,
    accept: ["text"],
    validate: (max) =>
      MAX_NUMBER.test(max.trim()) ? `value > 0 && value <= ${max.trim()}` : "value > 0",
    readValidate: (v) => {
      if (v === "value > 0") return ""

      const m = /^value > 0 && value <= (\S+)$/.exec(v ?? "")

      return m && MAX_NUMBER.test(defined(m[1], "m[1]")) ? defined(m[1], "m[1]") : null
    },
    limitLabel: "At most (a number or params.name; optional)",
  },
  {
    id: "date",
    label: "Date",
    summary: 'A date, saved as text YYYY-MM-DD; the AI model reads answers such as "next Monday".',
    type: "string",
    extract: "model",
    pattern: "\\d{4}-\\d{2}-\\d{2}",
    accept: ["text"],
    validate: () => "value.matches('^[0-9]{4}-[0-9]{2}-[0-9]{2}$')",
    readValidate: exactly("value.matches('^[0-9]{4}-[0-9]{2}-[0-9]{2}$')"),
  },
  {
    id: "yes_no",
    label: "Yes/No",
    summary: 'Yes or no; free-text answers such as "sure" or "nope" are understood.',
    type: "bool",
    extract: "auto",
    pattern: null,
    accept: ["text"],
    validate: () => null,
    readValidate: exactly(null),
  },
  {
    id: "attachment",
    label: "Photo or attachment",
    summary: "A photo or file: it follows the attachment edge; a typed answer is kept as text.",
    type: "string",
    extract: "none",
    pattern: null,
    accept: ["text", "attachment"],
    validate: () => null,
    readValidate: exactly(null),
  },
]

export function collectPreset(id: string): CollectPreset | undefined {
  return COLLECT_PRESETS.find((p) => p.id === id)
}

function text(value: JsonValue | undefined): string | null {
  return typeof value === "string" && value !== "" ? value : null
}

function acceptOf(config: JsonObject): string[] {
  return Array.isArray(config.accept) ? config.accept.map(String) : ["text"]
}

/** The preset a COLLECT node's config is, with its limit, or null (custom). */
export function matchCollectPreset(
  config: JsonObject,
): { preset: CollectPreset; limit: string } | null {
  const slot = asObject(config.slot)
  const accept = acceptOf(config)

  for (const preset of COLLECT_PRESETS) {
    if (text(slot.type) !== preset.type) continue

    if ((text(slot.extract) ?? "auto") !== preset.extract) continue

    if (accept.join(",") !== preset.accept.join(",")) continue

    const limit = preset.readValidate(text(slot.validate))

    if (limit === null || text(slot.pattern) !== patternOf(preset, limit)) continue

    return { preset, limit }
  }

  return null
}

/** `ctx.mobile_number` → `mobile_number`: the slot name a Save as suggests. */
export function slotNameFrom(saveAs: JsonValue | undefined): string {
  return typeof saveAs === "string" ? (saveAs.split(".").pop() ?? "") : ""
}

interface ApplyCollectPresetInput {
  config: JsonObject
  preset: CollectPreset
  limit?: string
}

/**
 * `config` with `preset` applied: the slot's type, extract, pattern and validate and the
 * node's accept; the slot name is kept, or taken from Save as when there is none.
 */
export function applyCollectPreset({
  config,
  preset,
  limit = "",
}: ApplyCollectPresetInput): JsonObject {
  const slot = asObject(config.slot)
  const name = text(slot.name) ?? slotNameFrom(config.save_as)

  return {
    ...config,
    slot: {
      ...slot,
      name,
      type: preset.type,
      extract: preset.extract,
      pattern: patternOf(preset, limit),
      validate: preset.validate(limit),
    },
    accept: [...preset.accept],
  }
}

interface FollowSaveAsInput {
  before: JsonObject
  after: JsonObject
}

/**
 * After an edit, a slot name that was empty or followed the old Save as follows the new one,
 * so an author who only sets Save as never has to name the slot.
 */
export function followSaveAs({ before, after }: FollowSaveAsInput): JsonObject {
  if (before.save_as === after.save_as) return after

  const slot = asObject(after.slot)
  const name = text(slot.name)

  if (name !== null && name !== slotNameFrom(before.save_as)) return after

  const next = slotNameFrom(after.save_as)

  if (!next) return after

  return { ...after, slot: { ...slot, name: next } }
}
