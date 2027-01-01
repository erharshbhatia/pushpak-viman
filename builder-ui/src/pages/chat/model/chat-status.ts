import { pathName } from "@/entities/flow"
import type { PreviewFailure, PreviewSession, PreviewTraversal } from "@/shared/api/builder/dto"
import { asObject, type JsonObject } from "@/shared/lib/json"

/**
 * Where a test chat stands, in plain words: "Waiting for the
 * customer", "Waiting for an update from <system>", "Finished: <ending>", or "Stopped at
 * <step>" with the reason, plus the step to open on the canvas.
 *
 * The facts come from the traversal report of the conversation's newest traversal (status, cursor,
 * frames, outcome, visits) and the engine's `failure` (`{node_id, reason_code, message, graph,
 * target_ref, node_type, traversal_id, detail, at}`, on the traversal report and on the session);
 * the author reads its `message`. Without one, a FAILED
 * traversal still says where it stopped: the last failed visit.
 *
 * Pure: reports and sessions in, a state out.
 */
import type { ChatMessage } from "../api/chat"

/** A failure as the chat uses it (from the engine's `PreviewFailureOut`). */
export interface ChatFailure {
  /** The plain sentence the author reads (`message`). */
  reason: string | null
  /** The engine's code (`reason_code`), for the engineering details. */
  code: string | null
  nodeId: string | null
  /** The world-local graph ref the failed node belongs to (`sub@1`). */
  graph: string | null
  traversalId: string | null
}

/** Where a test chat stands: waiting on someone, ended, or running. */
export type ChatState =
  | { kind: "none" }
  | { kind: "running" }
  | { kind: "customer"; nodeId: string; graph: string }
  | { kind: "event"; nodeId: string; graph: string; source: string | null }
  | { kind: "timer"; nodeId: string; graph: string }
  | { kind: "human"; nodeId: string; graph: string }
  | { kind: "finished"; outcome: string | null }
  | { kind: "cancelled" }
  | { kind: "failed"; nodeId: string | null; graph: string | null; reason: string | null }

/** The engine's failure as the chat's `ChatFailure` (null when there is none). */
export function readFailure(raw: PreviewFailure | null | undefined): ChatFailure | null {
  if (!raw) return null

  const reason = raw.message?.trim() || null
  const nodeId = raw.node_id || null

  if (!reason && !nodeId) return null

  return {
    reason,
    code: raw.reason_code ?? null,
    nodeId,
    graph: raw.graph || null,
    traversalId: raw.traversal_id || null,
  }
}

/** The failure of the chat's newest traversal (its report), else the session's, or null. */
export function failureOf(
  session: PreviewSession | null,
  report: PreviewTraversal | null,
): ChatFailure | null {
  return readFailure(report?.traversal.failure) ?? readFailure(session?.failure)
}

/** The newest traversal the conversation names (the one the chat is in now). */
export function latestTraversalId(messages: readonly ChatMessage[]): string | null {
  for (let i = messages.length - 1; i >= 0; i--) {
    const id = messages[i]?.meta?.traversal_id

    if (id) return id
  }

  return null
}

/** The innermost frame's graph and cursor (a subgraph asks from inside its frame). */
function innermost(report: PreviewTraversal): { graph: string; nodeId: string } {
  const frames = report.traversal.frames
  const last = frames[frames.length - 1]

  return last
    ? { graph: last.graph, nodeId: last.cursor }
    : { graph: report.traversal.graph, nodeId: report.traversal.cursor }
}

interface ChatStateInput {
  report: PreviewTraversal | null
  failure: ChatFailure | null
  sourceOf?: (at: { graph: string; nodeId: string }) => string | null
}

/**
 * The chat's state from its newest traversal. `sourceOf` names the event source a waiting
 * node listens to (from the graph's spec; null when the node is not known here).
 */
export function chatState({ report, failure, sourceOf = () => null }: ChatStateInput): ChatState {
  // A failure belongs to this traversal when the report failed, names it, or is all there is.
  const failed =
    failure !== null &&
    (!report || report.traversal.status === "FAILED" || failure.traversalId === report.traversal.id)

  if (failure && failed) {
    const visit = report ? lastFailedVisit(report) : null

    return {
      kind: "failed",
      nodeId: failure.nodeId ?? visit?.node_id ?? null,
      graph: failure.graph ?? visit?.graph ?? null,
      reason: failure.reason,
    }
  }

  if (!report) return { kind: "none" }

  const at = innermost(report)

  switch (report.traversal.status) {
    case "AWAITING_INPUT":
      return { kind: "customer", ...at }
    case "WAITING_EVENT":
      return { kind: "event", ...at, source: sourceOf({ graph: at.graph, nodeId: at.nodeId }) }
    case "WAITING_TIMER":
      return { kind: "timer", ...at }
    case "WAITING_HUMAN":
      return { kind: "human", ...at }
    case "COMPLETED":
      return { kind: "finished", outcome: report.traversal.outcome }
    case "CANCELLED":
      return { kind: "cancelled" }
    case "FAILED": {
      const visit = lastFailedVisit(report)

      return {
        kind: "failed",
        nodeId: visit?.node_id ?? at.nodeId,
        graph: visit?.graph ?? at.graph,
        reason: null,
      }
    }

    default:
      return { kind: "running" }
  }
}

function lastFailedVisit(report: PreviewTraversal): PreviewTraversal["visits"][number] | null {
  return report.visits.findLast((v) => v.status === "FAILED") ?? null
}

/** Whether the conversation is over (nothing more will happen without a new start). */
export function isEnded(state: ChatState): boolean {
  return state.kind === "finished" || state.kind === "failed" || state.kind === "cancelled"
}

/**
 * The engine's stop reason in the author's words: a
 * detail it quotes (“account_id”) by the name the message box gives it (“Account ID”), and "node" as "step".
 */
export function namedReason(reason: string, spec: JsonObject | null): string {
  const context = asObject(spec?.context)

  return reason
    .replace(/“([A-Za-z_]\w*)”/g, (whole, slot: string) =>
      spec && slot in context ? `“${pathName({ path: `ctx.${slot}`, spec, types: [] })}”` : whole,
    )
    .replace(/\b(this|a|the) node\b/gi, (_, article: string) => `${article} step`)
}
