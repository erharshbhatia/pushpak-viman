/**
 * A check report in plain words: for each test, a sentence per failure
 * instead of `script[1]: status: expected AWAITING_INPUT, got none`, the conversation with the
 * failing entry highlighted, and the step to open on the canvas.
 *
 * The transcript is the report's `scenarios[].transcript`: lines of `{kind, text, entry, nodes}`
 * (user, reply, visits, event, advance, expect, assert, note; `entry` the script entry,
 * `nodes` the frame paths a `visits` line passed through).
 * Until a report has one, the test's own script stands in: what the customer did and what the
 * test checks, in order, which is enough to see which entry failed. Pure.
 */

import { humanize, nodeName, outcomeLabel } from "@/entities/flow"
import { entryKind, STATUS_WORDS, typedText } from "@/entities/scenario"
import type { Diagnosis } from "@/shared/api/builder/diagnosis"
import { defined } from "@/shared/lib/defined"
import { lookup } from "@/shared/lib/guards"
import { asObject, type JsonValue } from "@/shared/lib/json"
import { unreachable } from "@/shared/lib/unreachable"

import { deriveDiagnosis, type DiagnosisContext } from "./diagnosis/derive"
import { isKeyOf } from "./diagnosis/words"
import { parseFailure, type Failure } from "./failure"

export { parseFailure, type Failure } from "./failure"

/** Each kind of finding of an exploration run, and its group's heading. */
export const FINDING_HEADINGS = {
  UNDRIVABLE_PATH: "Ways that can't be reached",
  SCENARIO_ERROR: "Tests that couldn't run",
  UNHANDLED_TOOL_ERROR: "System failures with no way forward",
  WAIT_NEVER_ENDS: "Waits that never end",
  LOOP_LIMIT: "Too many repeats",
  DUPLICATE_WRITE: "Actions repeated",
  NO_OUTCOME: "No ending recorded",
  UNEXPECTED_END: "Unexpected endings",
} as const
export type FindingKind = keyof typeof FINDING_HEADINGS
/** One finding of an exploration run, with its diagnosis. */
export interface Finding {
  diagnosis: Diagnosis | null
  kind: FindingKind
  node: string | null
  path_id: string | null
  message: string
}

/** A run's findings grouped by kind, in heading order; unknown kinds are left out. */
export function groupFindings(raw: JsonValue | undefined, context: DiagnosisContext = {}) {
  if (!Array.isArray(raw)) return []

  const findings: Finding[] = raw.flatMap((value) => {
    const item = asObject(value)

    if (
      typeof item.kind !== "string" ||
      !isKeyOf(FINDING_HEADINGS, item.kind) ||
      typeof item.message !== "string"
    )
      return []

    return [
      {
        diagnosis: deriveDiagnosis(item, { ...context, kind: "finding" }),
        kind: item.kind,
        node: typeof item.node === "string" ? item.node : null,
        path_id: typeof item.path_id === "string" ? item.path_id : null,
        message: item.message,
      },
    ]
  })

  return Object.keys(FINDING_HEADINGS).flatMap((kind) => {
    if (!isKeyOf(FINDING_HEADINGS, kind)) return []

    const items = findings.filter((item) => item.kind === kind)

    return items.length ? [{ kind, heading: FINDING_HEADINGS[kind], items }] : []
  })
}

/** A scalar as text; anything else (a list, an object) as empty. */
const scalar = (v: JsonValue | undefined): string => {
  if (typeof v === "string") return v

  return typeof v === "number" || typeof v === "boolean" ? String(v) : ""
}
const texts = (v: JsonValue | undefined): string[] =>
  Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : []

const unquote = (text: string | null): string => (text ?? "").replace(/^['"]|['"]$/g, "")
const isNone = (text: string | null) =>
  !text || text === "none" || text === "None" || text === "null"
const status = (code: string | null) =>
  isNone(code)
    ? null
    : (lookup(STATUS_WORDS, defined(code, "code")) ?? humanize(defined(code, "code")).toLowerCase())

/** Names steps for the sentences (frame paths in, the author's names out). */
export type NameOf = (path: string) => string

const defaultName: NameOf = (path) => nodeName(path)

/** One failure as a sentence the author can act on. */
export function plainSentence(failure: Failure, nameOf: NameOf = defaultName): string {
  const { check, expected, actual } = failure

  if (!check) return sentenceCase(failure.actual ?? failure.raw)

  const base =
    check.includes(".") && !check.startsWith("ctx.")
      ? check.slice(check.lastIndexOf(".") + 1)
      : check
  const field = check.startsWith("ctx.") ? check.slice(4) : base

  switch (check.replace(/^[^.]+\.(?=(cursor|status|last_edge)$)/, "")) {
    case "status": {
      const now = status(actual)

      return `The bot should be ${status(expected) ?? "in a workflow"}, but ${
        now
          ? `it was ${now}`
          : "the conversation was not in a workflow (it had not started one, or had already finished)"
      }.`
    }

    case "cursor":
      return `The conversation should be at ‘${nameOf(unquote(expected))}’, but ${
        isNone(actual) ? "it was not at any step" : `it was at ‘${nameOf(unquote(actual))}’`
      }.`
    case "says":
      return `The bot should have said “${unquote(expected)}”, but it did not.`
    case "never_says":
      return `The bot should not have said “${unquote(expected)
        .replace(/^no /, "")
        .replace(/^['"]|['"]$/g, "")}”, but it did.`
    case "outcome":
      return `The workflow should end with ‘${outcomeLabel(unquote(expected))}’, but ${
        isNone(actual) ? "it did not finish" : `it ended with ‘${outcomeLabel(unquote(actual))}’`
      }.`
    case "visited":
      return "The conversation did not pass through the expected steps in that order."
    case "last_edge":
      return `The step should have left by ‘${humanize(unquote(expected)).toLowerCase()}’, but it left by ‘${humanize(unquote(actual)).toLowerCase()}’.`
  }

  if (check.startsWith("tool_calls."))
    return `‘${humanize(field)}’ should run ${times(expected)}, but it ran ${times(actual)}.`

  if (check.startsWith("visit_count."))
    return `‘${nameOf(check.slice("visit_count.".length))}’ should run ${times(expected)}, but it ran ${times(actual)}.`

  if (check.startsWith("created."))
    return `The test should create ${expected} ${humanize(field).toLowerCase()}, but it created ${actual}.`

  if (check.startsWith("outcomes."))
    return `‘${humanize(field)}’ should end with ‘${outcomeLabel(unquote(expected))}’, but ${
      isNone(actual) ? "it did not finish" : `it ended with ‘${outcomeLabel(unquote(actual))}’`
    }.`

  if (check.startsWith("decisions."))
    return `The rule ‘${humanize(unquote(expected))}’ should have decided ‘${humanize(field)}’, but ‘${humanize(unquote(actual))}’ did.`

  if (check.startsWith("ctx."))
    return `The saved value ‘${humanize(field)}’ should be ${unquote(expected)}, but it was ${isNone(actual) ? "empty" : unquote(actual)}.`

  return sentenceCase(failure.raw)
}

function times(n: string | null): string {
  const count = Number(n)

  if (!Number.isFinite(count)) return n ?? "?"

  if (count === 1) return "once"

  return count === 0 ? "not at all" : `${count} times`
}

function sentenceCase(text: string): string {
  const t = text.trim()

  if (!t) return ""

  const s = t.charAt(0).toUpperCase() + t.slice(1)

  return /[.!?]$/.test(s) ? s : `${s}.`
}

/**
 * The step a failure points at (to open on the canvas): where the conversation was, else what
 * the check named.
 */
export function failureStep(failure: Failure, script: readonly JsonValue[]): string | null {
  if (failure.check?.endsWith("cursor") && !isNone(failure.actual)) return unquote(failure.actual)

  if (failure.check?.endsWith("cursor") && !isNone(failure.expected))
    return unquote(failure.expected)

  if (failure.check?.startsWith("visit_count.")) return failure.check.slice("visit_count.".length)

  if (failure.entryIndex !== null) {
    const expect = asObject(asObject(script[failure.entryIndex]).expect)

    if (typeof expect.cursor === "string" && expect.cursor) return expect.cursor
  }

  return null
}

/** One line of a test's conversation as the report shows it. */
export interface TranscriptLine {
  edges?: string[]
  kind: string
  text: string
  entryIndex: number | null
  /** Frame paths a `visits` line passed through (`nodes`). */
  nodes?: string[]
}

/** The report's transcript of a test, or null when the report has none. */
export function readTranscript(raw: JsonValue | undefined): TranscriptLine[] | null {
  if (!Array.isArray(raw)) return null

  return raw.flatMap((item) => {
    const o = asObject(item)
    const kind = typeof o.kind === "string" ? o.kind : "note"
    const text = typeof o.text === "string" ? o.text : ""
    const entry = typeof o.entry === "number" ? o.entry : o.entry_index
    const entryIndex = typeof entry === "number" ? entry : null
    const nodes = texts(o.nodes)

    if (!text && !kind) return []

    const line: TranscriptLine = { kind, text, entryIndex }

    if (nodes.length) line.nodes = nodes

    if (Array.isArray(o.edges)) line.edges = texts(o.edges)

    return [line]
  })
}

/**
 * A line of the engine's transcript in the author's words: what the customer did, the
 * steps by name, updates and checks as sentences. The simulator writes some lines for engineers
 * (`[button: yes]`, `instance_operation op-… SUCCEEDED`, `FAILED outcome: expected …`); none
 * of that reaches the page.
 */
export function plainLine(line: TranscriptLine, nameOf: NameOf = defaultName): string {
  const text = line.text.trim()

  switch (line.kind) {
    case "user": {
      const button = /^\[button: (.*)\]$/.exec(text)

      if (button) return `Customer taps ‘${humanize(defined(button[1], "button[1]"))}’`

      if (/^\[attachment: .*\]$/.test(text)) return "Customer sends a file"

      return `Customer says “${text}”`
    }

    case "visits": {
      const nodes = line.nodes ?? text.split(" → ").filter(Boolean)

      return nodes.length
        ? `Went through ${nodes.map((n) => `‘${nameOf(n)}’`).join(" → ")}`
        : "No step ran"
    }

    case "contact":
      return "The customer opens a chat"
    case "event": {
      const [source, , eventStatus] = text.split(/\s+/)
      const what = eventStatus ? `: ${humanize(eventStatus).toLowerCase()}` : ""

      return `Update from ${humanize(source || "a system")}${what}`
    }

    case "advance":
      return `Time passes: ${text}`
    case "fault":
      return `A system fails: ${humanize(text.split(/\s+/)[0] ?? "")}`
    case "crash":
      return "The worker restarts"
    case "expect":
    case "assert": {
      if (text === "ok") return line.kind === "assert" ? "Final check passed" : "Check passed"

      const failed = /^FAILED\s+(.*)$/s.exec(text)

      if (!failed) return text

      return defined(failed[1], "failed[1]")
        .split("; ")
        .map((part) => plainSentence(parseFailure(part), nameOf))
        .join(" ")
    }

    default:
      return text
  }
}

/**
 * The test's own script as a transcript: what the customer and the world do, and what is
 * checked.
 */
export function scriptTranscript(
  script: readonly JsonValue[],
  nameOf: NameOf = defaultName,
): TranscriptLine[] {
  return script.map((entry, i): TranscriptLine => {
    const kind = entryKind(entry)
    const o = asObject(entry)

    switch (kind) {
      case "user": {
        const user = o.user

        const said = typedText(user)

        if (said !== null) return { kind: "user", text: `Customer says “${said}”`, entryIndex: i }

        const button = asObject(user).button

        if (button !== undefined)
          return {
            kind: "user",
            text: `Customer taps ‘${humanize(scalar(button))}’`,
            entryIndex: i,
          }

        return { kind: "user", text: "Customer sends a file", entryIndex: i }
      }

      case "expect":
        return { kind: "expect", text: describeExpect(asObject(o.expect), nameOf), entryIndex: i }
      case "advance":
        return {
          kind: "advance",
          text: `Time passes: ${typeof o.advance === "number" ? `${o.advance}s` : scalar(o.advance)}`,
          entryIndex: i,
        }
      case "event": {
        const event = asObject(o.event)
        const what =
          typeof event.status === "string" ? `: ${humanize(event.status).toLowerCase()}` : ""

        return {
          kind: "event",
          text: `Update from ${humanize(scalar(event.source) || "a system")}${what}`,
          entryIndex: i,
        }
      }

      case "fault":
        return {
          kind: "fault",
          text: `A system fails: ${humanize(scalar(asObject(o.fault).tool))}`,
          entryIndex: i,
        }
      case "contact":
        return { kind: "contact", text: "The customer switches chat", entryIndex: i }
      case "crash":
        return { kind: "crash", text: "The worker restarts", entryIndex: i }
      case null:
        return { kind: "note", text: "An entry the builder cannot show", entryIndex: i }
      default:
        return unreachable(kind)
    }
  })
}

function describeExpect(expect: Record<string, JsonValue>, nameOf: NameOf): string {
  const parts: string[] = []

  if (typeof expect.status === "string")
    parts.push(lookup(STATUS_WORDS, expect.status) ?? humanize(expect.status).toLowerCase())

  if (typeof expect.cursor === "string") parts.push(`at ‘${nameOf(expect.cursor)}’`)

  const says = texts(expect.says)
  const never = texts(expect.never_says)

  if (says.length) parts.push(`saying “${says.join("”, “")}”`)

  if (never.length) parts.push(`never saying “${never.join("”, “")}”`)

  if (expect.ctx && typeof expect.ctx === "object") parts.push("with the saved values set")

  return parts.length ? `Bot should be ${parts.join(", ")}` : "Bot check (nothing checked yet)"
}
