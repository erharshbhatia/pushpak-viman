/**
 * `/s/:token`: a saved chat's view-only link. Nothing of the console around it: the chat's name,
 * when it was saved and its words; never how a reply was decided.
 */
import { EyeIcon } from "@phosphor-icons/react"
import { useParams } from "react-router-dom"

import { shortDate } from "@/entities/flow"
import { useConsoleScope } from "@/shared/hooks/use-console-scope"
import { Badge } from "@/shared/ui/badge"
import { Loading } from "@/shared/ui/loading"

import { isMissing, useSharedChat } from "../../api/history-queries"
import { sharedMessages } from "../../model/history/shared"
import { LoadFailed, NothingHere } from "../PageProblem"
import { Transcript } from "../Transcript"

export function SharedChatPage() {
  useConsoleScope()

  const { token = "" } = useParams()
  const shared = useSharedChat(token)
  const chat = shared.data
  const gone = isMissing(shared.error)

  return (
    <div className="flex h-dvh flex-col bg-canvas" data-testid="shared-chat">
      <header className="flex min-h-16 shrink-0 items-center gap-3 border-b border-border bg-surface px-5 py-2">
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-md leading-md font-semibold text-text">
            {chat && !gone ? chat.name : "Shared chat"}
          </h1>
          {chat && !gone ? (
            <p className="text-xs leading-xs text-text-tertiary">
              A chat with the assistant, as saved {shortDate(chat.saved_at)}
            </p>
          ) : null}
        </div>
        <Badge variant="outline">
          <EyeIcon aria-hidden="true" />
          View only
        </Badge>
      </header>
      <main className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        {shared.isPending ? <Loading label="Loading the chat" /> : null}
        {gone ? (
          <NothingHere title="This link is not active">
            The address may be wrong, or the saved chat was deleted. Ask whoever sent it for a new
            link.
          </NothingHere>
        ) : null}
        {shared.isError && !gone && !chat ? (
          <LoadFailed
            title="Could not load the chat"
            error={shared.error}
            retrying={shared.isFetching}
            onRetry={() => void shared.refetch()}
          />
        ) : null}
        {chat && !gone ? (
          <Transcript messages={sharedMessages(chat)} truncated={chat.truncated} />
        ) : null}
      </main>
    </div>
  )
}
