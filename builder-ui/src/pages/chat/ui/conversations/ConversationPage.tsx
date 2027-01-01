/**
 * `/conversations/:conversationId`: one stored chat. The transcript, and beside it the chat's
 * facts, the workflows it ran (each linked to its exact version) and how every reply was decided.
 */
import { ArrowLeftIcon, DownloadSimpleIcon, ShareNetworkIcon } from "@phosphor-icons/react"
import { useState } from "react"
import { Link, useParams } from "react-router-dom"

import { graphTitleFor as graphTitle, shortDate } from "@/entities/flow"
import type { GraphOverview } from "@/shared/api/builder/dto"
import { useGraphs } from "@/shared/api/builder/queries"
import { routes } from "@/shared/config/routes"
import { useSidebarRail } from "@/shared/hooks/use-sidebar-rail"
import { cn } from "@/shared/lib/cn"
import { downloadText } from "@/shared/lib/download"
import { Badge } from "@/shared/ui/badge"
import { Button, buttonVariants } from "@/shared/ui/button"
import { Loading } from "@/shared/ui/loading"

import type { ConversationTranscript, WorkflowRun } from "../../api/chat"
import { isMissing, useConversation } from "../../api/history-queries"
import { traceRows } from "../../model/conversation-trace"
import { transcriptFile } from "../../model/history/transcript-file"
import { factsOf, runWords, STATUS_LOOK } from "../../model/history/words"
import { card, cardTitle, link, muted, note } from "../chat-look"
import { LoadFailed, NothingHere } from "../PageProblem"
import { replyLink } from "../ReplyLink"
import { TracePanel } from "../TracePanel"
import { Transcript } from "../Transcript"
import { SaveDialog } from "../web-chat/SaveDialog"

export function ConversationPage() {
  useSidebarRail()

  const { conversationId = "" } = useParams()
  const chat = useConversation(conversationId)

  if (chat.data) return <Conversation chat={chat.data} stale={chat.isError} />

  return (
    <div className="flex flex-1 flex-col gap-4 px-5 py-5 md:px-8">
      <BackLink />
      {chat.isPending ? <Loading label="Loading the conversation" /> : null}
      {isMissing(chat.error) ? (
        <NothingHere title="No such conversation">
          Check the address, or find the chat in Conversations.
        </NothingHere>
      ) : null}
      {chat.isError && !isMissing(chat.error) ? (
        <LoadFailed
          title="Could not load the conversation"
          error={chat.error}
          retrying={chat.isFetching}
          onRetry={() => void chat.refetch()}
        />
      ) : null}
    </div>
  )
}

const noActiveVersion = () => null

function Conversation({ chat, stale }: { chat: ConversationTranscript; stale: boolean }) {
  const graphs = useGraphs().data ?? []
  const [saving, setSaving] = useState(false)
  const { conversation, messages, truncated, saved } = chat
  const status = STATUS_LOOK[conversation.status]

  const download = () =>
    downloadText(
      transcriptFile({
        conversationId: conversation.conversation_id,
        facts: factsOf(conversation),
        messages,
        truncated,
        now: new Date(),
      }),
    )

  return (
    // From lg up the page fills the window: the transcript and the panel scroll on their own.
    <div className="flex min-h-0 flex-1 flex-col lg:h-dvh lg:flex-none lg:overflow-hidden">
      <header className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2 border-b border-border bg-surface px-5 py-4 md:px-8">
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <BackLink />
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-xl leading-[30px] font-semibold tracking-tight text-text tabular-nums">
              Chat with {conversation.contact}
            </h1>
            <Badge variant={status.tone} dot>
              {status.label}
            </Badge>
          </div>
        </div>
        <Button variant="outline" size="sm" onClick={download}>
          <DownloadSimpleIcon aria-hidden="true" />
          Download
        </Button>
        <Button size="sm" disabled={messages.length === 0} onClick={() => setSaving(true)}>
          <ShareNetworkIcon aria-hidden="true" />
          Save &amp; share
        </Button>
      </header>
      {stale && (
        <output className={cn(note.warning, "rounded-none border-x-0 border-t-0 md:px-8")}>
          New messages could not be read. Trying again…
        </output>
      )}
      <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
        <div className="min-w-0 flex-1 lg:overflow-y-auto">
          <Transcript messages={messages} truncated={truncated} />
        </div>
        <div className="flex shrink-0 flex-col gap-4 border-t border-border p-4 lg:w-[400px] lg:overflow-y-auto lg:border-t-0 lg:border-l">
          <section aria-label="Details" className={cn(card, "px-4 py-3")}>
            <h2 className={cardTitle}>Details</h2>
            <dl className="mt-2.5 grid grid-cols-[max-content_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-sm leading-[18px] [&_dd]:m-0 [&_dt]:text-text-tertiary">
              {factsOf(conversation).map(([name, value]) => (
                <div key={name} className="contents">
                  <dt>{name}</dt>
                  <dd>{value}</dd>
                </div>
              ))}
            </dl>
            {saved && (
              <p className="mt-3 text-sm leading-[18px] text-text-secondary">
                Saved as{" "}
                <Link to={routes.savedChat(saved.id)} className={link}>
                  {saved.name}
                </Link>
              </p>
            )}
          </section>
          <Workflows runs={conversation.workflows} graphs={graphs} />
          <div className="shrink-0">
            <TracePanel
              rows={traceRows(messages)}
              activeOf={noActiveVersion}
              graphLink={replyLink}
              titleOf={(id) => graphTitle(graphs, id)}
            />
          </div>
        </div>
      </div>
      <SaveDialog
        open={saving}
        onOpenChange={setSaving}
        conversationId={conversation.conversation_id}
        saved={saved}
        messages={conversation.messages}
      />
    </div>
  )
}

function Workflows({
  runs,
  graphs,
}: {
  runs: readonly WorkflowRun[]
  graphs: readonly GraphOverview[]
}) {
  return (
    <section aria-label="Workflows run" className={cn(card, "px-4 py-3")}>
      <h2 className={cardTitle}>Workflows run</h2>
      {runs.length === 0 ? (
        <p className={cn(muted, "mt-2 text-sm leading-sm")}>No workflow started in this chat.</p>
      ) : (
        <ul className="mt-2.5 flex flex-col gap-2.5">
          {runs.map((run) => (
            <li key={run.traversal_id} className="text-sm leading-[18px]" data-testid="chat-run">
              <Link to={routes.version(run.graph_id, run.graph_version)} className={link}>
                {graphTitle(graphs, run.graph_id)}, version {run.graph_version}
              </Link>
              <span className="block text-text-secondary">{runWords(run)}</span>
              <span className={cn(muted, "block text-xs leading-xs")}>
                Started {shortDate(run.started_at)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function BackLink() {
  return (
    <Link
      to={routes.conversations()}
      className={cn(buttonVariants({ variant: "link", size: "sm" }), "w-fit gap-1.5")}
    >
      <ArrowLeftIcon aria-hidden="true" />
      Conversations
    </Link>
  )
}
