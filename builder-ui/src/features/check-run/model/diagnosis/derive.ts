import {
  edgeRefFromId,
  rootCanvasNode,
  nodeName,
  humanize,
  specNodeNames,
  hasNode,
  specNodes,
} from "@/entities/flow"
import type {
  Diagnosis,
  DiagnosisBlame,
  DiagnosisOutcome,
  Fix,
} from "@/shared/api/builder/diagnosis"
import type { CoveragePath } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

import { parseFailure } from "../failure"
import type { FindingKind } from "../plain-report"
import {
  fallbackFix,
  index,
  readDiagnosis,
  readRoute,
  record,
  strings,
  text,
  type KnownCategory,
} from "./read"
import { isKeyOf } from "./words"

/** What a report knows beyond the item itself: its kind, the run's error, the plan and names. */
export interface DiagnosisContext {
  kind?: "scenario" | "finding" | "suggestion"
  error?: unknown
  planned?: readonly string[]
  spec?: JsonObject
  paths?: readonly CoveragePath[]
  nameOf?: (node: string) => string
}

const FINDING_CATEGORY = {
  UNDRIVABLE_PATH: "NO_DRIVER",
  SCENARIO_ERROR: "HARNESS_ERROR",
  UNHANDLED_TOOL_ERROR: "UNHANDLED_TOOL_ERROR",
  WAIT_NEVER_ENDS: "WAIT_NEVER_ENDS",
  LOOP_LIMIT: "LOOP_LIMIT",
  DUPLICATE_WRITE: "DUPLICATE_WRITE",
  NO_OUTCOME: "NO_OUTCOME",
  UNEXPECTED_END: "UNEXPECTED_END",
} satisfies Record<FindingKind, KnownCategory>
const LEGACY_REASONS: [RegExp, KnownCategory][] = [
  [/invalid.*(?:fixture|test data)|(?:fixture|test data).*invalid/i, "INVALID_TEST_DATA"],
  [/contradict|conflicting conditions/i, "CONTRADICTORY_CONDITIONS"],
  [/unsatisfiable|cannot satisfy|no fixture|no test data/i, "DATA_UNSATISFIABLE"],
  [/data changed.*(?:run|running)|data changes mid/i, "DATA_CHANGES_MID_RUN"],
  [/unhandled.*(?:tool|system)/i, "UNHANDLED_TOOL_ERROR"],
  [/route diverged|different route/i, "ROUTE_DIVERGED"],
  [/route stopped|stopped early/i, "ROUTE_STOPPED"],
  [/action.*refused/i, "ACTION_REFUSED"],
  [/wait.*never (?:ends|finishes)/i, "WAIT_NEVER_ENDS"],
  [/loop limit|too many repeats/i, "LOOP_LIMIT"],
  [/duplicate write|action.*more than once/i, "DUPLICATE_WRITE"],
  [/no outcome|no ending/i, "NO_OUTCOME"],
  [/unexpected end/i, "UNEXPECTED_END"],
  [/stale test|revision changed|out of date/i, "STALE_TEST"],
  [/model|GOOGLE_API_KEY/i, "NEEDS_MODEL"],
]

/** A failure's value without the quotes around it. */
const clean = (v: string | null) => (v ?? "").replace(/^[‘“'"]|[’”'"]$/g, "")

/**
 * A report item's diagnosis: the engine's own when it sent one, else one derived from the item's
 * failures and status (raw evidence kept, a review offered); null when nothing went wrong.
 */
export function deriveDiagnosis(value: unknown, context: DiagnosisContext = {}): Diagnosis | null {
  const r = record(value)
  const engine = readDiagnosis(r.diagnosis)

  if (engine) return engine

  if (r.status === "PASSED") return null

  const kind =
    context.kind ??
    (typeof r.kind === "string" && typeof r.message === "string" ? "finding" : "scenario")
  const failures = strings(r.failures)
  const raw =
    text(r.failure) ??
    failures[0] ??
    text(r.message) ??
    text(r.reason) ??
    text(r.error) ??
    text(context.error)
  const blocked = r.model_blocked === true || r.needs_model === true
  const failed = ["FAILED", "ERROR", "UNDRIVABLE", "SKIPPED", "DEFERRED"].includes(
    typeof r.status === "string" ? r.status : "",
  )

  if (!failed && !raw && !blocked && kind !== "finding") return null

  const parsed = failures.map(parseFailure)

  if (!parsed.length && raw) parsed.push(parseFailure(raw))

  const mismatch = parsed.find((failure) => failure.check)
  const reason = LEGACY_REASONS.find(([pattern]) => pattern.test(raw ?? ""))
  let category: KnownCategory

  if (r.status === "ERROR" || text(r.error)) category = "HARNESS_ERROR"
  else if (reason && (r.status === "UNDRIVABLE" || r.kind === "UNDRIVABLE_PATH"))
    category = reason[1]
  else if (blocked) category = "NEEDS_MODEL"
  else if (kind === "finding" && typeof r.kind === "string" && isKeyOf(FINDING_CATEGORY, r.kind))
    category = FINDING_CATEGORY[r.kind]
  else if (reason) category = reason[1]
  else if (r.status === "UNDRIVABLE") category = "NO_DRIVER"
  else if (mismatch) category = "EXPECTATION_MISMATCH"
  else category = "STALE_TEST"

  const blame = blameOf(category, blocked)
  const entry = index(r.failure_entry) ?? parsed[0]?.entryIndex ?? null
  const generated = record(r.generated ?? record(r.scenario).generated)
  const path = context.paths?.find((p) => p.id === (r.path_id ?? generated.path_id))
  const planned =
    context.planned ??
    path?.steps.map((s) => s.edge.id) ??
    (Array.isArray(generated.edges) ? strings(generated.edges) : undefined)
  const names = context.spec ? specNodeNames(context.spec) : new Map<string, string>()
  const nameOf = context.nameOf ?? ((id: string) => names.get(id) ?? nodeName(id))
  const tool = /\b[a-z][a-z_]+\.[a-z][\w.]+/.exec(raw ?? "")?.[0]
  const toolNode = tool
    ? (context.spec ? specNodes(context.spec) : []).find(({ stored }) =>
        JSON.stringify(stored).includes(`"${tool}"`),
      )?.id
    : undefined
  const reasonNode = /(?:^|:\s*)([a-z][\w/]*) needs\b/.exec(raw ?? "")?.[1]
  const node =
    reasonNode ??
    path?.steps.find((s) => s.tool && raw?.includes(s.tool))?.edge.source ??
    toolNode ??
    (blocked ? path?.steps.find((s) => s.driver === "MODEL")?.edge.source : null) ??
    text(r.failure_node) ??
    text(r.failure_node_id) ??
    text(r.node)
  const card = node ? `card ‘${nameOf(node)}’` : "this route"
  const routeAt = planned?.findIndex((edge) => edgeRefFromId(edge)?.source === node) ?? -1
  const edge = routeAt >= 0 ? defined(planned, "planned")[routeAt] : undefined
  const parsedEdge = edge ? edgeRefFromId(edge) : null
  const edgeWords = parsedEdge
    ? `from ‘${nameOf(parsedEdge.source)}’ to ‘${nameOf(parsedEdge.target)}’${parsedEdge.label ? ` (${humanize(parsedEdge.label)})` : ""}`
    : `at ${card}`
  const fix = fallbackFix(blame)

  fix.target = {}

  if (node) fix.target.node = node

  if (entry !== null) fix.target.entry_index = entry

  if (mismatch?.check) fix.target.check = mismatch.check

  const plainRaw = tool
    ? raw?.replaceAll(
        tool,
        toolNode ? card : humanize(defined(tool.split(".").pop(), 'tool.split(".").pop()')),
      )
    : raw
  let headline = plainRaw ?? `The test was not run${node ? ` at ${card}` : ""}.`
  let why = plainRaw ?? "No failure message was recorded."
  const fixes: [Fix, ...Fix[]] = [fix]
  const instructions: Record<KnownCategory, string> = {
    EXPECTATION_MISMATCH: `Compare the expected and actual values ${edgeWords} and edit the failing check.`,
    ROUTE_DIVERGED: `Check the guards and selected exit ${edgeWords} against the planned route.`,
    ROUTE_STOPPED: `Connect the exit ${edgeWords} to the next card on the planned route.`,
    ACTION_REFUSED: `Check the action inputs and refusal handling ${edgeWords}.`,
    UNHANDLED_TOOL_ERROR: `Add a system-failure exit ${edgeWords} so the conversation can continue after the recorded error.`,
    WAIT_NEVER_ENDS: `Add a timeout or system-update exit ${edgeWords} so the wait can finish.`,
    LOOP_LIMIT: `Change the repeat condition ${edgeWords} so the conversation can leave the loop.`,
    DUPLICATE_WRITE: `Prevent the action ${edgeWords} from writing again when the same update is repeated.`,
    NO_OUTCOME: `Set an ending on the final card ${edgeWords}.`,
    UNEXPECTED_END: `Check the ending and outgoing connections ${edgeWords}; the test expected the conversation to continue.`,
    HARNESS_ERROR: `Include the runner error “${raw ?? "no error message was recorded"}” in the bug report.`,
    DATA_UNSATISFIABLE: `Create customer data satisfying the recorded conditions ${edgeWords}.`,
    DATA_CHANGES_MID_RUN: `Keep the customer values used by the guards ${edgeWords} consistent throughout the test.`,
    NO_DRIVER: `Write the missing test action ${edgeWords} by hand.`,
    CONTRADICTORY_CONDITIONS: `Change the conflicting guard conditions ${edgeWords}.`,
    NEEDS_MODEL: `Configure the model used by the decision ${edgeWords}.`,
    STALE_TEST: `Update this test to match the current cards and exits ${edgeWords}.`,
    INVALID_TEST_DATA: `Correct the saved customer values ${edgeWords}: ${plainRaw ?? "the saved data did not pass validation"}.`,
  }

  fix.detail = instructions[category]

  if (category === "EXPECTATION_MISMATCH" && mismatch) {
    const expected = clean(mismatch.expected),
      actual = clean(mismatch.actual)
    const absent = /^(none|null|ended|finished)$/i.test(actual) || !actual

    headline =
      mismatch.check === "cursor"
        ? `Expected the conversation at ‘${nameOf(expected)}’; ${absent ? "it was not at any card" : `it was at ‘${nameOf(actual)}’`}.`
        : `Expected ${humanize(defined(mismatch.check, "mismatch.check"))} ${humanize(expected)}; got ${humanize(actual) || "no value"}.`
    why =
      mismatch.check === "cursor" &&
      context.spec &&
      !hasNode(context.spec, rootCanvasNode(expected, context.spec))
        ? `The test names ‘${nameOf(expected)}’, which is not a card in this workflow.`
        : "The recorded result differs from the value this test checks."
    fix.detail = `Change the ${humanize(defined(mismatch.check, "mismatch.check"))} check${entry !== null ? ` at entry ${entry + 1}` : " in the final checks"}: expected ‘${nameOf(expected)}’, recorded ${absent ? "no current card" : `‘${nameOf(actual)}’`}.`

    if (
      mismatch.check === "cursor" &&
      context.spec &&
      hasNode(context.spec, rootCanvasNode(expected, context.spec))
    )
      fixes.unshift({
        action: "EDIT_WORKFLOW",
        title: "Show the expected card on canvas",
        detail: `Check how the conversation reaches card ‘${nameOf(expected)}’ and correct its incoming route.`,
        target: { node: expected },
      })
  } else if (category === "CONTRADICTORY_CONDITIONS") {
    headline = `Conflicting conditions ${toolNode || node ? `at ${card}` : "on this route"} cannot both be met.`
    why = `This route requires incompatible ${/count\/amount/i.test(raw ?? "") ? "count and amount" : "data"} conditions.`
    fix.title = "Edit the conflicting conditions"
    fix.detail = `Change the ${/count\/amount/i.test(raw ?? "") ? "count and amount" : "guard"} conditions ${edgeWords} so the same customer data can satisfy them.`
  } else if (category === "NO_DRIVER") {
    headline = `The test cannot supply the action ${edgeWords}.`
    why = reasonNode
      ? `Reaching ${card} requires more counter events than this planned route produces.`
      : `No automatic test action is available for the route ${edgeWords}.`
    fix.title = "Write this part of the test by hand"
    fix.detail = `Write the actions ${edgeWords} by hand${reasonNode ? ", including the earlier events needed by its counter condition" : ""}, then run the edited test.`

    if (edge) fix.target.edge = edge
  } else if (category === "DATA_UNSATISFIABLE") {
    headline = `The selected customer cannot satisfy the conditions ${edgeWords}.`
    fix.action = "CREATE_TEST_DATA"
    fix.title = "Create a customer for this route"
    fix.detail = `Create test customer data that satisfies the conditions ${edgeWords}. Required data: ${plainRaw ?? "the recorded route constraints"}.`
  } else if (category === "NEEDS_MODEL") {
    headline = `The model decision ${edgeWords} cannot run without model setup.`
    why = "The test runner has no model configured for this decision."
    fix.target.setting = "GOOGLE_API_KEY"
    fix.detail = `Configure the model on the engine before running the decision ${edgeWords}.`
  }

  const route =
    readRoute(r.route) ??
    (planned
      ? {
          planned: [...planned],
          taken: strings(r.edges_taken),
          diverged_at: routeAt >= 0 ? routeAt : null,
        }
      : null)
  const transcript = Array.isArray(r.transcript) ? r.transcript : []

  return {
    outcome: outcomeOf({ kind, r, blocked }),
    category,
    blame,
    headline,
    why,
    step:
      entry !== null || node
        ? {
            index: entry,
            node,
            node_label: null,
            entry_kind:
              entry !== null
                ? text(record(transcript.find((line) => record(line).entry === entry)).kind)
                : null,
            expected_edge: null,
            taken_edge: null,
            location: null,
          }
        : null,
    route,
    evidence: {
      checks: parsed.flatMap((failure) =>
        failure.check
          ? [{ check: failure.check, expected: failure.expected, actual: failure.actual }]
          : [],
      ),
      transcript_tail: transcript
        .flatMap((line) => {
          const said = text(record(line).text)

          return said === null ? [] : [said]
        })
        .slice(-5),
      tool: text(r.tool),
      tool_error: text(r.tool_error),
      detail:
        [...new Set([raw, ...failures].filter((v): v is string => !!v))].join("\n") ||
        text(context.error),
    },
    fixes,
  }
}

/** Who has to act on a category: setup, the engine, the test data, the test or the workflow. */
function blameOf(category: KnownCategory, blocked: boolean): DiagnosisBlame {
  if (category === "HARNESS_ERROR") return blocked ? "ENVIRONMENT" : "ENGINE"

  if (category === "NEEDS_MODEL") return "ENVIRONMENT"

  if (["DATA_UNSATISFIABLE", "DATA_CHANGES_MID_RUN", "INVALID_TEST_DATA"].includes(category))
    return "TEST_DATA"

  if (["EXPECTATION_MISMATCH", "NO_DRIVER", "STALE_TEST"].includes(category)) return "TEST"

  return "WORKFLOW"
}

interface OutcomeOfInput {
  kind: NonNullable<DiagnosisContext["kind"]>
  r: Record<string, unknown>
  blocked: boolean
}

/** How an old report's item ended, read from its kind and status. */
function outcomeOf({ kind, r, blocked }: OutcomeOfInput): DiagnosisOutcome {
  if (kind === "finding") return "FINDING"

  if (r.status === "ERROR" || text(r.error)) return "ERROR"

  if (r.status === "UNDRIVABLE") return "UNDRIVABLE"

  if (blocked || r.status === "SKIPPED" || r.status === "DEFERRED") return "SKIPPED"

  return "FAILED"
}
