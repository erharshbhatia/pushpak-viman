/**
 * Test chat transcripts in the UI:
 * - `DownloadTranscriptButton`: the whole conversation as a JSON file, from an open test chat
 *   (next to "Close test chat") or from a saved one;
 * - `TestChatHistory`: the saved test chats on the Chat page, newest first, each opening its
 *   conversation read only, drawn with the chat's own message bubbles.
 * The engine saves a test chat when it closes; nothing here keeps a copy in the browser.
 */
import { useInfiniteQuery, useQuery } from "@tanstack/react-query"
import { useState } from "react"

import { graphTitleFor as graphTitle } from "@/entities/flow"
import { useApi } from "@/shared/api/builder/api-context"
import type { GraphOverview, TestChatSummary, TestChatTranscript } from "@/shared/api/builder/dto"
import type { ApiError } from "@/shared/api/builder/errors"
import type { ApiResult } from "@/shared/api/builder/http"
import { cn } from "@/shared/lib/cn"
import { downloadText } from "@/shared/lib/download"
import { Button } from "@/shared/ui/button"

import { savedTestChatQuery, testChatHistoryQuery } from "../../api/preview-queries"
import {
  conversationStarts,
  endedWords,
  modeWords,
  ranWords,
  transcriptFileName,
  transcriptJson,
} from "../../model/transcripts"
import { muted, note } from "../chat-look"
import { MessageView } from "../MessageView"
import { PreviewRefusal } from "./PreviewRefusal"

const text = "text-sm leading-sm"

/** "Download transcript": fetches a test chat's whole conversation and saves it as JSON. */
export function DownloadTranscriptButton({
  load,
  disabled = false,
}: {
  load: () => Promise<ApiResult<TestChatTranscript>>
  disabled?: boolean
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)
  const download = async () => {
    setBusy(true)
    setError(null)

    const result = await load()

    setBusy(false)

    if (!result.ok) return setError(result.error)

    downloadText({
      filename: transcriptFileName(result.data),
      text: transcriptJson(result.data),
      type: "application/json",
    })
  }

  return (
    <>
      <Button
        variant="outline"
        size="sm"
        disabled={disabled || busy}
        onClick={() => void download()}
        data-testid="download-transcript"
        title="The whole conversation as a JSON file"
      >
        {busy ? "Preparing…" : "Download transcript"}
      </Button>
      {error && <PreviewRefusal error={error} title="Could not download the transcript" />}
    </>
  )
}

/** Saved test chats, newest first, a page at a time. */
export function useTestChatHistory() {
  const api = useApi()

  return useInfiniteQuery(testChatHistoryQuery(api))
}

function useSavedTestChat(previewId: string) {
  const api = useApi()

  return useQuery(savedTestChatQuery(api, previewId))
}

/** "Past test chats": the saved test chats, each with its transcript to view or download. */
export function TestChatHistory({ graphs }: { graphs: readonly GraphOverview[] }) {
  const api = useApi()
  const history = useTestChatHistory()
  const [shown, setShown] = useState<string | null>(null)

  if (history.isError)
    return <PreviewRefusal error={history.error} title="Could not list the past test chats" />

  const items = history.data?.pages.flatMap((page) => page.items) ?? []

  return (
    <section
      className="flex flex-col gap-2 rounded-md border border-border bg-gray-25 px-4 py-3"
      data-testid="test-chat-history"
      aria-label="Past test chats"
    >
      <h3 className="text-sm leading-[18px] font-semibold text-text">Past test chats</h3>
      {history.isPending ? <p className={cn(muted, text)}>Loading the past test chats…</p> : null}
      {!history.isPending && items.length === 0 ? (
        <p className={cn(muted, text)} data-testid="test-chat-history-empty">
          No saved test chats yet. A test chat is saved here when it closes.
        </p>
      ) : null}
      {items.length > 0 ? (
        <ul className="flex flex-col gap-2.5">
          {items.map((chat) => (
            <li
              key={chat.preview_id}
              data-testid="test-chat-history-item"
              className={cn(
                "flex flex-col gap-2 border-t border-border pt-2.5 first:border-t-0 first:pt-0",
                text,
              )}
            >
              <div className="flex items-center gap-3">
                <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <HistoryLine chat={chat} graphs={graphs} />
                </span>{" "}
                <span className="flex shrink-0 items-center gap-1.5">
                  <Button
                    variant="outline"
                    size="sm"
                    aria-expanded={shown === chat.preview_id}
                    onClick={() =>
                      setShown((open) => (open === chat.preview_id ? null : chat.preview_id))
                    }
                  >
                    {shown === chat.preview_id ? "Hide transcript" : "View transcript"}
                  </Button>{" "}
                  <DownloadTranscriptButton load={() => api.savedTestChat(chat.preview_id)} />
                </span>
              </div>
              {shown === chat.preview_id && <SavedTranscript previewId={chat.preview_id} />}
            </li>
          ))}
        </ul>
      ) : null}
      {history.hasNextPage && (
        <Button
          variant="ghost"
          size="sm"
          className="self-start"
          loading={history.isFetchingNextPage}
          onClick={() => void history.fetchNextPage()}
        >
          {history.isFetchingNextPage ? "Loading older chats…" : "Show older test chats"}
        </Button>
      )}
    </section>
  )
}

/** One saved test chat in a line: what ran, how, when, by whom and how it ended. */
export function HistoryLine({
  chat,
  graphs,
}: {
  chat: TestChatSummary
  graphs: readonly GraphOverview[]
}) {
  const started = new Date(chat.started_at).toLocaleString()

  return (
    <>
      <strong className="font-semibold text-text">
        ‘{graphTitle(graphs, chat.graph_id)}’ ({ranWords(chat)})
      </strong>{" "}
      <span className="text-text-tertiary">
        {modeWords(chat)}, started {started} by {chat.created_by}, {endedWords(chat)} · the customer
        sent {chat.customer_messages} {chat.customer_messages === 1 ? "message" : "messages"}
      </span>
    </>
  )
}

/** A saved conversation, read only, as it looked during the chat. */
export function SavedTranscript({ previewId }: { previewId: string }) {
  const saved = useSavedTestChat(previewId)

  if (saved.isError)
    return <PreviewRefusal error={saved.error} title="Could not open the transcript" />

  if (saved.isPending) return <p className={cn(muted, text)}>Opening the transcript…</p>

  return <TranscriptMessages chat={saved.data} />
}

/** A transcript's messages in the chat's bubbles, marking where each new conversation starts. */
export function TranscriptMessages({ chat }: { chat: TestChatTranscript }) {
  const starts = conversationStarts(chat.messages)
  const unreadable = chat.unreadable_messages ?? 0

  return (
    <>
      {unreadable > 0 && (
        <p className={note.warning} role="note" data-testid="transcript-unreadable">
          {unreadable} saved {unreadable === 1 ? "message" : "messages"} could not be shown (saved
          by an older version of the engine).
        </p>
      )}
      {chat.messages.length === 0 ? (
        <p className={cn(muted, text)}>Nothing was said in this test chat.</p>
      ) : (
        <div
          className="flex max-h-[56vh] flex-col gap-3.5 overflow-y-auto rounded-md border border-border bg-canvas px-5 py-5"
          data-testid="transcript-messages"
          role="log"
          aria-label="Saved conversation"
        >
          {chat.messages.map((message, i) => (
            <div key={message.id} className="contents">
              {starts.has(i) && (
                <p className={cn(note.warning, "self-center")}>A new conversation started here.</p>
              )}
              <MessageView message={message} canChoose={false} onChoose={() => undefined} />
            </div>
          ))}
        </div>
      )}
    </>
  )
}
