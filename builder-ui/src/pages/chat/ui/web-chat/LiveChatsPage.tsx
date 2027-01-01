/** `/live-chat`: the chats saved with a view-only link, and "Start chat" for a new one. */
import { ChatsTeardropIcon, MagnifyingGlassIcon, PlusIcon } from "@phosphor-icons/react"
import { useState } from "react"
import { Link } from "react-router-dom"

import { shortDate } from "@/entities/flow"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import { routes } from "@/shared/config/routes"
import { useSidebarRail } from "@/shared/hooks/use-sidebar-rail"
import { cn } from "@/shared/lib/cn"
import { Button, buttonVariants } from "@/shared/ui/button"
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "@/shared/ui/empty"
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/shared/ui/input-group"
import {
  PageActions,
  PageDescription,
  PageHeader,
  PageHeading,
  PageTitle,
} from "@/shared/ui/page-header"

import type { SavedChat } from "../../api/chat"
import { useSavedChats } from "../../api/history-queries"
import { card } from "../chat-look"
import { LoadingRows } from "../LoadingRows"
import { LoadFailed } from "../PageProblem"
import { SavedChatDialogs, type SavedChatAction } from "./SavedChatDialogs"
import { CopyLinkButton } from "./ShareLink"

export function LiveChatsPage() {
  useSidebarRail()

  const saved = useSavedChats()
  const [search, setSearch] = useState("")
  const [action, setAction] = useState<SavedChatAction | null>(null)
  const items = saved.data?.items ?? []
  const wanted = search.trim().toLowerCase()
  const shown = items.filter((chat) => chat.name.toLowerCase().includes(wanted))

  return (
    <>
      <PageHeader>
        <PageHeading>
          <div className="flex items-center gap-2">
            <PageTitle>Live web chat</PageTitle>
            <HelpLink
              to={helpRef.topic({ topic: TOPICS.liveChat })}
              label="live web chats"
              testId="help-live-chat"
            />
          </div>
          <PageDescription>
            Chat with the live workflows as a customer sees them, and share the chats you save with
            a view-only link.
          </PageDescription>
        </PageHeading>
        <PageActions>
          <StartChat />
        </PageActions>
      </PageHeader>
      {saved.isPending ? <LoadingRows label="Loading the saved chats" /> : null}
      {saved.isError && !saved.data ? (
        <section className={cn(card, "flex")}>
          <LoadFailed
            title="Could not load the saved chats"
            error={saved.error}
            retrying={saved.isFetching}
            onRetry={() => void saved.refetch()}
          />
        </section>
      ) : null}
      {saved.data && items.length === 0 ? <NoSavedChats /> : null}
      {items.length > 0 ? (
        <section aria-label="Saved chats" className={cn(card, "overflow-hidden")}>
          <search className="flex items-center gap-3 px-5 py-3">
            <InputGroup className="h-8 max-w-[300px]">
              <InputGroupAddon>
                <MagnifyingGlassIcon aria-hidden="true" />
              </InputGroupAddon>
              <InputGroupInput
                type="search"
                placeholder="Search by name"
                aria-label="Search saved chats by name"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            </InputGroup>
            <output className="ml-auto text-xs leading-xs text-text-tertiary tabular-nums">
              {shown.length} of {items.length}
            </output>
          </search>
          <div className="overflow-x-auto">
            <table className="w-full min-w-[820px] text-left" aria-label="Saved chats">
              <thead>
                <tr className="h-9 border-y border-border bg-gray-25 text-xs leading-xs font-medium text-text-tertiary">
                  <th scope="col" className="px-5 font-medium">
                    Name
                  </th>
                  <th scope="col" className="w-[100px] px-3 font-medium">
                    Messages
                  </th>
                  <th scope="col" className="w-[150px] px-3 font-medium">
                    Last saved
                  </th>
                  <th scope="col" className="w-[290px] px-5 text-right font-medium">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {shown.length === 0 ? (
                  <tr>
                    <td
                      colSpan={4}
                      className="px-5 py-8 text-center text-sm leading-sm text-text-secondary"
                    >
                      No saved chat has “{search.trim()}” in its name.
                    </td>
                  </tr>
                ) : null}
                {shown.map((chat) => (
                  <SavedRow key={chat.id} chat={chat} onAction={setAction} />
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}
      <SavedChatDialogs action={action} onClose={() => setAction(null)} />
    </>
  )
}

function SavedRow({
  chat,
  onAction,
}: {
  chat: SavedChat
  onAction: (action: SavedChatAction) => void
}) {
  return (
    <tr
      data-testid="saved-chat-row"
      className="h-12 border-b border-border text-sm leading-[20px] last:border-b-0"
    >
      <td className="max-w-0 px-5">
        <Link
          to={routes.savedChat(chat.id)}
          className="block truncate font-medium text-text hover:text-primary hover:underline"
        >
          {chat.name}
        </Link>
      </td>
      <td className="px-3 text-text-secondary tabular-nums">{chat.messages}</td>
      <td className="px-3 text-text-secondary tabular-nums">{shortDate(chat.updated_at)}</td>
      <td className="px-5">
        <span className="flex items-center justify-end gap-1.5">
          <CopyLinkButton token={chat.share_token} name={chat.name} />
          <Button
            variant="ghost"
            size="sm"
            aria-label={`Rename ${chat.name}`}
            onClick={() => onAction({ kind: "rename", chat })}
          >
            Rename
          </Button>
          <Button
            variant="destructive-ghost"
            size="sm"
            aria-label={`Delete ${chat.name}`}
            onClick={() => onAction({ kind: "delete", chat })}
          >
            Delete
          </Button>
        </span>
      </td>
    </tr>
  )
}

function NoSavedChats() {
  return (
    <Empty className={cn(card, "py-16")}>
      <EmptyHeader>
        <EmptyMedia variant="brand">
          <ChatsTeardropIcon aria-hidden="true" />
        </EmptyMedia>
        <EmptyTitle>No saved chats yet</EmptyTitle>
        <EmptyDescription>
          Start a chat and save it to keep it here with a view-only link.
        </EmptyDescription>
      </EmptyHeader>
      <EmptyContent>
        <StartChat />
      </EmptyContent>
    </Empty>
  )
}

function StartChat() {
  return (
    <Link to={routes.newLiveChat()} className={cn(buttonVariants(), "pr-3.5 pl-3")}>
      <PlusIcon aria-hidden="true" />
      Start chat
    </Link>
  )
}
