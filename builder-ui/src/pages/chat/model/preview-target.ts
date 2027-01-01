/** What a preview target is in the API (`PreviewCreate.target`) and whether a session serves it. */
import type { PreviewCreate, PreviewSession } from "@/shared/api/builder/dto"
import type { ChatTarget } from "@/shared/config/chat-target"

/** A chat target that runs in a preview: a version or a draft. */
export type PreviewChatTarget = Extract<ChatTarget, { kind: "version" | "draft" }>

export function isPreviewTarget(target: ChatTarget): target is PreviewChatTarget {
  return target.kind === "version" || target.kind === "draft"
}

/** The API's target for a chat target; a draft at `revision` (default: its current one). */
export function apiTarget(
  target: PreviewChatTarget,
  revision?: number | null,
): PreviewCreate["target"] {
  if (target.kind === "version")
    return { kind: "version", graph_id: target.graphId, version: target.version }

  return revision
    ? { kind: "draft", graph_id: target.graphId, revision }
    : { kind: "draft", graph_id: target.graphId }
}

/** Whether an open preview serves this chat target (a draft preview of any revision does). */
export function servesTarget(session: PreviewSession, target: PreviewChatTarget): boolean {
  const t = session.target

  if (t.graph_id !== target.graphId || t.kind !== target.kind) return false

  return target.kind === "draft" || t.version === target.version
}

/** The chat target a session was opened for (to resume it from anywhere). */
export function targetOfSession(session: PreviewSession): PreviewChatTarget {
  const t = session.target

  return t.kind === "version" && t.version !== null
    ? { kind: "version", graphId: t.graph_id, version: t.version }
    : { kind: "draft", graphId: t.graph_id }
}

/** `restart_instance@3`, or `the draft of restart_instance (revision 7)`. */
export function previewSessionLabel(session: PreviewSession): string {
  const t = session.target

  return t.kind === "version"
    ? `${t.graph_id}@${t.version ?? "?"}`
    : `the draft of ${t.graph_id} (revision ${t.revision ?? "?"})`
}
