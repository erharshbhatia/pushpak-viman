/**
 * The graph-level (non-node) sections of a graph document (graph-format §2-§9) and the edits
 * the settings panels make to them. Pure: no React. Every edit returns a new document that
 * keeps every key it does not touch, including keys this UI does not know (they round-trip).
 */
import type { JsonObject, JsonValue } from "@/shared/lib/json"
import { asObject } from "@/shared/lib/json"

/** The graph-level sections the settings panels edit, in order. */
export const SECTIONS = [
  "graph",
  "intents",
  "params",
  "context",
  "types",
  "responses",
  "policies",
  "prompts",
  "defaults",
  "interface",
  "requires",
] as const
export type SectionKey = (typeof SECTIONS)[number]

/** Top-level keys the canvas edits, not the Settings tab (`entry` is edited under General). */
const CANVAS_KEYS = new Set(["nodes"])

/** The document without the canvas's keys: what the Settings tab edits. */
export function settingsPart(document: JsonObject): JsonObject {
  return Object.fromEntries(Object.entries(document).filter(([key]) => !CANVAS_KEYS.has(key)))
}

interface RevertSettingsInput {
  current: JsonObject
  loaded: JsonObject
}

/**
 * Undo the Settings tab's edits: every settings key as `loaded` has it, the canvas's `nodes`
 * (with any unsaved canvas edits) as `current` has them.
 */
export function revertSettings({ current, loaded }: RevertSettingsInput): JsonObject {
  const canvas = Object.entries(current).filter(([key]) => CANVAS_KEYS.has(key))

  return { ...settingsPart(loaded), ...Object.fromEntries(canvas) }
}

interface WithKeyInput {
  document: JsonObject
  key: string
  value: JsonValue
}

/** The document with `key` set to `value`; every other key is kept as it was. */
export function withKey({ document, key, value }: WithKeyInput): JsonObject {
  return { ...document, [key]: value }
}

/** A map section (`params`, `context`, ...) as an object; absent or null reads as `{}`. */
export function mapSection(document: JsonObject, key: string): JsonObject {
  return asObject(document[key])
}

/** A list section (`intents`) as an array; absent or null reads as `[]`. */
export function listSection(document: JsonObject, key: string): JsonValue[] {
  const value = document[key]

  return Array.isArray(value) ? value : []
}

interface RenameEntryInput {
  map: JsonObject
  from: string
  to: string
}

/** Rename a map entry, keeping its position and value. Refuses (returns null) on a clash. */
export function renameEntry({ map, from, to }: RenameEntryInput): JsonObject | null {
  if (from === to) return map

  if (to in map || !to) return null

  return Object.fromEntries(Object.entries(map).map(([k, v]) => [k === from ? to : k, v]))
}

export function removeEntry(map: JsonObject, key: string): JsonObject {
  return Object.fromEntries(Object.entries(map).filter(([k]) => k !== key))
}

/** A new key `base`, `base_2`, ... not yet in `map`. */
export function freshKey(map: JsonObject, base: string): string {
  if (!(base in map)) return base

  for (let n = 2; ; n++) if (!(`${base}_${n}` in map)) return `${base}_${n}`
}

interface SetFieldInput {
  object: JsonObject
  key: string
  value: JsonValue | undefined
}

/** `{ ...object, [key]: value }`, or without `key` when `value` is undefined. */
export function setField({ object, key, value }: SetFieldInput): JsonObject {
  if (value === undefined) return removeEntry(object, key)

  return { ...object, [key]: value }
}

/**
 * A param value of `kind` from text. The result always has that kind, because the kind shown is
 * read back from the stored value: a number param whose text is empty or not a number stores 0
 * rather than a string, which would turn it back into a string param.
 */
export function paramFromText(text: string, kind: ParamKind): JsonValue {
  if (kind === "boolean") return text.trim() === "true"

  if (kind === "number") return numberFromText(text) ?? 0

  return text
}

/** A finite number from text, or null (empty, partial like `-`, or not a number). */
export function numberFromText(text: string): number | null {
  const n = Number(text)

  return text.trim() !== "" && Number.isFinite(n) ? n : null
}

export type ParamKind = "string" | "number" | "boolean"

/** The kind of a param's value (text when it is neither a number nor yes/no). */
export function paramKind(value: JsonValue | undefined): ParamKind {
  if (typeof value === "boolean") return "boolean"

  if (typeof value === "number") return "number"

  return "string"
}

/** Comma- or newline-separated text → trimmed non-empty items. */
export function splitList(text: string): string[] {
  return text.split(/[\n,]/).flatMap((s) => {
    const item = s.trim()

    return item ? [item] : []
  })
}

/** Newline-separated text → trimmed non-empty lines (items may contain commas). */
export function splitLines(text: string): string[] {
  return text.split("\n").flatMap((s) => {
    const line = s.trim()

    return line ? [line] : []
  })
}

/** The strings of a list value; none for anything else. */
export function stringList(value: JsonValue | undefined): string[] {
  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : []
}
