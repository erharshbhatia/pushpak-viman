/**
 * A stored chat, read only, in the chat's own bubbles: a line above each day when it spans more
 * than one, and a note when only its latest messages are shown.
 */
import { cn } from "@/shared/lib/cn"

import type { ChatMessage } from "../api/chat"
import { dayStarts, dayWords } from "../model/history/words"
import { muted, note } from "./chat-look"
import { MessageView } from "./MessageView"

const ignore = () => undefined

export function Transcript({
  messages,
  truncated,
}: {
  messages: readonly ChatMessage[]
  /** Older messages exist than are given. */
  truncated: boolean
}) {
  const days = dayStarts(messages)

  return (
    <div
      role="log"
      aria-label="Transcript"
      data-testid="transcript"
      className="mx-auto flex w-full max-w-[760px] flex-col gap-3.5 px-5 py-6"
    >
      {truncated && (
        <p role="note" data-testid="transcript-truncated" className={note.warning}>
          Only the latest {messages.length} messages are shown. This chat has earlier ones.
        </p>
      )}
      {messages.length === 0 && (
        <p className={cn(muted, "text-center text-sm leading-sm")}>
          Nothing was said in this chat.
        </p>
      )}
      {messages.map((message) => (
        <div key={message.id} className="contents">
          {days.has(message.id) && (
            <p className={cn(muted, "self-center pt-2 text-xs leading-xs")}>
              {dayWords(message.at)}
            </p>
          )}
          <MessageView message={message} canChoose={false} onChoose={ignore} />
        </div>
      ))}
    </div>
  )
}
