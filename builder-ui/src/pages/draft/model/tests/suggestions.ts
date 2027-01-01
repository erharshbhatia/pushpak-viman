import { humanize, nodeName, outcomeLabel } from "@/entities/flow"
import { deriveDiagnosis, type DiagnosisContext } from "@/features/check-run"
import type { Diagnosis } from "@/shared/api/builder/diagnosis"
import type {
  CoveragePath,
  EdgeDriver,
  GenerateRequest,
  PathStep,
  Suggestion,
  SuggestionStatus,
} from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

/** What moves a route along each step, in words. */
export const DRIVER_WORDS = {
  BUTTON: "Button press",
  TEXT: "Customer message",
  EVENT: "System update",
  TIMER: "Time passing",
  PROMPT_EXPIRY: "No reply",
  TOOL_RESULT: "System result",
  TOOL_ERROR: "System failure",
  GUARD: "Data check",
  MODEL: "Model decision",
} satisfies Record<EdgeDriver, string>

/** What moves a route on at this step, in words. */
export function pathStepWords(step: PathStep): string {
  switch (step.driver) {
    case "BUTTON":
      return `presses ${humanize(step.button ?? step.edge.label)}`
    case "TEXT":
      return "sends a message"
    case "EVENT":
      return step.source ? `${humanize(step.source)} update` : "a system sends an update"
    case "TIMER":
      return "timer runs out"
    case "PROMPT_EXPIRY":
      return "does not reply in time"
    case "TOOL_RESULT":
      return "a system returns data"
    case "TOOL_ERROR": {
      const code = step.constraints.find((c) => c.operator === "error_code")?.value
      const label = step.edge.label.startsWith("error:") ? step.edge.label.slice(6) : null
      const errorCode = typeof code === "string" ? code : label

      return errorCode ? `a system fails with ${errorCode}` : "a system fails"
    }

    case "GUARD":
      return "saved data decides the way"
    case "MODEL":
      return "the model decides the way"
    default:
      // Compiles only while every driver has words; a newer engine's driver still reads.
      step.driver satisfies never

      return "the flow moves on"
  }
}

/** A suggested test as its row shows it: title, steps, badge and why. */
export interface SuggestionRow {
  diagnosis: Diagnosis | null
  id: string
  title: string
  drivers: string[]
  badge: string | null
  reason: string | null
  suggestion: Suggestion
}

interface SuggestionRowInput {
  suggestion: Suggestion
  paths?: readonly CoveragePath[]
  context?: DiagnosisContext
}

/** A suggestion as its row: its route in words, its badge and its diagnosis. */
export function suggestionRow({
  suggestion,
  paths = [],
  context = {},
}: SuggestionRowInput): SuggestionRow {
  const path = paths.find(
    (p) => p.id === suggestion.path_id && p.criterion === suggestion.criterion,
  )
  const title = asObject(suggestion.scenario).title
  const fallback = path?.steps.map(pathStepWords).join(", then ")

  return {
    diagnosis: deriveDiagnosis(suggestion, { ...context, paths, kind: "suggestion" }),
    id: suggestion.id,
    title:
      (typeof title === "string" ? title.trim() : "") || fallback || routeName(suggestion, path),
    drivers: [...new Set((path?.steps ?? []).map((step) => DRIVER_WORDS[step.driver]))],
    badge: suggestionBadge(suggestion, path),
    reason: suggestion.status === "UNDRIVABLE" ? suggestion.reason : null,
    suggestion,
  }
}

/** A suggestion's name from its route: how it ends, else how it starts, else the path id. */
function routeName(suggestion: Suggestion, path: CoveragePath | undefined): string {
  if (path?.outcome) return outcomeLabel(path.outcome)

  return path?.intent ? nodeName(path.intent) : suggestion.path_id
}

/** The badge a suggestion carries: why it cannot run as is, or null. */
function suggestionBadge(suggestion: Suggestion, path: CoveragePath | undefined): string | null {
  if (suggestion.status === "UNDRIVABLE") return "can't be reached"

  if (suggestion.fixture_ref || path?.steps.some((step) => step.constraints.length))
    return "needs data"

  return suggestion.needs_model ? "needs model" : null
}

/** The order the suggestion groups show in. */
export const SUGGESTION_ORDER: readonly SuggestionStatus[] = [
  "NEW",
  "UNDRIVABLE",
  "ACCEPTED",
  "DISMISSED",
]
/** Each suggestion group's heading. */
export const SUGGESTION_STATUS_WORDS = {
  NEW: "Not added yet",
  UNDRIVABLE: "Can't be reached",
  ACCEPTED: "Added tests",
  DISMISSED: "Dismissed tests",
} satisfies Record<SuggestionStatus, string>

function routeDetails(path: CoveragePath | undefined): (string | null)[] {
  if (!path) return []

  return [
    path.intent ? `starts with ${humanize(path.intent)}` : null,
    ...path.steps.map((step) => `${stepAction(step)} at ${nodeName(step.edge.source)}`),
  ]
}

/** What happens at a step of a route, in words, for telling routes with one name apart. */
function stepAction(step: PathStep): string {
  if (step.driver === "GUARD")
    return `takes ${humanize(step.edge.label) || "the way"} to ${nodeName(step.edge.target)}`

  if (step.driver === "TOOL_RESULT")
    return `${step.tool ? humanize(step.tool) : "a system"} returns data`

  if (step.driver === "TOOL_ERROR" && step.tool)
    return `${humanize(step.tool)}: ${pathStepWords(step)}`

  if (step.driver === "EVENT") return `${pathStepWords(step)}: ${humanize(step.edge.label)}`

  return pathStepWords(step)
}

interface GroupSuggestionsInput {
  suggestions: readonly Suggestion[]
  paths?: readonly CoveragePath[]
  context?: DiagnosisContext
}

/** Suggestion rows grouped by status; rows that share a title get the detail that tells them apart. */
export function groupSuggestions({ suggestions, paths = [], context = {} }: GroupSuggestionsInput) {
  const rows = suggestions.map((suggestion) => suggestionRow({ suggestion, paths, context }))
  const byTitle = new Map<string, SuggestionRow[]>()

  for (const row of rows) {
    const group = byTitle.get(row.title) ?? []

    group.push(row)
    byTitle.set(row.title, group)
  }

  for (const group of byTitle.values()) {
    if (group.length < 2) continue

    group.sort((a, b) => a.id.localeCompare(b.id))
    const details = group.map((row) =>
      routeDetails(
        paths.find(
          (path) =>
            path.id === row.suggestion.path_id && path.criterion === row.suggestion.criterion,
        ),
      ),
    )

    group.forEach((row, index) => {
      const detail = defined(details[index], "details[index]").find(
        (text, position) =>
          text && details.every((other, i) => i === index || other[position] !== text),
      )

      row.title += ` — ${detail || `route ${index + 1}/${group.length}`}`
    })
  }

  return SUGGESTION_ORDER.flatMap((status) => {
    const grouped = rows
      .filter((row) => row.suggestion.status === status)
      .toSorted((a, b) => a.title.localeCompare(b.title) || a.id.localeCompare(b.id))

    return grouped.length
      ? [{ status, heading: SUGGESTION_STATUS_WORDS[status], rows: grouped }]
      : []
  })
}

interface EditedSuggestionInput {
  suggestion: Suggestion
  scenario: JsonObject
  existing: readonly JsonValue[]
}

/** A suggestion edited before it is kept: a free `G<n>` id and the route it was generated from. */
export function editedSuggestion({
  suggestion,
  scenario,
  existing,
}: EditedSuggestionInput): JsonObject {
  const ids = new Set(existing.map((item) => asObject(item).id))
  let id = typeof scenario.id === "string" && scenario.id ? scenario.id : "G1"

  for (let n = 1; ids.has(id); n++) id = `G${n}`

  return {
    ...scenario,
    id,
    generated: {
      ...asObject(asObject(suggestion.scenario).generated),
      path_id: suggestion.path_id,
      criterion: suggestion.criterion,
    },
  }
}

/** A request for suggested tests, with the defaults filled in. */
export function generateRequest(
  settings: Partial<GenerateRequest> = {},
): Required<GenerateRequest> {
  return {
    criterion: settings.criterion ?? "EDGES",
    k: settings.k ?? 1,
    max_paths: settings.max_paths ?? 50,
    use_model: settings.use_model ?? false,
  }
}
