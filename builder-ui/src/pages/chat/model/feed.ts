/**
 * The chat page's conversation state, as a pure reducer over `/v1/chat` feeds.
 *
 * - Messages are kept once each, by id (the turn id): a feed may repeat what the page has (an
 *   aged-out cursor returns the whole window, a slow poll answers after a turn), so merging is
 *   idempotent.
 * - Turn ids are UUIDv7, time-ordered as text, so messages sort by id and the cursor only moves
 *   forward, whichever answer arrives last.
 * - What the tester sent shows at once as a pending turn, keyed by its message id, and leaves the
 *   pending list when the feed carries the inbound turn with that `message_id`. A failed send
 *   keeps its message id, so a retry is the same message to the backend.
 * - A feed of another conversation (a poll that left before "New conversation") is ignored.
 */
import type { ApiError } from "@/shared/api/builder/errors"
import { randomUuid } from "@/shared/lib/random-uuid"
import { unreachable } from "@/shared/lib/unreachable"

import type { ChatFeed, ChatMessage } from "../api/chat"
import type { TurnInput } from "../api/transport"

/** A turn the page sends: what the tester typed or tapped, under the page's message id. */
export type OutgoingTurn = TurnInput & {
  messageId: string
  /** What the bubble shows: the typed text or the tapped choice's label. */
  shown: string
}

/** A sent turn the feed does not carry yet: on its way, or failed with its error. */
export type PendingTurn = OutgoingTurn & {
  status: "sending" | "failed"
  error?: ApiError
}

/** The conversation the page holds: messages by id, the cursor and the turns still pending. */
export interface FeedState {
  conversationId: string | null
  cursor: string | null
  messages: ChatMessage[]
  pending: PendingTurn[]
}

/** What changes the feed: a reset, an answer, a send or a failed send. */
export type FeedAction =
  | { type: "reset" }
  /** The answer to opening a session: the feed starts over from it. */
  | { type: "opened"; feed: ChatFeed }
  /** A turn's answer or a poll's: merged in. */
  | { type: "received"; feed: ChatFeed }
  | { type: "sending"; turn: OutgoingTurn }
  | { type: "failed"; messageId: string; error: ApiError }

/** No conversation yet. */
export const EMPTY_FEED: FeedState = {
  conversationId: null,
  cursor: null,
  messages: [],
  pending: [],
}

/** The feed after an action (pure). */
export function feedReducer(state: FeedState, action: FeedAction): FeedState {
  switch (action.type) {
    case "reset":
      return EMPTY_FEED
    case "opened":
      return merge({ ...EMPTY_FEED, conversationId: action.feed.conversation_id }, action.feed)
    case "received":
      if (state.conversationId !== null && action.feed.conversation_id !== state.conversationId)
        return state

      return merge(state, action.feed)
    case "sending": {
      const others = state.pending.filter((p) => p.messageId !== action.turn.messageId)
      const sending: PendingTurn = { ...action.turn, status: "sending" }

      return { ...state, pending: [...others, sending] }
    }

    case "failed":
      return {
        ...state,
        pending: state.pending.map((p) =>
          p.messageId === action.messageId ? { ...p, status: "failed", error: action.error } : p,
        ),
      }
    default:
      return unreachable(action)
  }
}

interface MergeMessagesInput<M extends { id: string }> {
  messages: readonly M[]
  more: readonly M[]
}

/** `messages` with `more` merged in, once each by id (a later copy wins), in id order. */
export function mergeMessages<M extends { id: string }>({
  messages,
  more,
}: MergeMessagesInput<M>): M[] {
  const byId = new Map(messages.map((m) => [m.id, m]))

  for (const message of more) byId.set(message.id, message)

  return [...byId.values()].toSorted((a, b) => compareIds(a.id, b.id))
}

function merge(state: FeedState, feed: ChatFeed): FeedState {
  const messages = mergeMessages({ messages: state.messages, more: feed.messages })
  const delivered = new Set(
    messages.flatMap((m) => (m.direction === "in" && m.message_id ? [m.message_id] : [])),
  )

  return {
    conversationId: state.conversationId ?? feed.conversation_id,
    cursor: laterCursor(state.cursor, feed.cursor),
    messages,
    pending: state.pending.filter((p) => !delivered.has(p.messageId)),
  }
}

/**
 * UUIDv7 text order is time order (fixed-width lowercase hex). The backend orders a feed by
 * `created_at, turn_id`; both come from the injected clock and id generator of one turn, so the
 * orders agree unless clocks disagree across workers (a cosmetic difference: nothing is lost,
 * since merging is by id and a stale cursor returns the whole window).
 */
export function compareIds(a: string, b: string): number {
  const x = a.toLowerCase()
  const y = b.toLowerCase()

  if (x < y) return -1

  return x > y ? 1 : 0
}

/** The later of two cursors (null: none yet). */
export function laterCursor(a: string | null, b: string | null): string | null {
  if (a === null) return b

  if (b === null) return a

  return compareIds(a, b) >= 0 ? a : b
}

/** A unique message id for a turn the page sends (`ui-` + a random UUID). */
export function newMessageId(random: () => string = randomUuid): string {
  return `ui-${random()}`
}
