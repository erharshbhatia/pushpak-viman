/**
 * The test chat's state in plain words: the loop read once per chat
 * (`use-chat-loop.ts`), the conversation line ("Now: waiting for the customer at ‘Is this
 * your account?’ (inside Identify account)"), and the closing row in the chat itself
 * ("Finished: Ticket opened", or "The workflow stopped at ‘Tell update’ …" with "Open this
 * step"). Node ids, refs and traversal ids never show here.
 */
import { createContext, use, type ReactNode } from "react"
import { Link } from "react-router-dom"

import { outcomeLabel } from "@/entities/flow"
import type { GraphOverview, PreviewSession } from "@/shared/api/builder/dto"
import { cn } from "@/shared/lib/cn"
import type { JsonObject } from "@/shared/lib/json"

import type { ChatMessage } from "../../api/chat"
import { isEnded, type ChatState } from "../../model/chat-status"
import { plainReason, statusText } from "../../model/chat-status-words"
import { useChatLoop, type ChatLoop } from "../../model/use-chat-loop"
import { link as linkClass, muted, note } from "../chat-look"

const ChatLoopContext = createContext<ChatLoop | null>(null)

/** What `ChatLoopProvider` reads the loop from: `useChatLoop`'s arguments. */
interface ChatLoopProviderProps {
  previewId: string
  session: PreviewSession | null
  messages: readonly ChatMessage[]
  spec: JsonObject | null
  graphs: readonly GraphOverview[]
  children: ReactNode
}

/**
 * Runs `useChatLoop` once for a test chat and shares it with every part of the chat under it
 * (`useSharedChatLoop`), so the run is read and recorded once, not once per part.
 */
export function ChatLoopProvider({
  previewId,
  session,
  messages,
  spec,
  graphs,
  children,
}: ChatLoopProviderProps) {
  const loop = useChatLoop({ previewId, session, messages, spec, graphs })

  return <ChatLoopContext value={loop}>{children}</ChatLoopContext>
}

/** The test chat's loop from the nearest `ChatLoopProvider`. */
export function useSharedChatLoop(): ChatLoop {
  const loop = use(ChatLoopContext)

  if (!loop) throw new Error("useSharedChatLoop needs a ChatLoopProvider above it")

  return loop
}

/** A step by name, with the subgraph it sits inside: "‘Tell update’ (inside Identify account)". */
function placeWords(where: { name: string; inside: string | null }): string {
  const inside = where.inside ? ` (inside ${where.inside})` : ""

  return `‘${where.name}’${inside}`
}

function placeOf(state: ChatState): { graph: string | null; nodeId: string } | null {
  if (
    state.kind === "customer" ||
    state.kind === "event" ||
    state.kind === "timer" ||
    state.kind === "human"
  )
    return { graph: state.graph, nodeId: state.nodeId }

  if (state.kind === "failed" && state.nodeId) return { graph: state.graph, nodeId: state.nodeId }

  return null
}

/** The dot beside the conversation line, by what the chat is doing. */
const STATE_DOT = {
  none: "bg-gray-400",
  running: "bg-primary",
  customer: "bg-warning",
  event: "bg-warning",
  timer: "bg-warning",
  human: "bg-warning",
  finished: "bg-success",
  cancelled: "bg-gray-400",
  failed: "bg-danger",
} satisfies Record<ChatState["kind"], string>

/** The conversation line: where the chat is now, with a link to that step on the canvas. */
export function PlaceLine({
  loop,
  sourceLabel,
}: {
  loop: ChatLoop
  sourceLabel: (source: string) => string
}) {
  const place = placeOf(loop.state)
  const where = place ? loop.where(place.graph, place.nodeId) : null
  const link = place ? loop.linkOf(place.graph, place.nodeId) : null

  return (
    <div
      className="flex items-center gap-2 border-b border-border bg-gray-25 px-4 py-2.5 text-sm leading-[18px] text-text-secondary"
      data-testid="chat-place"
      data-state={loop.state.kind}
    >
      <span
        aria-hidden="true"
        className={cn("size-2 shrink-0 rounded-full", STATE_DOT[loop.state.kind])}
      />
      <span className="min-w-0 flex-1" data-testid="chat-status">
        <strong className="font-semibold text-text">{statusText(loop.state, sourceLabel)}</strong>
        {where && (
          <>
            {" "}
            at ‘{where.name}’
            {where.inside ? <span className={muted}> (inside {where.inside})</span> : null}
          </>
        )}
      </span>
      {link && (
        <>
          {" "}
          <Link to={link} data-testid="chat-place-open" className={cn(linkClass, "shrink-0")}>
            Open this step
          </Link>
        </>
      )}
    </div>
  )
}

/** The closing row in the chat: finished with its ending, or stopped with the reason. */
export function ChatEnd({ loop }: { loop: ChatLoop }) {
  const { state } = loop

  if (!isEnded(state)) return null

  if (state.kind === "failed") {
    const where = state.nodeId ? loop.where(state.graph, state.nodeId) : null
    const link = state.nodeId ? loop.linkOf(state.graph, state.nodeId) : null
    const at = where ? placeWords(where) : "a step"

    return (
      <div className={cn(note.danger, "self-stretch")} role="alert" data-testid="chat-failure">
        <strong className="font-semibold">
          {state.reason ? `The workflow stopped at ${at}.` : `Something went wrong at ${at}.`}
        </strong>
        {state.reason && <span> {plainReason(state.reason)}</span>}
        {link && (
          <>
            {" "}
            <Link to={link} data-testid="chat-failure-open" className={linkClass}>
              Open this step
            </Link>
          </>
        )}
      </div>
    )
  }

  const refusal = state.kind === "finished" ? loop.refusal : null
  const by = refusal ? loop.where(refusal.graph, refusal.nodeId) : null

  return (
    <output
      className="self-center rounded-full border border-border bg-surface px-3.5 py-1.5 text-center text-sm leading-[18px] text-text-secondary"
      data-testid="chat-end"
    >
      —{" "}
      {state.kind === "finished"
        ? `Finished: ${outcomeLabel(state.outcome)}`
        : "The conversation was cancelled"}{" "}
      —
      {refusal && by && (
        <span data-testid="chat-end-reason">
          {" "}
          because the system said “{refusal.label}” at ‘{by.name}’.
        </span>
      )}
    </output>
  )
}
