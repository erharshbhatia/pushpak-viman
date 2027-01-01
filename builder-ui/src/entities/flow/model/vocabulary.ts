/**
 * The catalog's words for the story cards: tool titles and business-error labels, the
 * named types (for the declared order of enum values), subgraph titles, event-source titles and
 * enum value labels.
 *
 * The shapes are the catalog's: a tool has an optional `title`, `business_errors` (codes)
 * and `business_error_labels` (code → sentence), and inputs with `enum_labels` (value → label); a
 * named type's fields carry `enum_labels`; an event source has a `title` and `statuses`
 * (`[{value, label}]`) for the `status_field` of its `payload_type`. Every reader falls back for a
 * connector that declares none: a tool without a title is named from its operation in words, an
 * error code or value without a label is the code in words.
 */
import type { NamedTypeFields } from "./data-scope"
import type { StoryVocabulary, ToolWords } from "./story"

/** A field as the catalog lists it (a named type's field or a tool input). */
interface FieldLike {
  name: string
  type: string
  enum_labels?: Readonly<Record<string, string>> | null
}

/** A tool as `/catalog/tools` lists it (title and labels optional). */
export interface ToolLike {
  name: string
  title?: string | null
  business_errors?: readonly string[] | null
  business_error_labels?: Readonly<Record<string, string>> | null
  inputs?: readonly FieldLike[] | null
}

/** A named type as `/catalog/types` lists it. */
export interface TypeLike {
  name: string
  fields: readonly FieldLike[]
}

/** An event source as `/catalog/event-sources` lists it (the label fields optional). */
export interface EventSourceLike {
  name: string
  title?: string | null
  payload_type?: string | null
  status_field?: string | null
  statuses?: readonly { value: string; label: string | null }[] | null
}

/** A catalog tool's title and business errors in words. */
export function toolWords(tool: ToolLike): ToolWords {
  const labels = tool.business_error_labels ?? {}
  const codes = tool.business_errors ?? Object.keys(labels)

  return {
    title: tool.title ?? undefined,
    businessErrors: codes.map((code) => ({ code, label: labels[code] })),
  }
}

/** The story vocabulary from the catalog's tools, types, flows and event sources. */
export function vocabularyFrom(parts: {
  tools?: readonly ToolLike[] | undefined
  types?: readonly TypeLike[] | undefined
  subgraphs?: readonly { ref: string; title: string }[] | undefined
  eventSources?: readonly EventSourceLike[] | undefined
}): StoryVocabulary {
  const valueLabels = new Map<string, Record<string, string>>()
  const addLabels = (key: string, labels: Readonly<Record<string, string>> | null | undefined) => {
    if (labels && Object.keys(labels).length)
      valueLabels.set(key, { ...valueLabels.get(key), ...labels })
  }

  // Event-source status labels first: a type's own enum labels win where both name a value.
  for (const source of parts.eventSources ?? []) {
    const statuses = source.statuses ?? []
    const type = parts.types?.find((t) => t.name === source.payload_type)
    const field = type?.fields.find((f) => f.name === source.status_field)

    if (!field || statuses.length === 0) continue

    const labels: Record<string, string> = {}

    for (const s of statuses) if (s.label) labels[s.value] = s.label

    addLabels(field.type, labels)
  }

  for (const t of parts.types ?? []) for (const f of t.fields) addLabels(f.type, f.enum_labels)

  for (const tool of parts.tools ?? [])
    for (const f of tool.inputs ?? []) addLabels(f.type, f.enum_labels)

  const namedTypes: NamedTypeFields[] = (parts.types ?? []).map((t) => ({
    name: t.name,
    fields: t.fields.map((f) => ({ name: f.name, type: f.type })),
  }))
  const eventSources = new Map<string, string>()

  for (const source of parts.eventSources ?? []) {
    if (source.title?.trim()) eventSources.set(source.name, source.title.trim())
  }

  return {
    tools: new Map((parts.tools ?? []).map((t) => [t.name, toolWords(t)])),
    namedTypes,
    subgraphs: new Map((parts.subgraphs ?? []).map((s) => [s.ref, s.title])),
    valueLabels,
    eventSources,
  }
}
