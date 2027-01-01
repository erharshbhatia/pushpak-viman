import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

/**
 * Intents in plain words: the author names what the customer
 * wants and lists what customers might say; the intent id and the menu button id are
 * generated and never shown. An id the author (or a seeded graph) chose is kept when the name
 * changes; only an id this UI generated, or a placeholder, follows the name. Pure.
 */
import { buttonIdFromLabel, intentIdFromName, labelOfButton } from "./ids"
import { stringList } from "./sections"

/** An intent id as the router expects one (and as this UI generates). */
export const INTENT_ID = /^[A-Z][A-Z0-9_]*$/

const PLACEHOLDER_IDS = new Set(["", "NEW_INTENT"])

function idOf(intent: JsonObject): string {
  return typeof intent.id === "string" ? intent.id : ""
}

/** An intent's name (its description), or ''. */
export function nameOf(intent: JsonObject): string {
  return typeof intent.description === "string" ? intent.description : ""
}

function otherIds(intents: readonly JsonValue[], index: number): string[] {
  return intents.flatMap((it, i) => (i === index ? [] : [idOf(asObject(it))]))
}

interface GeneratedFromInput {
  id: string
  name: string
  taken: readonly string[]
}

/** Whether `id` was generated (unnamed yet, a placeholder, or from `name`), so it may follow a new name. */
function generatedFrom({ id, name, taken }: GeneratedFromInput): boolean {
  return (
    name.trim() === "" ||
    PLACEHOLDER_IDS.has(id) ||
    !INTENT_ID.test(id) ||
    id === intentIdFromName(name, taken)
  )
}

interface RenameIntentInput {
  intents: readonly JsonValue[]
  index: number
  name: string
}

/** The intents with intent `index` named `name`; a generated id follows the name. */
export function renameIntent({ intents, index, name }: RenameIntentInput): JsonValue[] {
  return intents.map((raw, i) => {
    if (i !== index) return raw

    const intent = asObject(raw)
    const taken = otherIds(intents, index)
    const id = idOf(intent)
    const nextId =
      generatedFrom({ id, name: nameOf(intent), taken }) && name.trim()
        ? intentIdFromName(name, taken)
        : id

    return { ...intent, id: nextId, description: name }
  })
}

/** A new, unnamed way to start (its id is generated from the workflow's name until it is named). */
export function addIntent(intents: readonly JsonValue[], workflowName: string): JsonValue[] {
  const taken = intents.map((it) => idOf(asObject(it)))

  return [
    ...intents,
    { id: intentIdFromName(workflowName, taken), description: "", examples: {}, buttons: [] },
  ]
}

/** Example lines by language code. */
export function examplesOf(intent: JsonObject): [string, string[]][] {
  return Object.entries(asObject(intent.examples)).map(([language, lines]) => [
    language,
    stringList(lines),
  ])
}

interface WithExamplesInput {
  intent: JsonObject
  language: string
  lines: string[]
}

/** The intent with its examples in `language` replaced by `lines`. */
export function withExamples({ intent, language, lines }: WithExamplesInput): JsonObject {
  return { ...intent, examples: { ...asObject(intent.examples), [language]: lines } }
}

/** The intent without its examples in `language`. */
export function withoutLanguage(intent: JsonObject, language: string): JsonObject {
  const { [language]: _gone, ...rest } = asObject(intent.examples)

  return { ...intent, examples: rest }
}

/** The intent's first menu button id, or `''`. */
export function menuButtonOf(intent: JsonObject): string {
  return stringList(intent.buttons)[0] ?? ""
}

/** The language the main label field edits; the engine falls back to it. */
export const MENU_LABEL_LANGUAGE = "en"

/** `menu_label` by language code, non-text values dropped. */
export function menuLabelsOf(intent: JsonObject): Record<string, string> {
  return Object.fromEntries(
    Object.entries(asObject(intent.menu_label)).filter(
      (entry): entry is [string, string] => typeof entry[1] === "string",
    ),
  )
}

/** The label stored for `language`, or `''`. */
export function storedMenuLabel(
  intent: JsonObject,
  language: string = MENU_LABEL_LANGUAGE,
): string {
  return menuLabelsOf(intent)[language]?.trim() ?? ""
}

/**
 * "Show on the main menu as": the label stored in the spec (`intents[].menu_label`),
 * else the first menu button read as words, or `''` when the intent is not on the menu.
 */
export function menuLabelOf(intent: JsonObject, language: string = MENU_LABEL_LANGUAGE): string {
  const first = menuButtonOf(intent)

  if (!first) return ""

  return storedMenuLabel(intent, language) || labelOfButton(first)
}

/** The intent with `labels` as its `menu_label`; the key leaves the intent when none is left. */
function withLabels(intent: JsonObject, labels: Record<string, string>): JsonObject {
  const { menu_label: _old, ...rest } = intent

  return Object.keys(labels).length > 0 ? { ...rest, menu_label: labels } : rest
}

/**
 * The intent shown on the main menu as `label` (stored as typed in `menu_label.en`, its button
 * id generated); `''` takes it off the menu, labels and all.
 */
export function withMenuLabel(intent: JsonObject, label: string): JsonObject {
  const rest = stringList(intent.buttons).slice(1)
  const id = buttonIdFromLabel(label)

  if (!id) return withLabels({ ...intent, buttons: rest }, {})

  return withLabels(
    { ...intent, buttons: [id, ...rest] },
    { ...menuLabelsOf(intent), [MENU_LABEL_LANGUAGE]: label },
  )
}

interface WithMenuLabelInInput {
  intent: JsonObject
  language: string
  label: string
}

/** The intent with its menu label in another language set (`''` removes that language). */
export function withMenuLabelIn({ intent, language, label }: WithMenuLabelInInput): JsonObject {
  const { [language]: _old, ...others } = menuLabelsOf(intent)

  return withLabels(intent, label === "" ? others : { ...menuLabelsOf(intent), [language]: label })
}

interface WithMenuButtonInput {
  intent: JsonObject
  buttonId: string
  label?: string
}

/**
 * The intent on the main menu under an existing entry's button id (the menu picker), with the
 * entry's wording as its label.
 */
export function withMenuButton({ intent, buttonId, label = "" }: WithMenuButtonInput): JsonObject {
  const rest = stringList(intent.buttons).slice(1)
  const moved = { ...intent, buttons: [buttonId, ...rest.filter((b) => b !== buttonId)] }

  return label.trim()
    ? withLabels(moved, { ...menuLabelsOf(intent), [MENU_LABEL_LANGUAGE]: label })
    : moved
}
