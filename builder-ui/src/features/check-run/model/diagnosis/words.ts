import { humanize } from "@/entities/flow"
import type { Category, DiagnosisBlame, FixAction } from "@/shared/api/builder/diagnosis"
import { isKeyOf } from "@/shared/lib/guards"
import type { JsonValue } from "@/shared/lib/json"

const CHECK_LABELS = {
  says: "Reply contains",
  never_says: "Reply never contains",
  cursor: "Current card",
  status: "Run status",
  last_edge: "Last route taken",
  ctx: "Saved value",
  tool_calls: "Tool calls",
  outcome: "Outcome",
  outcomes: "Outcome",
  visited: "Visited cards",
  visit_count: "Visit count",
  created: "Created records",
  reply: "Reply",
} as const

export { isKeyOf } from "@/shared/lib/guards"

/** A check's name in the author's words (`ctx.x` → "Saved value x"). */
export function checkLabel(kind: string): string {
  const key = kind.trim().toLowerCase()

  if (key.startsWith("ctx.")) return `Saved value ${kind.trim().slice(4)}`

  return isKeyOf(CHECK_LABELS, key) ? CHECK_LABELS[key] : humanize(kind)
}

/** Whether a reply check's actual value means the bot said nothing. */
export function isNoReply(kind: string, actual: JsonValue): boolean {
  if (!["says", "never_says", "reply"].includes(kind.trim().toLowerCase())) return false

  return (
    actual === null ||
    (Array.isArray(actual) && actual.length === 0) ||
    (typeof actual === "string" &&
      (!actual.trim() ||
        /^(?:\[\s*\]|replies\s+(?:\[\s*\]|none)|no repl(?:y|ies))\.?$/i.test(actual.trim())))
  )
}

/** Who has to act, in the author's words. */
export const BLAME_LABELS: Record<DiagnosisBlame, string> = {
  WORKFLOW: "Workflow needs a change",
  TEST: "Test needs a change",
  TEST_DATA: "Test data",
  ENVIRONMENT: "Setup",
  ENGINE: "Engine bug",
}

/** What went wrong, per diagnosis category, in the author's words. */
export const CATEGORY_LABELS = {
  EXPECTATION_MISMATCH: "The result did not match the test",
  ROUTE_DIVERGED: "The conversation took a different way",
  ROUTE_STOPPED: "The conversation stopped early",
  ACTION_REFUSED: "An action was refused",
  UNHANDLED_TOOL_ERROR: "A system failure has no way forward",
  WAIT_NEVER_ENDS: "A wait has no ending",
  LOOP_LIMIT: "Too many repeats",
  DUPLICATE_WRITE: "An action ran more than once",
  NO_OUTCOME: "No ending was recorded",
  UNEXPECTED_END: "The conversation ended unexpectedly",
  HARNESS_ERROR: "The test could not run correctly",
  DATA_UNSATISFIABLE: "The test data cannot reach this route",
  DATA_CHANGES_MID_RUN: "The route needs different data on a later read",
  NO_DRIVER: "The test cannot drive this route",
  CONTRADICTORY_CONDITIONS: "The route needs conflicting data",
  NEEDS_MODEL: "The test needs the model",
  STALE_TEST: "The test is out of date",
  INVALID_TEST_DATA: "The saved test data is not valid",
} as const satisfies Record<Category, string>

/** Each next action's button words. */
export const FIX_LABELS: Record<FixAction, string> = {
  EDIT_WORKFLOW: "Edit workflow",
  EDIT_TEST: "Edit test",
  UPDATE_EXPECTATION: "Use the actual result",
  EDIT_TEST_DATA: "Edit test data",
  CREATE_TEST_DATA: "Create test data",
  CONFIGURE: "Check setup",
  RERUN: "Run again",
  REPORT_BUG: "Report an engine bug",
}

/** Each kind of test script entry, in the author's words. */
export const ENTRY_LABELS = {
  user: "Customer message",
  expect: "Check",
  assert: "Final checks",
  advance: "Time passing",
  event: "System update",
  fault: "System failure",
  contact: "Customer details",
  crash: "Worker restart",
  reply: "Bot reply",
  visits: "Cards visited",
  note: "Note",
} as const

/** A blame in words; an unknown one reads "Needs attention". */
export function blameLabel(blame: string): string {
  return isKeyOf(BLAME_LABELS, blame) ? BLAME_LABELS[blame] : "Needs attention"
}

/** A category in words; an unknown one reads "Something needs attention". */
export function categoryLabel(category: string): string {
  return isKeyOf(CATEGORY_LABELS, category)
    ? CATEGORY_LABELS[category]
    : "Something needs attention"
}

/** A next action's words; an unknown one reads "Review details". */
export function fixLabel(action: string): string {
  return isKeyOf(FIX_LABELS, action) ? FIX_LABELS[action] : "Review details"
}

/** A script entry kind in words; an unknown or missing one reads "Test action". */
export function entryLabel(kind: string | null): string {
  return kind && isKeyOf(ENTRY_LABELS, kind) ? ENTRY_LABELS[kind] : "Test action"
}
