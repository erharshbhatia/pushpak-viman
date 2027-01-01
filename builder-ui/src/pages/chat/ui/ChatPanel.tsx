/**
 * The preview conversation over one transport: where it is now, the messages, the composer, and the
 * trace column. Mount with `key={userKey + target}`.
 *
 * A preview also passes `controls` (the mock world's controls, which merge their feeds
 * into this conversation), `graphLink` (the exact version or draft a reply came from) and
 * `onTraversal` (the traversal report), and opens the conversation on mount (`autoOpen`).
 * A preview's conversation line is its own (`renderPlaceLine`: where the chat is now,
 * in plain words), `renderFooter` closes the conversation in the chat itself (finished, or
 * stopped with the reason), and `onSent` hears every customer turn (the chat's recording). A
 * preview draws its session bar and test controls above both columns (`renderTop`), with the conversation's own buttons in it.
 */
import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react"

import { graphTitleFor as graphTitle } from "@/entities/flow"
import type { GraphOverview } from "@/shared/api/builder/dto"
import { cn } from "@/shared/lib/cn"
import { Badge } from "@/shared/ui/badge"
import { Button } from "@/shared/ui/button"
import { ErrorAlert } from "@/shared/ui/error-details"
import { Input } from "@/shared/ui/input"

import type { ChatTransport, TurnInput } from "../api/transport"
import { traceRows, type TraceRow } from "../model/conversation-trace"
import { useChatSession, type ChatSession, type SessionPhase } from "../model/use-chat-session"
import { card, muted, note } from "./chat-look"
import { MessageView, PendingView } from "./MessageView"
import { TracePanel, type ActiveVersionOf } from "./TracePanel"

/** The engine's default menu keyword (conversation/shortcuts.py): a menu without a model call. */
const MENU_KEYWORD = "menu"

/** One test conversation: its messages, the message box and the trace. */
export function ChatPanel({
  transport,
  userKey,
  graphs,
  autoOpen = false,
  renderTop,
  graphLink,
  onTraversal,
  renderPlaceLine,
  renderFooter,
  onSent,
  onNewConversation,
  renderAside,
  renderWrapper,
}: {
  transport: ChatTransport
  userKey: string
  graphs: readonly GraphOverview[]
  /** Open (reopen) the conversation on mount. */
  autoOpen?: boolean
  /**
   * Above both columns, with the session and the conversation's own buttons (previews: the
   * session bar and the mock world's controls). Without it the buttons head the conversation.
   */
  renderTop?: (session: ChatSession, toolbar: ReactNode) => ReactNode
  /** How a trace row names its graph (default: the graph's active version). */
  graphLink?: (row: TraceRow) => ReactNode
  onTraversal?: (traversalId: string) => void
  /** The conversation line: where the chat is now, in plain words. */
  renderPlaceLine: (session: ChatSession) => ReactNode
  /** Shown after the last message (previews: the end of the conversation, or why it stopped). */
  renderFooter?: (session: ChatSession) => ReactNode
  /** Every customer turn the panel sends (text or a tapped choice). */
  onSent?: (input: TurnInput, shown: string) => void
  /** The conversation started again (a new one replaces it). */
  onNewConversation?: () => void
  /** Shown above the trace (previews: the run on the graph). */
  renderAside?: (session: ChatSession) => ReactNode
  /** Wraps the whole panel, with its session (previews: one owner of the chat's status). */
  renderWrapper?: (session: ChatSession, panel: ReactNode) => ReactNode
}) {
  const session = useChatSession(transport, userKey)
  const { feed, phase, open: openSession } = session

  const [text, setText] = useState("")
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set())
  const log = useRef<HTMLDivElement>(null)
  const followedRef = useRef<string | null>(null)
  const composer = useRef<HTMLFormElement>(null)
  const composerShown = useRef(false)
  const opened = useRef(false)

  const rows = useMemo(() => traceRows(feed.messages), [feed.messages])
  const activeById = useMemo(() => activeVersions(graphs), [graphs])
  const activeOf: ActiveVersionOf = (graphId) => activeById.get(graphId)
  const open = phase === "open"
  const hasMessages = feed.messages.length > 0
  // A message or a pending one added, or a pending one settled: the list follows.
  const followed = `${feed.messages.length}/${feed.pending.length}`

  // Only the message list follows a new message; scrolling the page with it would jump the page
  // up and push the message box out of view.
  useEffect(() => {
    const el = log.current

    if (!el || followedRef.current === followed) return

    followedRef.current = followed
    el.scrollTop = el.scrollHeight
  }, [followed])

  // Once the conversation shows, the message box is brought into view (only as far as needed).
  useEffect(() => {
    if (!hasMessages || composerShown.current) return

    composerShown.current = true
    composer.current?.scrollIntoView({ block: "nearest" })
  }, [hasMessages])

  useEffect(() => {
    if (!autoOpen || opened.current) return

    opened.current = true
    void openSession(false)
  }, [autoOpen, openSession])

  const submit = (event: FormEvent) => {
    event.preventDefault()
    const typed = text.trim()

    if (!typed || !open) return

    setText("")
    onSent?.({ text: typed }, typed)
    void session.send({ text: typed }, typed)
  }
  const choose = (messageId: string) => (payload: string, label: string) => {
    setPicked((before) => new Set(before).add(messageId))
    onSent?.({ button: payload }, label)
    void session.send({ button: payload }, label)
  }

  const trace = (
    <TracePanel
      rows={rows}
      activeOf={activeOf}
      graphLink={graphLink}
      onTraversal={onTraversal}
      titleOf={(id) => graphTitle(graphs, id)}
    />
  )

  const toolbar = (
    <div className="flex flex-wrap items-center gap-2">
      <span data-testid="chat-phase" title={feed.conversationId ?? undefined}>
        <Badge variant={open ? "brand" : "neutral"} dot={open}>
          {phaseLabel(phase)}
        </Badge>
      </span>
      <Button
        variant="outline"
        size="sm"
        disabled={phase === "opening"}
        title="Close this conversation and start again from the beginning, as the same customer"
        onClick={() => {
          onNewConversation?.()
          void session.open(true)
        }}
      >
        Start again (same customer)
      </Button>
    </div>
  )

  const panel = (
    <div className="flex flex-col gap-4">
      {renderTop?.(session, toolbar)}
      <div className="flex flex-col items-start gap-4 lg:flex-row">
        <section
          className={cn(card, "flex w-full min-w-0 flex-1 flex-col overflow-hidden")}
          aria-label="Conversation"
        >
          {renderTop ? null : <div className="border-b border-border px-4 py-2.5">{toolbar}</div>}
          {renderPlaceLine(session)}
          {session.openError || session.pollError || session.notice ? (
            <div className="flex flex-col gap-2 border-b border-border px-4 py-3">
              {session.openError && (
                <ErrorAlert error={session.openError} title="Could not open the conversation" />
              )}
              {session.pollError && (
                <output className={note.warning}>
                  Background replies: the last poll failed ({session.pollError.detail}); retrying.
                </output>
              )}
              {session.notice && <output className={note.warning}>{session.notice}</output>}
            </div>
          ) : null}
          <div
            ref={log}
            className="flex h-[56vh] min-h-[320px] flex-col gap-3.5 overflow-y-auto bg-canvas px-5 py-5"
            data-testid="chat-messages"
            role="log"
            aria-live="polite"
          >
            {feed.messages.length === 0 && feed.pending.length === 0 && (
              <p className={cn(muted, "text-sm leading-sm")}>
                {open ? "No messages yet." : "Open a conversation to see the opening reply."}
              </p>
            )}
            {feed.messages.map((m) => (
              <MessageView
                key={m.id}
                message={m}
                canChoose={open && !picked.has(m.id)}
                onChoose={choose(m.id)}
              />
            ))}
            {feed.pending.map((p) => (
              <PendingView
                key={p.messageId}
                turn={p}
                onRetry={(turn) => void session.retry(turn)}
              />
            ))}
            {session.sending && (
              <div className={cn(muted, "text-sm leading-sm")}>waiting for the reply…</div>
            )}
            {renderFooter?.(session)}
          </div>
          <form
            ref={composer}
            className="flex items-center gap-2 border-t border-border px-4 py-3"
            onSubmit={submit}
          >
            <Input
              aria-label="Message"
              placeholder={composerHint({ open, opening: phase === "opening" })}
              value={text}
              maxLength={4000}
              disabled={!open}
              onChange={(e) => setText(e.target.value)}
              className="font-regular"
            />
            <Button type="submit" disabled={!open || !text.trim()}>
              Send
            </Button>
            <Button
              variant="outline"
              disabled={!open}
              title="Ask for the main menu"
              onClick={() => {
                onSent?.({ text: MENU_KEYWORD }, MENU_KEYWORD)
                void session.send({ text: MENU_KEYWORD }, MENU_KEYWORD)
              }}
            >
              Send “{MENU_KEYWORD}”
            </Button>
          </form>
        </section>
        <div className="flex w-full min-w-0 flex-col gap-4 lg:w-[460px] lg:shrink-0">
          {renderAside?.(session)}
          {trace}
        </div>
      </div>
    </div>
  )

  return renderWrapper ? renderWrapper(session, panel) : panel
}

/** Each graph's active version by id (the first entry for an id, as a search of the list finds). */
function activeVersions(graphs: readonly GraphOverview[]): Map<string, number | null | undefined> {
  const out = new Map<string, number | null | undefined>()

  for (const g of graphs) if (!out.has(g.graph_id)) out.set(g.graph_id, g.active)

  return out
}

/** The conversation badge: opening, open, or not open yet. */
function phaseLabel(phase: SessionPhase): string {
  if (phase === "opening") return "Opening…"

  return phase === "open" ? "Conversation open" : "Not open"
}

interface ComposerHintInput {
  open: boolean
  opening: boolean
}

/** The composer's hint: type, wait for it to open, or open it first. */
function composerHint({ open, opening }: ComposerHintInput): string {
  if (open) return "Type as the customer…"

  return opening ? "Opening the conversation…" : "Open a conversation first"
}
