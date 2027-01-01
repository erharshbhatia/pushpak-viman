/** `/live-chat/saved/:savedChatId`: a saved chat up to its last save, with its link and trace. */
import { useState } from "react"
import { Link, useNavigate, useParams } from "react-router-dom"

import { graphTitleFor as graphTitle, shortDate } from "@/entities/flow"
import { useGraphs } from "@/shared/api/builder/queries"
import { routes } from "@/shared/config/routes"
import { useSidebarRail } from "@/shared/hooks/use-sidebar-rail"
import { cn } from "@/shared/lib/cn"
import { downloadText } from "@/shared/lib/download"
import { Button, buttonVariants } from "@/shared/ui/button"
import { Loading } from "@/shared/ui/loading"

import type { ConversationTranscript, SavedChat } from "../../api/chat"
import { isMissing, useSavedChat } from "../../api/history-queries"
import { traceRows } from "../../model/conversation-trace"
import { transcriptFile } from "../../model/history/transcript-file"
import { factsOf, messageCount } from "../../model/history/words"
import { LoadFailed, NothingHere } from "../PageProblem"
import { replyLink } from "../ReplyLink"
import { TracePanel } from "../TracePanel"
import { Transcript } from "../Transcript"
import { ChatScreen } from "./ChatScreen"
import { SavedChatDialogs, type SavedChatAction } from "./SavedChatDialogs"
import { ShareLink } from "./ShareLink"

export function SavedChatPage() {
  useSidebarRail()

  const { savedChatId = "" } = useParams()
  const chat = useSavedChat(savedChatId)
  const saved = chat.data?.saved

  if (chat.data && saved) return <Saved transcript={chat.data} saved={saved} />

  return (
    <ChatScreen title="Saved chat" facts="Kept under Live web chat">
      {chat.isPending ? <Loading label="Loading the chat" /> : null}
      {chat.data || isMissing(chat.error) ? (
        <NothingHere
          title="No saved chat here"
          action={
            <Link to={routes.liveChats()} className={buttonVariants({ variant: "outline" })}>
              All saved chats
            </Link>
          }
        >
          It may have been deleted. The conversation itself stays under Conversations.
        </NothingHere>
      ) : null}
      {chat.isError && !isMissing(chat.error) ? (
        <LoadFailed
          title="Could not load the saved chat"
          error={chat.error}
          retrying={chat.isFetching}
          onRetry={() => void chat.refetch()}
        />
      ) : null}
    </ChatScreen>
  )
}

const noActiveVersion = () => null

function Saved({ transcript, saved }: { transcript: ConversationTranscript; saved: SavedChat }) {
  const navigate = useNavigate()
  const graphs = useGraphs().data ?? []
  const [tracing, setTracing] = useState(false)
  const [action, setAction] = useState<SavedChatAction | null>(null)
  const { conversation, messages, truncated } = transcript

  const download = () =>
    downloadText(
      transcriptFile({
        conversationId: saved.conversation_id,
        facts: [["Name", saved.name], ...factsOf(conversation)],
        messages,
        truncated,
        now: new Date(),
      }),
    )

  return (
    <>
      <ChatScreen
        title={saved.name}
        facts={`Saved ${shortDate(saved.updated_at)} · ${messageCount(saved.messages)} · with ${conversation.contact}`}
        actions={
          <>
            <Link
              to={routes.conversation(saved.conversation_id)}
              className={buttonVariants({ variant: "ghost", size: "sm" })}
            >
              Open in Conversations
            </Link>
            <Button
              variant="outline"
              size="sm"
              aria-pressed={tracing}
              title="How each reply was decided"
              className={cn(tracing && "bg-primary-subtle text-primary")}
              onClick={() => setTracing((on) => !on)}
            >
              Trace
            </Button>
            <Button variant="outline" size="sm" onClick={download}>
              Download
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setAction({ kind: "rename", chat: saved })}
            >
              Rename
            </Button>
            <Button
              variant="destructive-ghost"
              size="sm"
              onClick={() => setAction({ kind: "delete", chat: saved })}
            >
              Delete
            </Button>
          </>
        }
        notice={
          <div className="border-b border-border bg-surface px-5 py-2.5">
            <ShareLink token={saved.share_token} />
            <p className="mt-1.5 text-xs leading-xs text-text-tertiary">
              The link opens only on this computer, because there is no sign-in.
            </p>
          </div>
        }
        trace={
          tracing ? (
            <TracePanel
              rows={traceRows(messages)}
              activeOf={noActiveVersion}
              graphLink={replyLink}
              titleOf={(id) => graphTitle(graphs, id)}
            />
          ) : null
        }
      >
        <Transcript messages={messages} truncated={truncated} />
      </ChatScreen>
      <SavedChatDialogs
        action={action}
        onClose={() => setAction(null)}
        onDeleted={() => void navigate(routes.liveChats(), { replace: true })}
      />
    </>
  )
}
