/**
 * "What happened" in words: a visit's status, a conversation's state
 * and what a system call did, as the drawer beside a test chat says them. Pure.
 */
import { humanize, outcomeLabel } from "@/entities/flow"
import type { PreviewTraversal } from "@/shared/api/builder/dto"
import { lookup } from "@/shared/lib/guards"

type Visit = PreviewTraversal["visits"][number]

/** The visit statuses the engine reports today; any other is shown in words. */
type KnownVisitStatus = "COMPLETED" | "YIELDED" | "WAITING" | "FAILED" | "ENTERED" | "CANCELLED"

const VISIT_WORDS = {
  COMPLETED: "done",
  YIELDED: "asked the customer",
  WAITING: "waiting",
  FAILED: "failed",
  ENTERED: "went in",
  CANCELLED: "cancelled",
} satisfies Record<KnownVisitStatus, string>

export function visitWords(status: string): string {
  return lookup(VISIT_WORDS, status) ?? humanize(status).toLowerCase()
}

/** The conversation statuses the engine reports today; any other is shown in words. */
type KnownTraversalStatus =
  | "AWAITING_INPUT"
  | "WAITING_EVENT"
  | "WAITING_TIMER"
  | "WAITING_HUMAN"
  | "RUNNING"
  | "COMPLETED"
  | "FAILED"
  | "CANCELLED"

const TRAVERSAL_WORDS = {
  AWAITING_INPUT: "Waiting for the customer",
  WAITING_EVENT: "Waiting for a system update",
  WAITING_TIMER: "Waiting for time to pass",
  WAITING_HUMAN: "With a person from the team",
  RUNNING: "Working",
  COMPLETED: "Finished",
  FAILED: "Stopped: something went wrong",
  CANCELLED: "Cancelled",
} satisfies Record<KnownTraversalStatus, string>

interface TraversalWordsInput {
  status: string
  outcome: string | null
}

/** A conversation's state in words (the ending is added for a finished one). */
export function traversalWords({ status, outcome }: TraversalWordsInput): string {
  const words = lookup(TRAVERSAL_WORDS, status) ?? humanize(status)

  return status === "COMPLETED" && outcome ? `${words}: ${outcomeLabel(outcome)}` : words
}

interface CallWordsInput {
  call: PreviewTraversal["tool_calls"][number]
  report: Pick<PreviewTraversal, "visits">
  label: (code: string) => string
}

/**
 * What a system call did, in words: done; turned down for a business reason (the
 * reason's label, which the workflow expects and routes on, so it is not a failure); or failed.
 */
export function callWords({ call, report, label }: CallWordsInput): string {
  if (call.status === "CONFIRMED" || call.status === "OK") return "done"

  const exit = report.visits.toReversed().find((v) => v.node_id === call.node_id)?.edge_label ?? ""

  if (exit.startsWith("business_error."))
    return `answered: ${label(exit.slice("business_error.".length))}`

  const outcome =
    call.outcome && call.outcome !== call.status ? `: ${humanize(call.outcome).toLowerCase()}` : ""

  return `${humanize(call.status).toLowerCase()}${outcome}`
}

/** Why a failed visit stopped: the report's `failure` when it names this node. */
export function visitReason(visit: Visit, report: PreviewTraversal): string | null {
  const failure = report.traversal.failure

  if (!failure || failure.node_id !== visit.node_id) return null

  return failure.message || null
}
