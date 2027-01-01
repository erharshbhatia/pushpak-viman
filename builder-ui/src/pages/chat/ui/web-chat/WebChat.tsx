/** The chat itself: bubbles, choices, a typing state and the message box. */
import { ListIcon, PaperPlaneRightIcon } from "@phosphor-icons/react"
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react"

import { graphTitleFor as graphTitle } from "@/entities/flow"
import { useGraphs } from "@/shared/api/builder/queries"
import { cn } from "@/shared/lib/cn"
import { downloadText } from "@/shared/lib/download"
import { Button } from "@/shared/ui/button"
import { ErrorAlert } from "@/shared/ui/error-details"
import { Input } from "@/shared/ui/input"

import type { SavedChat } from "../../api/chat"
import type { ChatTransport, TurnInput } from "../../api/transport"
import { traceRows } from "../../model/conversation-trace"
import { transcriptFile } from "../../model/history/transcript-file"
import { useChatSession } from "../../model/use-chat-session"
import { note } from "../chat-look"
import { MessageView, PendingView } from "../MessageView"
import { replyLink } from "../ReplyLink"
import { TracePanel } from "../TracePanel"
import { ChatScreen } from "./ChatScreen"
import { SaveDialog } from "./SaveDialog"

/** The engine's menu keyword (conversation/shortcuts.py). */
const MENU_KEYWORD = "menu"

/** Who a chat runs as: the name shown, and the key the engine knows them by (never shown). */
export interface ChatAs {
  name: string
  userKey: string
}

/** Each reply links to its exact version, so no workflow's live version is looked up. */
const noActiveVersion = () => null

export function WebChat({
  transport,
  as,
  onChangeCustomer,
}: {
  transport: ChatTransport
  as: ChatAs
  onChangeCustomer: () => void
}) {
  const session = useChatSession(transport, as.userKey)
  const graphs = useGraphs().data ?? []
  const [text, setText] = useState("")
  const [picked, setPicked] = useState<ReadonlySet<string>>(new Set())
  const [tracing, setTracing] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState<SavedChat | null>(null)
  const scroller = useRef<HTMLDivElement>(null)
  const box = useRef<HTMLInputElement>(null)
  const opened = useRef(false)
  const followedRef = useRef<string | null>(null)
  const { feed, phase, open: openSession } = session
  const open = phase === "open"
  const conversationId = feed.conversationId
  const rows = useMemo(() => traceRows(feed.messages), [feed.messages])

  // One new conversation per mount, whatever re-renders (or a development double mount) do.
  useEffect(() => {
    if (opened.current) return

    opened.current = true
    void openSession(true)
  }, [openSession])

  // The newest message stays in view.
  const followed = `${feed.messages.length}/${feed.pending.length}/${session.sending}`

  useEffect(() => {
    const el = scroller.current

    if (!el || followedRef.current === followed) return

    followedRef.current = followed
    el.scrollTop = el.scrollHeight
  }, [followed])

  // Ready to type as soon as the chat is open.
  useEffect(() => {
    if (open) box.current?.focus()
  }, [open])

  const send = (input: TurnInput, shown: string) => void session.send(input, shown)
  const submit = (event: FormEvent) => {
    event.preventDefault()
    const typed = text.trim()

    if (!typed || !open) return

    setText("")
    send({ text: typed }, typed)
  }
  const startAgain = () => {
    setSaved(null)
    setPicked(new Set())
    void session.open(true)
  }
  const download = (id: string) =>
    downloadText(
      transcriptFile({
        conversationId: id,
        facts: [["Customer", as.name]],
        messages: feed.messages,
        now: new Date(),
      }),
    )

  return (
    <>
      <ChatScreen
        title="Assistant"
        facts={`Chatting as ${as.name}`}
        scroller={scroller}
        actions={
          <>
            <Button variant="ghost" size="sm" onClick={onChangeCustomer}>
              Change customer
            </Button>
            <Button
              variant="outline"
              size="sm"
              disabled={phase === "opening"}
              title="Close this chat and start again, as the same customer"
              onClick={startAgain}
            >
              Start again
            </Button>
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
            <Button
              variant="outline"
              size="sm"
              disabled={!conversationId || feed.messages.length === 0}
              onClick={() => conversationId && download(conversationId)}
            >
              Download
            </Button>
            <Button
              size="sm"
              disabled={!conversationId || feed.messages.length === 0}
              onClick={() => setSaving(true)}
            >
              {saved ? "Saved · Save again" : "Save & share"}
            </Button>
          </>
        }
        trace={
          tracing ? (
            <TracePanel
              rows={rows}
              activeOf={noActiveVersion}
              graphLink={replyLink}
              titleOf={(id) => graphTitle(graphs, id)}
            />
          ) : null
        }
        footer={
          <form
            onSubmit={submit}
            className="shrink-0 border-t border-border bg-surface"
            autoComplete="off"
          >
            <div className="mx-auto flex max-w-[760px] items-center gap-2 px-5 py-3">
              <Button
                variant="ghost"
                size="icon"
                aria-label="Main menu"
                title="Main menu"
                disabled={!open}
                onClick={() => send({ text: MENU_KEYWORD }, MENU_KEYWORD)}
              >
                <ListIcon aria-hidden="true" />
              </Button>
              <Input
                ref={box}
                aria-label="Message"
                placeholder={open ? "Type your message…" : "Opening the chat…"}
                value={text}
                maxLength={4000}
                disabled={!open}
                onChange={(event) => setText(event.target.value)}
                className="font-regular"
              />
              <Button type="submit" size="icon" aria-label="Send" disabled={!open || !text.trim()}>
                <PaperPlaneRightIcon aria-hidden="true" />
              </Button>
            </div>
          </form>
        }
      >
        <div
          role="log"
          aria-live="polite"
          aria-label="Conversation"
          data-testid="web-chat-messages"
          className="mx-auto flex w-full max-w-[760px] flex-col gap-3.5 px-5 py-6"
        >
          {session.openError && (
            <div className="flex flex-col items-start gap-2">
              <ErrorAlert error={session.openError} title="Could not open the chat" />
              <Button variant="outline" size="sm" onClick={startAgain}>
                Try again
              </Button>
            </div>
          )}
          {feed.messages.map((message) => (
            <MessageView
              key={message.id}
              message={message}
              canChoose={open && !session.sending && !picked.has(message.id)}
              onChoose={(payload, label) => {
                setPicked((before) => new Set(before).add(message.id))
                send({ button: payload }, label)
              }}
            />
          ))}
          {feed.pending.map((turn) => (
            <PendingView
              key={turn.messageId}
              turn={turn}
              onRetry={(failed) => void session.retry(failed)}
            />
          ))}
          {(session.sending || phase === "opening") && <Typing />}
          {session.pollError && (
            <output className={note.warning}>
              New replies could not be read ({session.pollError.detail}). Trying again…
            </output>
          )}
        </div>
      </ChatScreen>
      {conversationId && (
        <SaveDialog
          open={saving}
          onOpenChange={setSaving}
          conversationId={conversationId}
          saved={saved}
          messages={feed.messages.length}
          onSaved={setSaved}
        />
      )}
    </>
  )
}

const DOT = "size-1.5 animate-bounce rounded-full bg-gray-400 motion-reduce:animate-none"

/** The assistant is writing. */
function Typing() {
  return (
    <div
      data-testid="typing"
      className="flex w-fit items-center gap-1 self-start rounded-[14px] rounded-bl-[4px] border border-border bg-surface px-3.5 py-3"
    >
      <span className="sr-only">Assistant is typing</span>
      <span aria-hidden="true" className={cn(DOT, "[animation-delay:-0.3s]")} />
      <span aria-hidden="true" className={cn(DOT, "[animation-delay:-0.15s]")} />
      <span aria-hidden="true" className={DOT} />
    </div>
  )
}
