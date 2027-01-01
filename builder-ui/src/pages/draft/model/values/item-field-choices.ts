/**
 * The fields of the items in a list, in the catalog's words, so an author picks "Customer ID"
 * from a dropdown instead of typing `account_id`. Pure; the words come from the
 * catalog's field titles, else the field name in words.
 */
import { elementType, humanise, typeIndex, type ScopeVocabulary } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"

/** One field of a list's items, as the picker offers it. */
export interface ItemFieldChoice {
  /** The stored field name (`account_id`). */
  name: string
  /** What the author sees ("Customer ID"). */
  title: string
}

interface ItemFieldChoicesInput {
  listType: string | null
  spec: JsonObject
  vocabulary: ScopeVocabulary
}

/** The fields of one item of a list of `listType`, titled; empty when the item type is not known. */
export function itemFieldChoices({
  listType,
  spec,
  vocabulary,
}: ItemFieldChoicesInput): ItemFieldChoice[] {
  const element = elementType(listType)

  if (!element) return []

  const fields = typeIndex(spec, vocabulary).get(element) ?? []

  return fields.map((f) => ({ name: f.name, title: f.title?.trim() || humanise(f.name) }))
}
