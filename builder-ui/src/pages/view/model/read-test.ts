/**
 * A saved test read out in plain words for a published version's Tests page, which shows tests
 * without editing them: one line per script entry and one per final check. No ids, keys or
 * codes where a plain word exists; the whole test is also kept as JSON, so nothing a line leaves
 * out is hidden. Pure.
 */
import { humanize, menuIntent, menuLabel, menuStartWords, outcomeLabel } from "@/entities/flow"
import {
  advanceText,
  ENTRY_NAMES,
  entryKind,
  scriptOf,
  STATUS_WORDS,
  typedText,
  type EntryKind,
} from "@/entities/scenario"
import { lookup } from "@/shared/lib/guards"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

/** One script entry: what kind of thing happens, and what exactly. */
export interface TestLine {
  /** Its place in the script, from 1. */
  n: number
  kind: EntryKind | null
  /** The left column: "Customer", "Bot should be", "Time passes"… */
  label: string
  words: string
}

/** A test as a read-only page shows it. */
export interface ReadTest {
  title: string
  lines: TestLine[]
  /** The end-of-test checks, one sentence each. */
  checks: string[]
  /** The whole test as stored, for the "As JSON" view. */
  json: string
}

const quote = (text: string): string => `‘${text.trim()}’`

/** Text values of a list field, quoted and joined ("‘hi’, ‘hello’"). */
function phrases(value: JsonValue | undefined): string | null {
  const quoted = (Array.isArray(value) ? value : [value]).flatMap((v) =>
    typeof v === "string" && v.trim() !== "" ? [quote(v)] : [],
  )

  return quoted.length > 0 ? quoted.join(", ") : null
}

function statusWords(status: JsonValue | undefined): string | null {
  if (typeof status !== "string") return null

  return lookup(STATUS_WORDS, status) ?? humanize(status)
}

function customerWords(value: JsonValue | undefined, spec: JsonObject | null): string {
  const said = typedText(value)

  if (said !== null) {
    const intent = menuIntent(said)

    return intent ? `types the menu code for ‘${menuLabel(intent, spec)}’` : `says ${quote(said)}`
  }

  const button = asObject(value).button

  if (typeof button !== "string") return "sends a file"

  const start = menuStartWords(button, spec)

  return start ?? `taps ${humanize(button.replace(/^choice\./, ""))}`
}

function expectWords(value: JsonValue | undefined): string {
  const e = asObject(value)
  const parts: string[] = []
  const status = statusWords(e.status)

  if (status) parts.push(status)

  if (typeof e.cursor === "string") parts.push(`at ${humanize(e.cursor.split("/").pop() ?? "")}`)

  const says = phrases(e.says)

  if (says) parts.push(`says ${says}`)

  const never = phrases(e.never_says)

  if (never) parts.push(`never says ${never}`)

  const saved = Object.keys(asObject(e.ctx)).length

  if (saved > 0) parts.push(`${saved} saved ${saved === 1 ? "value" : "values"}`)

  const known = new Set(["status", "cursor", "says", "never_says", "ctx"])
  const more = Object.keys(e).filter((k) => !known.has(k)).length

  if (more > 0) parts.push(`${more} more ${more === 1 ? "check" : "checks"} (see JSON)`)

  return parts.length > 0 ? parts.join(" · ") : "anything (no check set)"
}

function eventWords(value: JsonValue | undefined): string {
  const e = asObject(value)
  const source = typeof e.source === "string" ? humanize(e.source) : "a system"

  return typeof e.status === "string" ? `${source} says ${humanize(e.status)}` : source
}

function lineFor({
  entry,
  n,
  spec,
}: {
  entry: JsonValue
  n: number
  spec: JsonObject | null
}): TestLine {
  const kind = entryKind(entry)
  const body = asObject(entry)

  if (kind === null)
    return { n, kind, label: "Other", words: "an entry this page cannot read (see JSON)" }

  const value = body[kind]
  const label = ENTRY_NAMES[kind]

  const tool = asObject(value).tool
  const words = {
    user: () => customerWords(value, spec),
    expect: () => expectWords(value),
    advance: () => advanceText(body) ?? "how long is not set",
    event: () => eventWords(value),
    fault: () => (typeof tool === "string" ? humanize(tool) : "a system"),
    contact: () => "the customer writes from another chat",
    crash: () => "the worker restarts",
  } satisfies Record<EntryKind, () => string>

  return { n, kind, label, words: words[kind]() }
}

function checkWords(assert: JsonObject): string[] {
  const out: string[] = []

  if (typeof assert.outcome === "string")
    out.push(`It should end with ‘${outcomeLabel(assert.outcome)}’.`)

  const visited = Array.isArray(assert.visited) ? assert.visited.length : 0

  if (visited > 0)
    out.push(`It should pass ${visited} ${visited === 1 ? "card" : "cards"} in order.`)

  const counted = Object.keys(asObject(assert.visit_count)).length

  if (counted > 0)
    out.push(`It checks how often ${counted} ${counted === 1 ? "card runs" : "cards run"}.`)

  const tools = Object.keys(asObject(assert.tool_calls)).length

  if (tools > 0) out.push(`It checks ${tools} system ${tools === 1 ? "action" : "actions"}.`)

  const created = Object.keys(asObject(assert.created)).length

  if (created > 0) out.push(`It checks the records created (${created}).`)

  const known = new Set(["outcome", "visited", "visit_count", "tool_calls", "created"])
  const more = Object.keys(assert).filter((k) => !known.has(k)).length

  if (more > 0) out.push(`${more} more ${more === 1 ? "check" : "checks"} (see JSON).`)

  return out
}

/** `scenario` read out for a read-only page; `spec` names the menu topics it starts from. */
export function readTest(scenario: JsonValue, spec: JsonObject | null = null): ReadTest {
  const s = asObject(scenario)

  return {
    title: typeof s.title === "string" ? s.title : "",
    lines: scriptOf(scenario).map((entry, index) => lineFor({ entry, n: index + 1, spec })),
    checks: checkWords(asObject(s.assert)),
    json: JSON.stringify(scenario, null, 2),
  }
}
