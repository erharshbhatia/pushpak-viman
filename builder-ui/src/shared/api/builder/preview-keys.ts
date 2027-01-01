/** Query keys for preview sessions (test chats), and how often an open one is read again. */
import { queryKeys } from "./queries"

/** How often an open preview's session is read again (stale draft, clock, turns left, expiry). */
export const SESSION_REFRESH_MS = 5000

interface TraversalInput {
  previewId: string
  traversalId: string
}

/** The query keys of preview sessions: lists, saved chats, one session and one traversal. */
export const previewKeys = {
  all: ["previews"] as const,
  options: queryKeys.previewOptions,
  list: ["previews", "list"] as const,
  /** Saved test chats; a chat that closes joins them. */
  history: ["previews", "history"] as const,
  saved: (previewId: string) => ["previews", "saved", previewId] as const,
  session: (previewId: string) => ["previews", "session", previewId] as const,
  traversal: ({ previewId, traversalId }: TraversalInput) =>
    ["previews", "traversal", previewId, traversalId] as const,
}
