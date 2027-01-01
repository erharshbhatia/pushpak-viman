/**
 * Test customers described, not ids. A preview's world is loaded
 * from a fixture, and each fixture names customers; the author picks a described person
 * ("A. Sen — power is off, nothing else going on"), never a fixture id or a user key.
 *
 * What the API gives:
 * - `fixtures[].summary`: one plain sentence; falls back to the fixture's `title`;
 * - `fixtures[].covers{intents[], tools[]}`: what the fixture is made for. A fixture is relevant
 *   to a workflow when one of its intents or tool operations is one the workflow uses. Without
 *   `covers` (or with both lists empty) relevance is unknown: every customer is listed, and none
 *   is picked by default (the engine's default world applies).
 *
 * Pure: options and a spec in, a list out.
 */
import type { Fixture, PreviewOptions } from "@/shared/api/builder/dto"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

/** The options endpoint owns customer identities; stored data without one uses the fixture's default customer. */
export function withStoredFixtures(
  options: PreviewOptions,
  stored: readonly Fixture[],
): PreviewOptions {
  const fixtures = new Map(options.fixtures.map((fixture) => [fixture.id, fixture]))
  const customers = [...options.customers]

  for (const fixture of stored) {
    if (!fixtures.has(fixture.id))
      fixtures.set(fixture.id, {
        id: fixture.id,
        title: fixture.id,
        covers: { intents: [], tools: [] },
      })

    if (!customers.some((customer) => customer.fixture === fixture.id))
      customers.push({ fixture: fixture.id, user_key: "", label: fixture.id })
  }

  return { ...options, fixtures: [...fixtures.values()], customers }
}

/** A fixture as the API describes it (`summary`, `covers{intents, tools}`), both optional. */
export type DescribedFixture = PreviewOptions["fixtures"][number]

/** A test customer as the picker shows them: who they are and what is going on. */
export interface DescribedCustomer {
  /** `fixture|user_key|name`: one option of the picker. */
  key: string
  fixture: string
  userKey: string
  /** The customer's display name from the fixture (`A. Sen`). */
  name: string
  /** What is going on with this customer, in one sentence. */
  description: string
  /** True: made for this workflow; false: made for another; null: the fixture does not say. */
  relevant: boolean | null
}

interface CustomerKeyInput {
  fixture: string
  userKey: string
  name?: string
}

/** One option per customer: a fixture may name one number twice (two accounts of one person). */
export function customerKey({ fixture, userKey, name = "" }: CustomerKeyInput): string {
  return `${fixture}|${userKey}|${name}`
}

/** The fixture's plain sentence (`summary`, else its `title`). */
export function fixtureSummary(fixture: DescribedFixture): string {
  const summary = typeof fixture.summary === "string" ? fixture.summary.trim() : ""

  return summary || fixture.title
}

/** Everything a workflow uses that a fixture's `covers` can name, lower-cased. */
export function workflowCoverage(spec: JsonObject): Set<string> {
  const out = new Set<string>()
  const add = (v: JsonValue | undefined) => {
    if (typeof v === "string" && v) out.add(v.toLowerCase())
  }
  const intents = Array.isArray(spec.intents) ? spec.intents : []

  for (const intent of intents) add(asObject(intent).id)

  const connectors = asObject(spec.graph).connectors

  if (Array.isArray(connectors)) connectors.forEach(add)

  for (const raw of Object.values(asObject(spec.nodes))) {
    const node = asObject(raw)

    add(node.tool)

    for (const call of Object.values(asObject(node.calls))) add(asObject(call).tool)

    if (node.type === "WAIT_EVENT") add(node.source)

    add(asObject(node.correlate).source)
  }

  return out
}

/** Whether a fixture is made for this workflow (null: the fixture does not say). */
export function isRelevant(
  fixture: DescribedFixture,
  coverage: ReadonlySet<string>,
): boolean | null {
  const named = [...(fixture.covers?.intents ?? []), ...(fixture.covers?.tools ?? [])]

  if (named.length === 0) return null

  return named.some((c) => typeof c === "string" && coverage.has(c.toLowerCase()))
}

/** The tools the workflow's actions (`ACT`) call, lower-cased: what a successful case exercises. */
export function workflowWrites(spec: JsonObject): Set<string> {
  const out = new Set<string>()

  for (const raw of Object.values(asObject(spec.nodes))) {
    const node = asObject(raw)

    if (node.type === "ACT" && typeof node.tool === "string" && node.tool)
      out.add(node.tool.toLowerCase())
  }

  return out
}

interface FitInput {
  fixture: DescribedFixture
  writes: ReadonlySet<string>
  coverage: ReadonlySet<string>
}

/**
 * How well a fixture fits the workflow's successful case: the
 * number of its actions the fixture lets run, then how many of the workflow's tools it covers.
 * The customer whose request goes through comes before refusal cases.
 */
function fit({ fixture, writes, coverage }: FitInput): [number, number] {
  let written = 0
  let covered = 0

  for (const raw of fixture.covers?.tools ?? []) {
    if (typeof raw !== "string") continue

    const tool = raw.toLowerCase()

    if (writes.has(tool)) written += 1

    if (coverage.has(tool)) covered += 1
  }

  return [written, covered]
}

/** The order of a customer's relevance: made for this workflow, not known, made for another. */
function rank(c: DescribedCustomer): number {
  if (c.relevant === true) return 0

  return c.relevant === null ? 1 : 2
}

/** A name without a trailing account number: `L. Mondal 3` → `L. Mondal`. */
function personOf(name: string): string {
  return name.replace(/\s+\d+$/, "").trim()
}

/**
 * One row per person: the same person listed once per account
 * (`L. Mondal 1` … `L. Mondal 6`, one fixture and one number) becomes `L. Mondal (6 accounts)`.
 */
export function mergeAccounts(list: readonly DescribedCustomer[]): DescribedCustomer[] {
  const out: DescribedCustomer[] = []
  const counts = new Map<string, number>()
  const groupOf = (c: DescribedCustomer) => `${c.fixture}|${c.userKey}|${personOf(c.name)}`

  for (const c of list) {
    const group = groupOf(c)

    counts.set(group, (counts.get(group) ?? 0) + 1)
  }

  const seen = new Set<string>()

  for (const c of list) {
    const group = groupOf(c)
    const count = counts.get(group) ?? 1

    if (count === 1 || personOf(c.name) === c.name) {
      out.push(c)
      continue
    }

    if (seen.has(group)) continue

    seen.add(group)
    out.push({ ...c, name: `${personOf(c.name)} (${count} accounts)` })
  }

  return out
}

/**
 * Every customer of every fixture, described, one row per person: the ones made for this
 * workflow first, the case where it succeeds before refusal cases, in the API's order otherwise.
 */
export function describedCustomers(options: PreviewOptions, spec: JsonObject): DescribedCustomer[] {
  const coverage = workflowCoverage(spec)
  const writes = workflowWrites(spec)
  const fixtures = new Map<string, DescribedFixture>(options.fixtures.map((f) => [f.id, f]))
  const list = options.customers.flatMap((c): { c: DescribedCustomer; fit: [number, number] }[] => {
    const fixture = fixtures.get(c.fixture)

    if (!fixture) return []

    return [
      {
        c: {
          key: customerKey({ fixture: c.fixture, userKey: c.user_key, name: c.label }),
          fixture: c.fixture,
          userKey: c.user_key,
          name: c.label,
          description: fixtureSummary(fixture),
          relevant: isRelevant(fixture, coverage),
        },
        fit: fit({ fixture, writes, coverage }),
      },
    ]
  })
  const sorted = list
    .map(({ c, fit: score }, i) => ({ c, fit: score, i }))
    .toSorted(
      (a, b) =>
        rank(a.c) - rank(b.c) ||
        (a.c.relevant === true ? b.fit[0] - a.fit[0] || b.fit[1] - a.fit[1] : 0) ||
        a.i - b.i,
    )
    .map(({ c }) => c)

  return mergeAccounts(sorted)
}

/** The customers the picker lists: the relevant ones, or all when none is known to be (or `showAll`). */
export function shownCustomers(
  all: readonly DescribedCustomer[],
  showAll: boolean,
): DescribedCustomer[] {
  const relevant = all.filter((c) => c.relevant === true)

  return showAll || relevant.length === 0 ? [...all] : relevant
}

/** The customer a new test chat starts with: the first one made for this workflow, if any is known. */
export function defaultCustomer(all: readonly DescribedCustomer[]): DescribedCustomer | null {
  return all.find((c) => c.relevant === true) ?? null
}

/** The option text: the name and what is going on, never the user key or the fixture id. */
export function customerText(customer: DescribedCustomer): string {
  return `${customer.name} — ${customer.description}`
}

/** The described customer a running world was started with (null for the engine's default). */
export function customerOfWorld(
  all: readonly DescribedCustomer[],
  world: { fixture: string | null; user_key: string },
): DescribedCustomer | null {
  if (!world.fixture) return null

  return all.find((c) => c.fixture === world.fixture && c.userKey === world.user_key) ?? null
}
