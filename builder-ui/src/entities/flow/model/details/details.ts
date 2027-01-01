import { defined } from "@/shared/lib/defined"
import { lookup } from "@/shared/lib/guards"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { unreachable } from "@/shared/lib/unreachable"

/**
 * The customer details a message can insert, by friendly name: what this conversation saves
 * (context slots and the fields of their types, with the catalog's field titles), the customer's
 * contact details, today's date, and the workflow's
 * shared settings. A detail with a fixed set of values that have labels (a catalog field's
 * `enum_labels`, or an `enum[...]` slot) can also be said in words. Each item knows the
 * template it writes; the author never sees it. Pure and engine-generic.
 */
import { readLabelMap } from "../answer-labels"
import { humanise, slugOf, uniqueId } from "../plain-words"
import { specContext, specParams, specSlot } from "../spec"
import { detailSource, parseTemplate, partSource, wordsSource, type TemplatePart } from "./template"

/** What the details read from the catalog (`/catalog/types`). */
export interface DetailType {
  name: string
  fields: readonly {
    name: string
    type: string
    title?: string | null
    enum_labels?: Readonly<Record<string, string>> | null
  }[]
}

/** The menu group a detail is listed under. */
export type DetailGroup = "saved" | "customer" | "time" | "settings" | "option"

/** Each detail group's heading in the menu. */
export const GROUP_TITLES = {
  option: "This option",
  saved: "Saved in this conversation",
  customer: "About the customer",
  time: "Date and time",
  settings: "Shared settings",
} satisfies Record<DetailGroup, string>

/** One detail a message can insert, as the menu lists it. */
export interface DetailItem {
  /** The friendly name shown on the chip and in the menu ("Account › Account ID"). */
  name: string
  group: DetailGroup
  /** What the menu inserts. */
  source: string
  /** For filtering the menu. */
  path: string
  /** "in words" variant of a coded value. */
  words?: boolean
}

/** Engine built-ins a message may read, by name (graph-format §5.1 roots allowed in templates). */
const BUILT_INS: readonly { path: string; name: string; group: DetailGroup; filter?: string }[] = [
  { path: "conversation.contact.mobile", name: "Customer’s mobile number", group: "customer" },
  { path: "now", name: "Today’s date", group: "time", filter: "date" },
  { path: "now", name: "The time now", group: "time", filter: "datetime" },
]

/** How a filter reads after a name; unknown filters read as "(formatted)". */
const FILTER_WORDS = {
  date: "as a date",
  datetime: "as date and time",
  inr: "in rupees",
  mask: "partly hidden",
  upper: "in capitals",
  lower: "in small letters",
  length: "how many",
  default: "or a default",
} satisfies Record<string, string>

const MAX_DEPTH = 3
const PRINTABLE = /^(string|int|decimal|float|bool|date|datetime|enum\s*\[.*\])$/s

function enumMembers(type: string): string[] | null {
  const m = /^enum\s*\[(.*)\]$/s.exec(type.trim())

  if (!m) return null

  return defined(m[1], "m[1]")
    .split(",")
    .flatMap((v) => {
      const member = v.trim().replace(/^['"]|['"]$/g, "")

      return member ? [member] : []
    })
}

/** The catalog and local types by name, with their fields' metadata. */
/** The date filter a detail of `type` offers, or null when it has none (or the filter is off). */
function dateFilterOf(type: string, filters: ReadonlySet<string>): "date" | "datetime" | null {
  if (type === "date" && filters.has("date")) return "date"

  if (type === "datetime" && filters.has("datetime")) return "datetime"

  return null
}

function typeIndex(
  spec: JsonObject,
  types: readonly DetailType[],
): Map<string, DetailType["fields"]> {
  const index = new Map<string, DetailType["fields"]>()

  for (const t of types) index.set(t.name, t.fields)

  for (const [name, raw] of Object.entries(asObject(spec.types))) {
    const fields = Object.entries(asObject(asObject(raw).fields)).map(([field, f]) => ({
      name: field,
      type: stringOr(asObject(f).type, "string"),
    }))

    index.set(`local.${name}`, fields)
  }

  return index
}

/** The labels of a coded value: the catalog's, else an `enum[...]`'s members in words. */
function labelsFor(
  type: string,
  labels: Readonly<Record<string, string>> | null | undefined,
): Record<string, string> | null {
  if (labels && Object.keys(labels).length > 0) return { ...labels }

  const members = enumMembers(type)

  if (!members || members.length === 0) return null

  return Object.fromEntries(members.map((m) => [m, humanise(m)]))
}

interface InsertableDetailsInput {
  spec: JsonObject
  types: readonly DetailType[]
  options?: { locals?: readonly string[]; filters?: readonly string[] }
}

interface AddInput {
  path: string
  name: string
  type: string
  group: DetailGroup
  labels?: Record<string, string> | null
}

interface ExpandInput {
  path: string
  name: string
  type: string
  group: DetailGroup
  depth: number
  labels?: Record<string, string> | null
}

/** Every detail the message can insert, in menu order. */
export function insertableDetails({
  spec,
  types,
  options = {},
}: InsertableDetailsInput): DetailItem[] {
  const index = typeIndex(spec, types)
  const filters = new Set(options.filters ?? Object.keys(FILTER_WORDS))
  const out: DetailItem[] = []
  const add = ({ path, name, type, group, labels }: AddInput) => {
    const filter = dateFilterOf(type, filters)

    // A coded value is offered in words first: customers should read
    // "Technician assigned", not TECHNICIAN_ALLOCATED; the code itself comes second, named so.
    if (labels)
      out.push({
        name: `${name} (in words)`,
        group,
        path,
        source: wordsSource(path, labels),
        words: true,
      })

    out.push({
      name: labels ? `${name} (as a code)` : name,
      group,
      path,
      source: detailSource({ path, filter }),
    })
  }
  const expand = ({ path, name, type, group, depth, labels }: ExpandInput) => {
    const fields = index.get(type)

    if (fields && depth < MAX_DEPTH) {
      for (const f of fields) {
        expand({
          path: `${path}.${f.name}`,
          name: `${name} › ${f.title?.trim() || humanise(f.name)}`,
          type: f.type,
          group,
          depth: depth + 1,
          labels: labelsFor(f.type, f.enum_labels),
        })
      }

      return
    }

    if (type === "" || PRINTABLE.test(type.replace(/\s+/g, " ").trim()))
      add({ path, name, type, group, labels: labels ?? labelsFor(type, null) })
  }

  if ((options.locals ?? []).includes("item"))
    out.push({
      name: "This option",
      group: "option",
      path: "item",
      source: detailSource({ path: "item" }),
    })

  for (const [slot, raw] of Object.entries(specContext(spec))) {
    const type = stringOr(asObject(raw).type, "").trim()

    expand({ path: `ctx.${slot}`, name: humanise(slot), type, group: "saved", depth: 0 })
  }

  for (const b of BUILT_INS) {
    if (b.filter && !filters.has(b.filter)) continue

    out.push({
      name: b.name,
      group: b.group,
      path: b.path,
      source: detailSource({ path: b.path, filter: b.filter ?? null }),
    })
  }

  for (const name of Object.keys(specParams(spec))) {
    out.push({
      name: humanise(name),
      group: "settings",
      path: `params.${name}`,
      source: detailSource({ path: `params.${name}` }),
    })
  }

  return out
}

interface PathNameInput {
  path: string
  spec: JsonObject
  types: readonly DetailType[]
}

/** The friendly name of a path the message reads ("Account › Account ID", "Customer’s mobile number"). */
export function pathName({ path, spec, types }: PathNameInput): string {
  const index = typeIndex(spec, types)
  const [root, ...rest] = path.split(".")

  if (root === "item" && rest.length === 0) return "This option"

  const builtIn = BUILT_INS.find((b) => b.path === path && !b.filter)

  if (builtIn) return builtIn.name

  if (root === "now") return "Now"

  if (root === "params") return humanise(rest.join(" "))

  if (root !== "ctx" || rest.length === 0)
    return humanise(rest.length > 0 ? rest.join(" ") : (root ?? path))

  const slot = defined(rest[0], "rest[0]")
  const names = [humanise(slot)]
  let type = stringOr(specSlot(spec, slot).type, "")

  for (const field of rest.slice(1)) {
    const meta = index.get(type)?.find((f) => f.name === field)

    names.push(meta?.title?.trim() || humanise(field))
    type = meta?.type ?? ""
  }

  return names.join(" › ")
}

/** Whether a path names something the document declares (a slot it reads must be declared, V011). */
export function isDeclared(path: string, spec: JsonObject): boolean {
  const [root, slot] = path.split(".")

  if (root === "ctx") return slot !== undefined && slot in specContext(spec)

  if (root === "params") return slot !== undefined && slot in specParams(spec)

  return true
}

interface ChipLabelInput {
  part: TemplatePart
  spec: JsonObject
  types: readonly DetailType[]
}

/** The chip's words for one part. */
export function chipLabel({ part, spec, types }: ChipLabelInput): string {
  switch (part.kind) {
    case "text":
      return part.text
    case "detail": {
      if (!part.path) {
        // A lookup of answer labels reads as its labels, never as code.
        const labels = Object.values(readLabelMap(part.source))

        return labels.length ? labels.join(" / ") : "a value worked out by a formula"
      }

      const name =
        part.path === "now" && part.filter === "date"
          ? "Today’s date"
          : pathName({ path: part.path, spec, types })

      if (part.path === "now" && part.filter === "date") return name

      return part.filter ? `${name} (${lookup(FILTER_WORDS, part.filter) ?? "formatted"})` : name
    }

    case "words":
      return `${pathName({ path: part.path, spec, types })} (in words)`
    case "when": {
      const inner = part.inner
        .map((p) => (p.kind === "text" ? p.text : `‹${chipLabel({ part: p, spec, types })}›`))
        .join("")
        .replace(/\s+/g, " ")
        .trim()

      return `${inner || pathName({ path: part.path, spec, types })} (when known)`
    }

    case "tag":
      return tagWords(part.body)
    default:
      return unreachable(part)
  }
}

/** `value` when it is text, else `fallback`. */
function stringOr(value: JsonValue | undefined, fallback: string): string {
  return typeof value === "string" ? value : fallback
}

function tagWords(body: string): string {
  const word = body.split(/\s+/)[0] ?? ""

  if (word === "else") return "otherwise"

  if (word.startsWith("end")) return "end"

  if (word === "if" || word === "elif") return word === "if" ? "only if…" : "or if…"

  if (word === "for") return "for each…"

  return "a template instruction"
}

/** The paths of `text` that read something the document does not declare yet (V011's case). */
export function undeclaredPaths(text: string, spec: JsonObject): string[] {
  const out = new Set<string>()
  const visit = (parts: readonly TemplatePart[]) => {
    for (const p of parts) {
      const path = p.kind === "detail" || p.kind === "words" || p.kind === "when" ? p.path : null

      if (path && !isDeclared(path, spec)) out.add(path.split(".").slice(0, 2).join("."))

      if (p.kind === "when") visit(p.inner)
    }
  }

  visit(parseTemplate(text))

  return [...out]
}

/** The slot a new "remember this" detail goes in: the name as an id, unique among the slots. */
export function newSlotName(name: string, spec: JsonObject): string {
  return uniqueId(slugOf({ name, fallback: "detail" }), Object.keys(specContext(spec)))
}

interface WithRememberedSlotInput {
  spec: JsonObject
  slot: string
  type?: string
}

/** The document with slot `slot` of `type` (text by default) declared, for a step to save into. */
export function withRememberedSlot({
  spec,
  slot,
  type = "string",
}: WithRememberedSlotInput): JsonObject {
  if (slot in specContext(spec)) return spec

  return {
    ...spec,
    context: {
      ...asObject(spec.context),
      [slot]: { type, source: "COMPUTED", freshness: null, pii: false },
    },
  }
}

/** A detail a message shows as a raw code although it has words. */
interface CodedDetail {
  path: string
  /** Its name ("Update › Status"). */
  name: string
  /** One code customers would see ("TECHNICIAN_ALLOCATED"). */
  example: string
  /** The "in words" template that replaces it. */
  words: string
}

/** The plain `{{ path }}` chips of `text` whose value has labels: customers would see a code. */
export function codedDetails(text: string, items: readonly DetailItem[]): CodedDetail[] {
  const out = new Map<string, CodedDetail>()

  for (const part of parseTemplate(text)) {
    if (part.kind !== "detail" || !part.path || part.filter || out.has(part.path)) continue

    const item = items.find((i) => i.words && i.path === part.path)

    if (!item) continue

    const words = parseTemplate(item.source)[0]
    const example = words?.kind === "words" ? (Object.keys(words.labels)[0] ?? "") : ""

    out.set(part.path, {
      path: part.path,
      name: item.name.replace(/ \(in words\)$/, ""),
      example,
      words: item.source,
    })
  }

  return [...out.values()]
}

interface SayInWordsInput {
  text: string
  path: string
  words: string
}

/** `text` with every plain `{{ path }}` chip said in words (`words`, the Insert menu's template). */
export function sayInWords({ text, path, words }: SayInWordsInput): string {
  return parseTemplate(text)
    .map((part) =>
      part.kind === "detail" && part.path === path && !part.filter ? words : partSource(part),
    )
    .join("")
}
