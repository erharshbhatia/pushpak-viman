/**
 * How the customer opens a test chat: one of the workflow's ways to
 * start, read from its intents' example phrases. Pure.
 */
import { humanize } from "@/entities/flow"
import type { JsonObject, JsonValue } from "@/shared/lib/json"

/** An intent's `examples` by language, as the spec stores it (anything else reads as none). */
function examplesOf(spec: JsonObject, intent: string): JsonValue | undefined {
  const found = (Array.isArray(spec.intents) ? spec.intents : []).find(
    (i) => i !== null && typeof i === "object" && !Array.isArray(i) && i.id === intent,
  )

  return found && typeof found === "object" && !Array.isArray(found) ? found.examples : undefined
}

/** The words a customer opens an intent with: its first example, else the intent in words. */
export function firstExample(spec: JsonObject, intent: string): string {
  const examples = examplesOf(spec, intent)
  // English first: stored documents do not keep the order of their languages.
  const lists =
    examples && typeof examples === "object" && !Array.isArray(examples)
      ? [examples.en, ...Object.values(examples)]
      : []

  for (const list of lists)
    if (Array.isArray(list) && typeof list[0] === "string" && list[0].trim()) return list[0].trim()

  return humanize(intent)
}

/**
 * How a way to start reads in "Customer opens with": its first phrase,
 * and how many other phrases it knows, so the author sees the whole way to start is offered.
 */
export function openingText(spec: JsonObject, intent: string): string {
  const first = firstExample(spec, intent)
  const examples = examplesOf(spec, intent)
  const total =
    examples && typeof examples === "object" && !Array.isArray(examples)
      ? Object.values(examples).reduce<number>(
          (n, list) => n + (Array.isArray(list) ? list.length : 0),
          0,
        )
      : 0

  return total > 1 ? `‘${first}’ (or ${total - 1} other ways of saying it)` : `‘${first}’`
}
