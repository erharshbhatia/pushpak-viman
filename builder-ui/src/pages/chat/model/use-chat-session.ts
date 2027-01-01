/**
 * One test conversation over a `ChatTransport`: open (or start a new one), send text or a choice,
 * and poll for background replies every `POLL_MS`. Failures are values in
 * the state, never thrown. Mount it with a `key` of the user key and target, so changing either
 * starts from an empty feed.
 */
import { useCallback, useEffect, useReducer, useRef, useState } from "react"

import type { ApiError } from "@/shared/api/builder/errors"
import type { ApiResult } from "@/shared/api/builder/http"

import type { ChatFeed, TurnResponse } from "../api/chat"
import type { ChatTransport, TurnInput } from "../api/transport"
import { EMPTY_FEED, feedReducer, newMessageId, type FeedState, type PendingTurn } from "./feed"

/** How often an open conversation reads background replies. */
export const POLL_MS = 1500

/** Not open yet, opening, or accepting messages. */
export type SessionPhase = "idle" | "opening" | "open"

/** One test conversation: its feed and state, and the calls that drive it. */
export interface ChatSession {
  phase: SessionPhase
  feed: FeedState
  openError: ApiError | null
  pollError: ApiError | null
  /** The last turn's note: queued behind another worker, or a duplicate of an earlier send. */
  notice: string | null
  sending: boolean
  open: (fresh: boolean) => Promise<void>
  send: (input: TurnInput, shown: string) => Promise<void>
  retry: (turn: PendingTurn) => Promise<void>
  /** Merge a feed that came from elsewhere (a preview's mock event or clock move). */
  receive: (feed: ChatFeed) => void
  /** The last turn id the page has seen (sent as `after` by controls that answer with a feed). */
  cursor: () => string | null
}

/** A turn's note: queued behind another worker, a duplicate of an earlier send, or none. */
function noticeOf(answer: TurnResponse): string | null {
  if (answer.queued) return "Queued behind another turn; the reply arrives with the next poll."

  return answer.duplicate
    ? "The backend had this message already and returned its stored reply."
    : null
}

interface SendWithIdInput {
  input: TurnInput
  shown: string
  messageId: string
}

/** A test conversation over `transport` as `userKey`. */
export function useChatSession(transport: ChatTransport, userKey: string): ChatSession {
  const [feed, dispatch] = useReducer(feedReducer, EMPTY_FEED)
  const [phase, setPhase] = useState<SessionPhase>("idle")
  const [openError, setOpenError] = useState<ApiError | null>(null)
  const [pollError, setPollError] = useState<ApiError | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [inFlight, setInFlight] = useState(0)
  /** Each open starts a generation; answers from an older one are dropped. */
  const generation = useRef(0)
  const cursor = useRef<string | null>(null)
  const busy = useRef(0)
  const polling = useRef(false)
  const phaseRef = useRef<SessionPhase>("idle")

  const movePhase = useCallback((next: SessionPhase) => {
    phaseRef.current = next
    setPhase(next)
  }, [])

  useEffect(() => {
    cursor.current = feed.cursor
  }, [feed.cursor])

  const open = useCallback(
    async (fresh: boolean) => {
      const mine = ++generation.current

      dispatch({ type: "reset" })
      cursor.current = null
      movePhase("opening")
      setOpenError(null)
      setPollError(null)
      setNotice(null)
      const result = await transport.open({ userKey, fresh })

      if (mine !== generation.current) return

      if (result.ok) {
        cursor.current = result.data.cursor
        dispatch({ type: "opened", feed: result.data })
        movePhase("open")
      } else {
        setOpenError(result.error)
        movePhase("idle")
      }
    },
    [transport, userKey, movePhase],
  )

  const sendWithId = useCallback(
    async ({ input, shown, messageId }: SendWithIdInput) => {
      if (phaseRef.current !== "open") return

      const mine = generation.current

      dispatch({ type: "sending", turn: { ...input, messageId, shown } })
      busy.current += 1
      setInFlight((n) => n + 1)

      try {
        const result = await transport.send({ ...input, userKey, messageId, after: cursor.current })

        if (mine !== generation.current) return

        if (!result.ok) {
          dispatch({ type: "failed", messageId, error: result.error })

          return
        }

        dispatch({ type: "received", feed: result.data })
        setNotice(noticeOf(result.data))
      } finally {
        busy.current -= 1
        setInFlight((n) => n - 1)
      }
    },
    [transport, userKey],
  )

  const send = useCallback(
    (input: TurnInput, shown: string) => sendWithId({ input, shown, messageId: newMessageId() }),
    [sendWithId],
  )
  // The same message id again: the backend answers a retried message once.
  const retry = useCallback(
    (turn: PendingTurn) =>
      sendWithId({
        input: turn.button !== undefined ? { button: turn.button } : { text: turn.text },
        shown: turn.shown,
        messageId: turn.messageId,
      }),
    [sendWithId],
  )

  const receive = useCallback((more: ChatFeed) => dispatch({ type: "received", feed: more }), [])
  const currentCursor = useCallback(() => cursor.current, [])

  useEffect(() => {
    if (phase !== "open") return undefined

    const timer = window.setInterval(() => {
      if (busy.current > 0 || polling.current) return

      const mine = generation.current
      const settle = (result: ApiResult<ChatFeed>) => {
        if (mine !== generation.current || busy.current > 0 || phaseRef.current !== "open") return

        if (result.ok) {
          dispatch({ type: "received", feed: result.data })
          setPollError(null)
        } else setPollError(result.error)
      }

      polling.current = true
      void transport
        .poll({ userKey, after: cursor.current })
        .then(settle)
        .finally(() => {
          polling.current = false
        })
    }, POLL_MS)

    return () => window.clearInterval(timer)
  }, [phase, transport, userKey])

  return {
    phase,
    feed,
    openError,
    pollError,
    notice,
    sending: inFlight > 0,
    open,
    send,
    retry,
    receive,
    cursor: currentCursor,
  }
}
