import { edgeRefFromId, humanize, nodeName } from "@/entities/flow"
import type {
  Diagnosis,
  DiagnosisBlame,
  DiagnosisRoute,
  DiagnosisSummary,
} from "@/shared/api/builder/diagnosis"
import { defined } from "@/shared/lib/defined"

import { checkLabel, entryLabel, isKeyOf, isNoReply } from "./words"

export { readDiagnosis, readDiagnosisSummary } from "./read"
export { deriveDiagnosis, type DiagnosisContext } from "./derive"
export { applyExpectation, removeExpectation } from "./expectation"
export {
  BLAME_LABELS,
  CATEGORY_LABELS,
  FIX_LABELS,
  ENTRY_LABELS,
  blameLabel,
  categoryLabel,
  fixLabel,
  entryLabel,
  checkLabel,
  isNoReply,
} from "./words"

/** One edge of a diagnosis route, and how the run went along it. */
export interface RouteItem {
  edge: string
  from: string
  to: string
  label: string
  state: "ok" | "diverged" | "planned-not-taken" | "taken-off-plan"
}

interface RouteTimelineInput {
  route?: DiagnosisRoute | null
  planned?: readonly string[]
  taken?: readonly string[]
}

/** After a mismatch, show both the missed plan and the observed route, in route order. */
export function routeTimeline({ route = null, planned, taken }: RouteTimelineInput): {
  items: RouteItem[]
  divergedAt: number | null
} {
  const plan = route?.planned ?? planned ?? []
  const actual = route?.taken ?? taken ?? []
  const hasPlan = route !== null || planned !== undefined
  let prefix = 0

  while (prefix < plan.length && prefix < actual.length && plan[prefix] === actual[prefix]) prefix++

  const divergedAt =
    hasPlan && (prefix < plan.length || prefix < actual.length)
      ? (route?.diverged_at ?? prefix)
      : null
  const items: RouteItem[] = []
  const add = (edge: string, state: RouteItem["state"]) => {
    const parts = edgeRefFromId(edge)

    items.push({
      edge,
      from: parts?.source ?? "",
      to: parts?.target ?? "",
      label: parts ? humanize(parts.label) : edge,
      state,
    })
  }

  for (let i = 0; i < Math.max(plan.length, actual.length); i++) {
    const expected = plan[i]
    const observed = actual[i]

    if (expected === observed && expected !== undefined) add(expected, "ok")
    else {
      if (expected !== undefined)
        add(expected, i === divergedAt && observed !== undefined ? "diverged" : "planned-not-taken")

      if (observed !== undefined) add(observed, hasPlan ? "taken-off-plan" : "ok")
    }
  }

  return { items, divergedAt }
}

/** The diagnoses present, kept when they match the blame and category filter. */
export function filterDiagnoses(
  diagnoses: readonly (Diagnosis | null | undefined)[],
  filter: { blame?: string; category?: string } = {},
): Diagnosis[] {
  return diagnoses.filter(
    (diagnosis): diagnosis is Diagnosis =>
      !!diagnosis &&
      (!filter.blame || diagnosis.blame === filter.blame) &&
      (!filter.category || diagnosis.category === filter.category),
  )
}

const SUMMARY_WORDS = {
  WORKFLOW: "workflow changes",
  TEST: "test changes",
  TEST_DATA: "test data",
  ENVIRONMENT: "setup",
  ENGINE: "an engine fix",
} satisfies Record<DiagnosisBlame, string>

/** Counts by blame and category (the engine's own when it sent them) and a sentence of them. */
export function summarizeDiagnoses(
  diagnoses: readonly (Diagnosis | null | undefined)[],
  engineSummary?: DiagnosisSummary | null,
): DiagnosisSummary & { sentence: string } {
  const local: DiagnosisSummary = { by_blame: {}, by_category: {}, total: 0 }

  for (const diagnosis of filterDiagnoses(diagnoses)) {
    local.total++
    local.by_blame[diagnosis.blame] = (local.by_blame[diagnosis.blame] ?? 0) + 1
    local.by_category = {
      ...local.by_category,
      [diagnosis.category]:
        (Object.hasOwn(local.by_category, diagnosis.category)
          ? defined(local.by_category[diagnosis.category], "local.by_category[diagnosis.category]")
          : 0) + 1,
    }
  }

  const summary = engineSummary ?? local
  const keys = [
    ...Object.keys(SUMMARY_WORDS),
    ...Object.keys(summary.by_blame).filter((key) => !Object.hasOwn(SUMMARY_WORDS, key)),
  ]
  const parts = keys.flatMap((key) => {
    const count = summary.by_blame[key] ?? 0

    return count
      ? [
          `${count} ${count === 1 ? "needs" : "need"} ${isKeyOf(SUMMARY_WORDS, key) ? SUMMARY_WORDS[key] : "attention"}`,
        ]
      : []
  })

  return { ...summary, sentence: summarySentence(parts, summary.total) }
}

/** The summary's sentence: what needs whom, else how many need attention, else none. */
function summarySentence(parts: readonly string[], total: number): string {
  if (parts.length) return parts.join(", ")

  return total ? `${total} need attention` : "No problems need attention."
}

/** A report's summary, marked incomplete when the run failed without a single diagnosis. */
export function summarizeReport(
  report: {
    scenarios: readonly { diagnosis?: Diagnosis | null }[]
    findings?: readonly { items: readonly { diagnosis?: Diagnosis | null }[] }[]
    diagnosisSummary?: DiagnosisSummary | null
    status?: string
    error?: string | null
  } | null,
  runStatus?: string,
): ReturnType<typeof summarizeDiagnoses> & { incomplete: boolean } {
  const summary = summarizeDiagnoses(
    [
      ...(report?.scenarios ?? []).map((scenario) => scenario.diagnosis),
      ...(report?.findings ?? []).flatMap((group) =>
        group.items.map((finding) => finding.diagnosis),
      ),
    ],
    report?.diagnosisSummary,
  )
  const incomplete =
    summary.total === 0 &&
    ([runStatus, report?.status].some((status) => status === "ERROR" || status === "FAILED") ||
      !!report?.error)

  return {
    ...summary,
    incomplete,
    sentence: incomplete
      ? `The check could not finish${report?.error ? `: ${report.error}` : ". Run the tests again to get a complete report."}`
      : summary.sentence,
  }
}

/** A diagnosis as plain text for the clipboard (a bug report or the copied details). */
export function copyDiagnosisDetails(diagnosis: Diagnosis): string {
  const lines = [diagnosis.headline, diagnosis.why]
  const step = diagnosis.step

  if (step?.index !== null && step?.index !== undefined)
    lines.push(`Entry ${step.index + 1}: ${entryLabel(step.entry_kind)}`)

  if (step?.node_label || step?.node)
    lines.push(`Card: ${step.node_label || nodeName(defined(step.node, "step.node"))}`)

  if (step?.location)
    lines.push(
      `${step.location.file}${step.location.line !== null ? `:${step.location.line}` : ""}`,
    )

  for (const check of diagnosis.evidence.checks)
    lines.push(
      `${checkLabel(check.check)}: expected ${JSON.stringify(check.expected)}, got ${isNoReply(check.check, check.actual) ? "No reply" : JSON.stringify(check.actual)}`,
    )

  if (diagnosis.evidence.detail) lines.push(diagnosis.evidence.detail)

  lines.push(...diagnosis.evidence.transcript_tail)

  return lines.join("\n")
}
