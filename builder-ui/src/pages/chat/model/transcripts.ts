/**
 * Test chat transcripts. The engine keeps every test chat's conversation
 * while it is open and saves it when the chat closes (by the author, after the idle time, or
 * when the server restarts); saved ones are kept for the server's retention (30 days by
 * default). This module holds the pure parts: the download's file name and contents, and the
 * words a saved chat is described with. Rendering is in `TestChatHistory.tsx`.
 */
import type {
  TestChatSummary,
  TestChatTranscript,
  TranscriptMessage,
} from "@/shared/api/builder/dto"

/** Saved test chats per page of the history list. */
export const HISTORY_PAGE = 20

/** `test-chat-<graph>-<version or draft>-<started, local time>.json`, safe on every OS. */
export function transcriptFileName(chat: TestChatSummary): string {
  const ran = chat.target_ref.includes("@")
    ? chat.target_ref.slice(chat.target_ref.indexOf("@") + 1)
    : ""
  const started = new Date(chat.started_at)
  const stamp = Number.isNaN(started.getTime())
    ? chat.started_at
    : `${started.getFullYear()}-${pad(started.getMonth() + 1)}-${pad(started.getDate())}-${pad(started.getHours())}${pad(started.getMinutes())}`
  const name = ["test-chat", chat.graph_id, ran, stamp]
    .filter(Boolean)
    .join("-")
    .replace(/[^A-Za-z0-9._-]+/g, "-")

  return `${name}.json`
}

/** The download's contents: the transcript as the API gave it, indented for reading. */
export function transcriptJson(chat: TestChatTranscript): string {
  return `${JSON.stringify(chat, null, 2)}\n`
}

export function endedWords(chat: TestChatSummary): string {
  switch (chat.end_reason) {
    case "closed":
      return "closed"
    case "expired":
      return "closed after it was left idle"
    case "shutdown":
      return "closed when the server restarted"
    case null:
      return "still open"
    default:
      // Compiles only while every reason has words; a newer engine's reason still reads.
      chat.end_reason satisfies never

      return "still open"
  }
}

/** What a saved chat ran on, in words. */
export function modeWords(chat: TestChatSummary): string {
  return chat.mode === "connected" ? "Connected backend test" : "Test chat on simulated systems"
}

/** What ran: `version 3`, or `draft (revision 7)`. */
export function ranWords(chat: TestChatSummary): string {
  const after = chat.target_ref.slice(chat.target_ref.indexOf("@") + 1)

  if (chat.target_kind === "draft")
    return `draft${after.startsWith("draft:") ? ` (revision ${after.slice(6)})` : ""}`

  return `version ${after}`
}

/** Indexes of the messages that start a new conversation in the same chat ("Start again"). */
export function conversationStarts(messages: readonly TranscriptMessage[]): Set<number> {
  const starts = new Set<number>()

  messages.forEach((message, i) => {
    if (i > 0 && message.conversation_id !== messages[i - 1]?.conversation_id) starts.add(i)
  })

  return starts
}

function pad(n: number): string {
  return String(n).padStart(2, "0")
}
