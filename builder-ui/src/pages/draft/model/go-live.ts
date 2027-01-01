/**
 * The "Go live" checklist in plain words: works in tests, no
 * problems, what changes. The server still decides at publish time (it may know a
 * passed run this page has not seen); the checklist says what the page saw, never "allowed".
 * Pure: facts in, sentences out.
 */

import { cardsSaying, SECTION_WORDS, nodeNameIn } from "@/entities/flow"
import type { DiffCounts, GraphDiff } from "@/entities/flow"
import { readReport } from "@/features/check-run"
import type { CheckRun } from "@/shared/api/builder/dto"
import { lookup } from "@/shared/lib/guards"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

/** How a checklist line stands: done, still to do, or being checked. */
export type ItemState = "ok" | "todo" | "checking"

/** One line of the "Go live" checklist, with what the author can do about it. */
export interface ChecklistItem {
  state: ItemState
  text: string
  /** What the author can do about it here. */
  action: "run-tests" | "see-results" | "save-a-test" | null
}

interface TestsItemInput {
  saved: readonly JsonValue[]
  run: CheckRun | null | undefined
  revision: number
}

/** "Works in tests": tests exist and a run of exactly this revision passed. */
export function testsItem({ saved, run, revision }: TestsItemInput): ChecklistItem {
  const tests = saved.length

  if (tests === 0)
    return {
      state: "todo",
      text: "No tests yet. Try the workflow in a test chat, then press “Save as test”.",
      action: "save-a-test",
    }

  const plural = tests === 1 ? "test" : "tests"

  if (!run || run.draft_revision !== revision)
    return {
      state: "todo",
      text: `${tests} ${plural} saved, not run on your latest changes yet.`,
      action: "run-tests",
    }

  if (run.status === "PENDING" || run.status === "RUNNING")
    return { state: "checking", text: `Running ${tests} ${plural}…`, action: null }

  const report = readReport(run.report)

  if (run.status === "PASSED") {
    const passed = new Set(report?.scenarios.flatMap((s) => (s.status === "PASSED" ? [s.id] : [])))
    const everySavedPassed = saved.every((s) => {
      const id = asObject(s).id

      return typeof id === "string" && passed.has(id)
    })

    if (run.kind !== "GATE" || !everySavedPassed)
      return {
        state: "todo",
        text: "Run the full test suite to check every saved test.",
        action: "run-tests",
      }

    return { state: "ok", text: `Works in tests: ${tests} ${plural} pass.`, action: null }
  }

  const failed = report ? report.scenarios.filter((s) => s.status !== "PASSED").length : 0

  return {
    state: "todo",
    text:
      run.status === "ERROR"
        ? "The tests could not run."
        : `${failed || "Some"} of ${tests} ${plural} did not pass.`,
    action: "see-results",
  }
}

/** "No problems": the draft validates with no errors. */
export function problemsItem(errors: number | null): ChecklistItem {
  if (errors === null) return { state: "checking", text: "Looking for problems…", action: null }

  return errors === 0
    ? { state: "ok", text: "No problems found.", action: null }
    : {
        state: "todo",
        text: `${errors} problem${errors === 1 ? "" : "s"} to fix first.`,
        action: null,
      }
}

interface ChangesTextInput {
  counts: DiffCounts | null
  otherChanges: boolean
  named?: readonly string[]
}

/**
 * "What changes", against the live (or latest) version; null counts: a first version. `named`
 * (from `namedChanges`) replaces the vague "settings or messages changed" when given.
 */
export function changesText({ counts, otherChanges, named = [] }: ChangesTextInput): string {
  if (!counts) return "This is the first version."

  const parts: string[] = []

  if (counts.changed) parts.push(`${counts.changed} card${counts.changed === 1 ? "" : "s"} changed`)

  if (counts.added) parts.push(`${counts.added} added`)

  if (counts.removed) parts.push(`${counts.removed} removed`)

  const others = othersText(named, otherChanges)

  if (parts.length === 0) {
    if (!others) return "No changes."

    return `${others.charAt(0).toUpperCase()}${others.slice(1)}.`
  }

  if (!others) return `${parts.join(", ")}.`

  // Named changes read as one sentence after the card counts; the vague words are kept as is.
  const tail = named.length > 0 ? others.charAt(0).toLowerCase() + others.slice(1) : others

  return `${parts.join(", ")}; ${tail}.`
}

/** The changes besides cards: the named ones, else the vague words when something changed. */
function othersText(named: readonly string[], otherChanges: boolean): string {
  if (named.length > 0) return named.join("; ")

  return otherChanges ? "settings or messages changed" : ""
}

interface NamedChangesInput {
  diff: GraphDiff
  after: JsonObject
  limit?: number
}

/**
 * The changes besides added, removed and changed cards, named: "The
 * message in ‘Tell ticket number’ changed", "How customers start it changed". At most `limit`.
 */
export function namedChanges({ diff, after, limit = 3 }: NamedChangesInput): string[] {
  const out: string[] = []

  for (const section of diff.sections) {
    if (section.section === "graph" && section.fields.every((f) => f.path === "version")) continue

    if (section.section === "responses") {
      const keys = [
        ...new Set(
          section.fields.flatMap((f) => {
            const key = f.path.split(/[.[]/)[0] ?? ""

            return key ? [key] : []
          }),
        ),
      ]

      for (const key of keys) {
        const cards = cardsSaying(after, key)

        out.push(
          cards.length > 0
            ? `The message in ${cards.map((id) => `‘${nodeNameIn(after, id)}’`).join(", ")} changed`
            : "A message changed",
        )
      }

      continue
    }

    if (section.section === "entry") out.push("Where it starts changed")
    else out.push(lookup(SECTION_WORDS, section.section) ?? "A setting changed")
  }

  const unique = [...new Set(out)]

  return unique.length > limit
    ? [...unique.slice(0, limit), `and ${unique.length - limit} more`]
    : unique
}

/** Who gets the new version, for the confirmation of a root workflow. */
export function audienceText(phrase: string | null): string {
  return phrase
    ? `Customers who say things like “${phrase}” in a new conversation will get this version.`
    : "Customers who start this workflow in a new conversation will get this version."
}
