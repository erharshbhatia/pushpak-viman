import { lookup } from "@/shared/lib/guards"
import { asObject, type JsonObject } from "@/shared/lib/json"

/**
 * The data scope in the catalog's words:
 * every readable field gets a plain label ("ECC case › Stage", "The customer's mobile number"),
 * the saved item it belongs to (for grouped pickers), the plain labels of its values (the
 * catalog's `enum_labels` and event-source `statuses`, else the code in words), and whether it
 * is saved before the node being edited (`entities/flow/model/slot-flow.ts`). Pickers show these;
 * the stored value stays the path. Pure; engine-generic (the words come from the catalog and the
 * graph).
 */
import { elementType, enumValues, typeKind } from "./condition/fields"
import type { ScopeEntry, ScopeItemField } from "./data-scope"
import { humanise } from "./plain-words"
import { availabilityOf, type SlotFlow } from "./slot-flow"
import { specContext } from "./spec"

/** A named type's field as the catalog lists it (title optional). */
export interface WordedField {
  name: string
  type: string
  title?: string | null
}

/** A named type with its fields' titles. */
interface WordedType {
  name: string
  fields: readonly WordedField[]
}

/** What words a scope: type and field titles, and value labels. */
export interface ScopeVocabulary {
  /** Named types (catalog and the graph's own), for field titles along a path. */
  types: readonly WordedType[]
  /** Type (an `enum[...]` text) → value → label, from the catalog (`vocabulary.ts`). */
  valueLabels: ReadonlyMap<string, Readonly<Record<string, string>>>
}

/** The group the built-in values are listed under. */
const BUILT_IN_GROUP = "From the conversation"

const BUILT_IN_LABELS = {
  "turn.text": "The customer’s last message",
  "turn.button": "The button the customer tapped",
  "turn.attachments": "Files the customer sent",
  "conversation.id": "This conversation (reference)",
  "conversation.channel": "Where the customer is chatting",
  "conversation.language": "The customer’s language",
  "conversation.contact.id": "The customer’s contact (reference)",
  "conversation.contact.mobile": "The customer’s mobile number",
  "traversal.id": "This run of the workflow (reference)",
  now: "Now (the current time)",
} satisfies Record<string, string>

const LOCAL_LABELS = {
  value: "The answer being checked",
  item: "Each item",
  result: "This step’s result",
} satisfies Record<string, string>

/**
 * Leading words that only say how a value was got ("Get the", "Look up", "Wait for"): a slot
 * named after its step reads as what it holds, `get_the_ecc_case` → "ECC case".
 */
const HOW_GOT =
  /^(?:get|fetch|find|look up|lookup|read|load|wait for|ask for)(?: (?:the|an|a|their|its))? (?=\S)/i

/** A saved slot as a person names it: `get_the_ecc_case` → "ECC case", `account` → "Account". */
export function slotWords(slot: string): string {
  const words = humanise(slot)
  const trimmed = words.replace(HOW_GOT, "")

  if (trimmed === words || trimmed === "") return words

  return trimmed.charAt(0).toUpperCase() + trimmed.slice(1)
}

/** Named types (catalog and the document's own) by name, with their worded fields. */
export function typeIndex(
  spec: JsonObject,
  vocabulary: ScopeVocabulary,
): Map<string, readonly WordedField[]> {
  const index = new Map<string, readonly WordedField[]>()

  for (const t of vocabulary.types) index.set(t.name, t.fields)

  for (const [name, raw] of Object.entries(asObject(spec.types))) {
    const fields = Object.entries(asObject(asObject(raw).fields)).map(([field, def]) => {
      const type = asObject(def).type

      return { name: field, type: typeof type === "string" ? type : "unknown" }
    })

    index.set(`local.${name}`, fields)
  }

  return index
}

interface FieldWordsInput {
  rest: readonly string[]
  type: string | null
  types: Map<string, readonly WordedField[]>
}

/** The words of each field after the root along `rest`, starting from type `type`. */
function fieldWords({ rest, type, types }: FieldWordsInput): string[] {
  const out: string[] = []
  let current = type

  for (const name of rest) {
    const field = current ? types.get(current)?.find((f) => f.name === name) : undefined

    out.push(field?.title?.trim() || humanise(name))
    current = field?.type ?? null
  }

  return out
}

/** The plain labels of a type's values: the catalog's, else each code in words; yes/no for booleans. */
export function valueLabelsOf(
  type: string | null | undefined,
  vocabulary: Pick<ScopeVocabulary, "valueLabels">,
): Record<string, string> | null {
  if (typeKind(type) === "bool") return { true: "Yes", false: "No" }

  const values = enumValues(type)

  if (!values) return null

  const known =
    vocabulary.valueLabels.get((type ?? "").trim()) ?? vocabulary.valueLabels.get(type ?? "") ?? {}

  return Object.fromEntries(values.map((v) => [v, known[v]?.trim() || humanise(v)]))
}

function wordedItemField(field: WordedField, vocabulary: ScopeVocabulary): ScopeItemField {
  const { name, type } = field
  const labels = valueLabelsOf(type, vocabulary)
  const words = { name, type, label: field.title?.trim() || humanise(name) }

  return labels ? { ...words, valueLabels: labels } : words
}

interface WordScopeInput {
  scope: readonly ScopeEntry[]
  spec: JsonObject
  vocabulary: ScopeVocabulary
  flow?: SlotFlow | null
}

/** `scope` with labels, groups, value labels and, given `flow`, availability before the node. */
export function wordScope({ scope, spec, vocabulary, flow = null }: WordScopeInput): ScopeEntry[] {
  const types = typeIndex(spec, vocabulary)
  const context = specContext(spec)

  return scope.map((entry) => {
    const [root = "", ...rest] = entry.path.split(".")
    let label: string
    let group: string
    let availability: ScopeEntry["availability"]

    if (entry.origin === "context") {
      const slot = rest[0] ?? ""
      const slotType = asObject(context[slot]).type

      group = slotWords(slot)
      label = [
        group,
        ...fieldWords({
          rest: rest.slice(1),
          type: typeof slotType === "string" ? slotType : null,
          types,
        }),
      ].join(" › ")

      if (flow) availability = availabilityOf(flow, slot)
    } else if (entry.origin === "built-in") {
      group = BUILT_IN_GROUP
      label = lookup(BUILT_IN_LABELS, entry.path) ?? entry.path.split(".").map(humanise).join(" › ")
      availability = flow ? "always" : undefined
    } else if (entry.origin === "input") {
      group = "Given to this flow"
      label = rest.map(humanise).join(" › ")
      availability = flow ? "always" : undefined
    } else if (entry.origin === "params") {
      group = "Settings"
      label = rest.map(humanise).join(" › ")
      availability = flow ? "always" : undefined
    } else {
      group = "This step"
      label = lookup(LOCAL_LABELS, root) ?? entry.path.split(".").map(humanise).join(" › ")
    }

    const labels = valueLabelsOf(entry.type, vocabulary)
    const worded: ScopeEntry = { ...entry, label, group }

    if (labels) worded.valueLabels = labels

    const itemType = elementType(entry.type)
    const itemFields = itemType ? types.get(itemType) : undefined

    if (itemFields) worded.itemFields = itemFields.map((f) => wordedItemField(f, vocabulary))

    if (availability) worded.availability = availability

    return worded
  })
}

/** The label of `path` in a worded scope, else the path in words (never `ctx.`). */
export function labelOfPath(scope: readonly ScopeEntry[], path: string): string {
  const found = scope.find((s) => s.path === path)?.label

  if (found) return found

  const parts = path.split(".").filter(Boolean)

  if (parts[0] === "ctx")
    return [slotWords(parts[1] ?? ""), ...parts.slice(2).map(humanise)].join(" › ")

  return parts.map(humanise).join(" › ") || path
}
