/** What a view-only link shows, as the chat's own message shape: words and choices, no trace. */
import type { ChatMessage, SharedChat } from "../../api/chat"

export function sharedMessages(chat: SharedChat): ChatMessage[] {
  return chat.messages.map((message, i) => ({
    id: `shared-${i}`,
    direction: message.direction,
    at: message.at,
    text: message.text,
    choices: message.choices.map((label, n) => ({ label, payload: `choice-${n}` })),
  }))
}
