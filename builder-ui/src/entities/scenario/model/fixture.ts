/**
 * A test's customer (its `fixture`): a stored customer by name or ref, or one with a patch on
 * top.
 */
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

// Type aliases, not interfaces: a fixture is written back as JSON, so it needs their implicit
// index signature to be a JsonValue.
/** A stored customer named by its ref. */
export type FixtureRef = { ref: string }

/** A stored customer with a patch on top. */
export type PatchedFixture = { base: string; patch: JsonObject }

/** A test's customer: a stored one by name, by ref, or with a patch on top. */
export type ScenarioFixture = string | FixtureRef | PatchedFixture

/** A test's `fixture` value read into its customer; null when it is not one. */
export function parseFixture(value: JsonValue | undefined): ScenarioFixture | null {
  if (typeof value === "string") return value.trim() ? value : null

  const object = asObject(value)

  if (typeof object.ref === "string" && object.ref.trim() && Object.keys(object).length === 1)
    return { ref: object.ref }

  const patch = object.patch

  return typeof object.base === "string" &&
    object.base.trim() &&
    patch !== null &&
    typeof patch === "object" &&
    !Array.isArray(patch) &&
    Object.keys(object).every((key) => key === "base" || key === "patch")
    ? { base: object.base, patch }
    : null
}

/** A test's customer as the `fixture` value it is written as. */
export function formatFixture(value: ScenarioFixture): JsonValue {
  return value
}

/** The stored customer a test's `fixture` starts from (its name, ref or base), or null. */
export function fixtureBase(value: JsonValue | undefined): string | null {
  const fixture = parseFixture(value)

  if (typeof fixture === "string") return fixture

  if (fixture && "ref" in fixture) return fixture.ref

  return fixture?.base ?? null
}
