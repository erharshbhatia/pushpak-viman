import { humanize } from "@/entities/flow"
import { parseFixture } from "@/entities/scenario"
import type { Fixture, FixtureOrigin, PreviewFixture } from "@/shared/api/builder/dto"
import { isApiError } from "@/shared/api/builder/errors"
import type { JsonValue } from "@/shared/lib/json"

/** Where a test customer came from, in words. */
export const ORIGIN_WORDS = {
  HAND: "Added by hand",
  GENERATED: "Generated for a test",
  DESCRIBED: "From a description",
} satisfies Record<FixtureOrigin, string>

/** One test customer as the list shows it; a built-in one has no stored fixture. */
export interface FixtureRow {
  id: string
  label: string
  origin: string
  readOnly: boolean
  fixture: Fixture | null
}

/** Built-in and stored test customers as one list, by name; a stored one never hides a built-in one. */
export function fixtureList(
  packaged: readonly PreviewFixture[],
  stored: readonly Fixture[],
): FixtureRow[] {
  const builtIn = new Set(packaged.map((p) => p.id))
  const rows: FixtureRow[] = packaged.map((fixture) => ({
    id: fixture.id,
    label: fixture.summary || fixture.title || fixture.id,
    origin: "Built in",
    readOnly: true,
    fixture: null,
  }))

  for (const fixture of stored) {
    if (builtIn.has(fixture.id)) continue

    rows.push({
      id: fixture.id,
      label: fixture.id,
      origin: ORIGIN_WORDS[fixture.origin],
      readOnly: false,
      fixture,
    })
  }

  return rows.toSorted((a, b) => a.label.localeCompare(b.label))
}

/** Why a description cannot be sent yet, or null when it can. */
export function validateDescribe(text: string): string | null {
  return text.trim() ? null : "Describe the customer you need."
}

/** Why describing a customer failed, in words the author can act on. */
export function describeError(error: unknown): string {
  if (isApiError(error) && error.status === 503 && error.code === "model_not_configured")
    return "Describing a customer needs the model; set GOOGLE_API_KEY on the engine and try again."

  return isApiError(error) ? error.detail : "The customer could not be described. Try again."
}

/** A test's customer in a few words: the base it starts from, and whether it is changed. */
export function summarizeFixture(value: JsonValue | undefined): string {
  const fixture = parseFixture(value)

  if (fixture === null) return "No test customer selected"

  if (typeof fixture === "string") return humanize(fixture)

  return "ref" in fixture ? humanize(fixture.ref) : `${humanize(fixture.base)} with changes`
}
