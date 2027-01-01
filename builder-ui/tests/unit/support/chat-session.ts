/** A chat session for rendering the test chat's controls: open, idle, nothing sent. */
import { EMPTY_FEED } from "@/pages/chat/model/feed"
import type { ChatSession } from "@/pages/chat/model/use-chat-session"

/** An open chat session with an empty feed whose actions do nothing. */
export function openChatSession(): ChatSession {
  return {
    phase: "open",
    feed: EMPTY_FEED,
    openError: null,
    pollError: null,
    notice: null,
    sending: false,
    open: () => Promise.resolve(),
    send: () => Promise.resolve(),
    retry: () => Promise.resolve(),
    receive: () => undefined,
    cursor: () => null,
  }
}
