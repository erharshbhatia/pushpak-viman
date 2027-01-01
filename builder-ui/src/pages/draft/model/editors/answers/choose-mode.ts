/**
 * A CHOOSE's two modes, typed answers or options from a saved list, and the list helpers its
 * editor uses: which saved lists there are, their items' fields, and switching modes. Pure.
 */
import type { ScopeEntry } from "@/entities/flow"
import { humanise } from "@/entities/flow"
import { asObject, type JsonObject } from "@/shared/lib/json"

/** Fixed `choices` (typed answers), or options from data (`options`). A new node types answers. */
export function typesAnswers(config: JsonObject): boolean {
  return config.options === undefined || config.options === null
}

/** Fixed `choices`, or options from data (`options` + `option_id` + `option_label`). */
export function isFixedChoice(config: JsonObject): boolean {
  return config.choices !== undefined && config.choices !== null
}

const DATA_KEYS = ["options", "option_id", "option_label"] as const
const FIXED_KEYS = ["choices", "choice_labels"] as const

/** Switch CHOOSE modes: the other mode's fields become unset (null, as stored graphs carry them). */
export function setChooseMode(config: JsonObject, fixed: boolean): JsonObject {
  const next: JsonObject = { ...config }

  for (const key of fixed ? DATA_KEYS : FIXED_KEYS) if (key in next) next[key] = null

  if (fixed && !isFixedChoice(next)) next.choices = []

  return next
}

/** A saved detail that holds a list: `ctx.<slot>` with a list type (`list[...]` / `list<...>`). */
export interface SavedList {
  path: string
  name: string
  /** The declared type, e.g. `list[local.Account]`. */
  type: string
}

/** A field of the list's items: `name` is stored as `item.<name>`, `label` is what the author sees. */
export interface ItemField {
  name: string
  label: string
}

interface ItemFieldsInput {
  list: SavedList
  spec: JsonObject
  catalogTypes: readonly {
    name: string
    fields: readonly { name: string; title?: string | null }[]
  }[]
}

/**
 * The fields of one item of `list`, by plain name; null when the item shape is unknown (an untyped
 * list, or an item type the catalog and the flow do not describe).
 */
export function itemFields({ list, spec, catalogTypes }: ItemFieldsInput): ItemField[] | null {
  const itemType = /^list\s*[[<]\s*([^\]>]+?)\s*[\]>]$/.exec(list.type)?.[1]

  if (!itemType) return null

  const named = catalogTypes.find((t) => t.name === itemType)

  if (named)
    return named.fields.map((f) => ({ name: f.name, label: f.title?.trim() || humanise(f.name) }))

  const local = itemType.startsWith("local.")
    ? asObject(asObject(spec.types)[itemType.slice(6)])
    : null
  const fields = local ? Object.keys(asObject(local.fields)) : []

  return fields.length > 0 ? fields.map((name) => ({ name, label: humanise(name) })) : null
}

/** The `id`-like field of an item, when there is one. */
export const idLike = (fields: readonly ItemField[] | null): ItemField | undefined =>
  fields?.find((f) => f.name === "id") ?? fields?.find((f) => f.name.endsWith("_id"))

/** The lists the flow keeps in context, each with its name and type. */
export function savedLists(scope: readonly ScopeEntry[]): SavedList[] {
  return scope.flatMap((e) =>
    e.origin === "context" &&
    /^ctx\.[^.]+$/.test(e.path) &&
    /^list\b/.test(e.type ?? "") &&
    e.availability !== "never"
      ? [{ path: e.path, name: e.label ?? e.path, type: e.type ?? "" }]
      : [],
  )
}

interface StartLookupModeInput {
  config: JsonObject
  list: SavedList
  fields?: ItemField[] | null
}

/**
 * Typed answers → answers from a lookup, starting on `list`. The mode is read from `options`
 * and an empty value does not survive a save (blank fields are dropped), so it needs a list.
 */
export function startLookupMode({ config, list, fields = null }: StartLookupModeInput): JsonObject {
  return pickList({ config: setChooseMode(config, false), list, fields })
}

interface PickListInput {
  config: JsonObject
  list: SavedList
  fields: ItemField[] | null
}

/** Choose `list`: what identifies each item starts on its `id`-like field, else unset (the old one may not exist). */
export function pickList({ config, list, fields }: PickListInput): JsonObject {
  const id = idLike(fields)

  return { ...config, options: list.path, option_id: id ? `item.${id.name}` : null }
}
