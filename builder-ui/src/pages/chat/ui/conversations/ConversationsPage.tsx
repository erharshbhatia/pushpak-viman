/**
 * `/conversations`: every chat the engine holds, latest activity first, with search and filters
 * kept in the address. Contacts come masked from the engine.
 */
import { ChatsCircleIcon } from "@phosphor-icons/react"
import { useState } from "react"
import { Link, useSearchParams } from "react-router-dom"

import { channelLabel, graphTitleFor as graphTitle, shortDate } from "@/entities/flow"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import type { GraphOverview } from "@/shared/api/builder/dto"
import { useGraphs } from "@/shared/api/builder/queries"
import { routes } from "@/shared/config/routes"
import { useNow } from "@/shared/hooks/use-now"
import { useSidebarRail } from "@/shared/hooks/use-sidebar-rail"
import { cn } from "@/shared/lib/cn"
import { Badge } from "@/shared/ui/badge"
import { Button, buttonVariants } from "@/shared/ui/button"
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/shared/ui/empty"
import { PageDescription, PageHeader, PageHeading, PageTitle } from "@/shared/ui/page-header"

import type { ConversationRow } from "../../api/chat"
import { useConversations } from "../../api/history-queries"
import {
  fitsAddress,
  isFiltered,
  NO_FILTERS,
  readFilters,
  toQuery,
  writeFilters,
  type ConversationFilters,
} from "../../model/history/filters"
import {
  cursorOf,
  nextPage,
  previousPage,
  rangeWords,
  viewFor,
  type PageView,
} from "../../model/history/paging"
import { languageWords, lastMessageWords, STATUS_LOOK } from "../../model/history/words"
import { card } from "../chat-look"
import { LoadingRows } from "../LoadingRows"
import { LoadFailed, NothingHere } from "../PageProblem"
import { ConversationToolbar } from "./ConversationToolbar"

export function ConversationsPage() {
  useSidebarRail()

  const [params, setParams] = useSearchParams()
  const graphs = useGraphs().data ?? []
  const now = useNow(60_000)
  // A search that holds a phone number stays here, out of the address.
  const [privateSearch, setPrivateSearch] = useState<string | null>(null)
  const inAddress = readFilters(params)
  const filters = privateSearch === null ? inAddress : { ...inAddress, search: privateSearch }
  const [held, setHeld] = useState<PageView>({ key: "", starts: [] })
  const view = viewFor(held, JSON.stringify(filters))
  const list = useConversations(toQuery({ filters, cursor: cursorOf(view), today: new Date(now) }))
  const page = list.data
  const nextCursor = page?.next_cursor ?? null

  const change = (next: ConversationFilters) => {
    setPrivateSearch(fitsAddress(next.search) ? null : next.search)
    setParams(writeFilters(next), { replace: next.search !== filters.search })
  }

  return (
    <>
      <PageHeader>
        <PageHeading>
          <div className="flex items-center gap-2">
            <PageTitle>Conversations</PageTitle>
            <HelpLink
              to={helpRef.topic({ topic: TOPICS.conversations })}
              label="conversations"
              testId="help-conversations"
            />
          </div>
          <PageDescription>
            Every chat customers had with the live workflows, latest first. Test chats are not
            listed here.
          </PageDescription>
        </PageHeading>
      </PageHeader>
      <ConversationToolbar filters={filters} graphs={graphs} onChange={change} />
      {list.isPending ? <LoadingRows label="Loading the conversations" /> : null}
      {list.isError && !page ? (
        <section className={cn(card, "flex")}>
          <LoadFailed
            title="Could not load the conversations"
            error={list.error}
            retrying={list.isFetching}
            onRetry={() => void list.refetch()}
          />
        </section>
      ) : null}
      {page && page.items.length === 0 ? (
        <NoChats
          filtered={isFiltered(filters)}
          onClear={() => change(NO_FILTERS)}
          laterPage={view.starts.length > 0}
          onFirst={() => setHeld({ ...view, starts: [] })}
        />
      ) : null}
      {page && page.items.length > 0 ? (
        <section
          aria-label="Conversations"
          aria-busy={list.isPlaceholderData}
          className={cn(card, "overflow-hidden")}
        >
          <ConversationTable rows={page.items} graphs={graphs} />
          <footer className="flex items-center gap-2 border-t border-border px-5 py-2.5">
            <output
              data-testid="conversation-range"
              className="mr-auto text-xs leading-xs text-text-tertiary tabular-nums"
            >
              {rangeWords({ view, shown: page.items.length, total: page.total })}
            </output>
            <Button
              variant="outline"
              size="sm"
              disabled={view.starts.length === 0}
              onClick={() => setHeld(previousPage(view))}
            >
              Previous
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={nextCursor === null || list.isPlaceholderData}
              onClick={() => nextCursor !== null && setHeld(nextPage(view, nextCursor))}
            >
              Next
            </Button>
          </footer>
        </section>
      ) : null}
    </>
  )
}

function ConversationTable({
  rows,
  graphs,
}: {
  rows: readonly ConversationRow[]
  graphs: readonly GraphOverview[]
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[980px] table-fixed text-left" aria-label="Conversations">
        <thead>
          <tr className="h-9 border-b border-border bg-gray-25 text-xs leading-xs font-medium text-text-tertiary">
            <th scope="col" className="w-[130px] px-5 font-medium">
              Contact
            </th>
            <th scope="col" className="px-3 font-medium">
              Last customer message
            </th>
            <th scope="col" className="w-[210px] px-3 font-medium">
              Workflows
            </th>
            <th scope="col" className="w-[130px] px-3 font-medium">
              Language
            </th>
            <th scope="col" className="w-[130px] px-3 font-medium">
              Status
            </th>
            <th scope="col" className="w-[90px] px-3 font-medium">
              Messages
            </th>
            <th scope="col" className="w-[170px] px-5 font-medium">
              Last activity
            </th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <Row key={row.conversation_id} row={row} graphs={graphs} />
          ))}
        </tbody>
      </table>
    </div>
  )
}

function Row({ row, graphs }: { row: ConversationRow; graphs: readonly GraphOverview[] }) {
  const status = STATUS_LOOK[row.status]
  const titles = [...new Set(row.workflows.map((run) => graphTitle(graphs, run.graph_id)))]
  const text = lastMessageWords(row)

  return (
    // The contact's link covers the row, so the whole row opens the chat and Tab stops once.
    <tr
      data-testid="conversation-row"
      data-conversation-id={row.conversation_id}
      className="relative border-b border-border text-sm leading-[20px] text-text-secondary last:border-b-0 hover:bg-gray-25"
    >
      <td className="px-5 py-2.5">
        <Link
          to={routes.conversation(row.conversation_id)}
          aria-label={`Open the chat with ${row.contact}`}
          className="font-medium text-text tabular-nums outline-none after:absolute after:inset-0 hover:text-primary focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-primary"
        >
          {row.contact}
        </Link>
        <span className="block text-xs leading-xs text-text-tertiary">
          {channelLabel(row.channel)}
        </span>
      </td>
      <td className="px-3 py-2.5">
        {text ? (
          <span className="line-clamp-2 break-words text-text">{text}</span>
        ) : (
          <span className="text-text-tertiary">Nothing typed</span>
        )}
      </td>
      <td className="px-3 py-2.5">
        <span className="line-clamp-2">{titles.length > 0 ? titles.join(", ") : "—"}</span>
      </td>
      <td className="truncate px-3 py-2.5">{languageWords(row.language)}</td>
      <td className="px-3 py-2.5">
        <Badge variant={status.tone} dot>
          {status.label}
        </Badge>
      </td>
      <td className="px-3 py-2.5 tabular-nums">{row.messages}</td>
      <td className="px-5 py-2.5 tabular-nums">{shortDate(row.last_activity_at)}</td>
    </tr>
  )
}

/** No chats at all, none that match, or a later page whose chats are gone. */
function NoChats({
  filtered,
  onClear,
  laterPage,
  onFirst,
}: {
  filtered: boolean
  onClear: () => void
  laterPage: boolean
  onFirst: () => void
}) {
  if (laterPage)
    return (
      <section className={cn(card, "flex py-10")}>
        <NothingHere
          title="No more chats"
          action={
            <Button variant="outline" onClick={onFirst}>
              Back to the first page
            </Button>
          }
        >
          The list changed since the page before this one was read.
        </NothingHere>
      </section>
    )

  if (filtered)
    return (
      <section className={cn(card, "flex py-10")}>
        <NothingHere
          title="No chat matches"
          action={
            <Button variant="outline" onClick={onClear}>
              Clear the search and filters
            </Button>
          }
        >
          Search looks at typed messages and replies, and at the last four or more digits of a
          contact.
        </NothingHere>
      </section>
    )

  return (
    <Empty className={cn(card, "py-16")}>
      <EmptyHeader>
        <EmptyMedia variant="brand">
          <ChatsCircleIcon aria-hidden="true" />
        </EmptyMedia>
        <EmptyTitle>No conversations yet</EmptyTitle>
        <EmptyDescription>
          Chats with the live workflows show here as soon as someone starts one.
        </EmptyDescription>
      </EmptyHeader>
      <EmptyContent>
        <Link to={routes.newLiveChat()} className={buttonVariants()}>
          Start a live web chat
        </Link>
      </EmptyContent>
    </Empty>
  )
}
