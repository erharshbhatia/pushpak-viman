/**
 * `ChatTransport`: how the chat page talks to one `ChatTarget`. The page, the feed reducer and the
 * trace only see this interface and the `/v1/chat` shapes (`ChatFeed`, `TurnResponse`), so a new
 * target is one more transport in `TRANSPORTS`, not a change to the page.
 *
 * - `orchestrator`: `/v1/chat`, the production orchestrator (active versions only).
 * - `version`, `draft`: a preview session (`/v1/builder/previews/{id}`). The
 *   session is created first (with its fixture, customer and start intent); the transport then
 *   talks to that one isolated world. Preview feeds are `/v1/chat` feeds whose `meta` adds
 *   `target_ref` and `node_id`, so the panel renders them unchanged.
 */
import type { BuilderApi } from "@/shared/api/builder/client"
import type { PreviewFeed, PreviewSession } from "@/shared/api/builder/dto"
import type { ApiResult } from "@/shared/api/builder/http"
import type { ChatTarget, ChatTargetKind } from "@/shared/config/chat-target"

import type { ChatApi, ChatFeed, TurnResponse } from "./chat"

/** Opening a conversation for a user key. */
export interface OpenRequest {
  userKey: string
  /** Start a new conversation instead of reopening the user's open one (`new: true`). */
  fresh: boolean
}

/** Exactly one of `text` or `button` (a choice's payload). */
export type TurnInput = { text: string; button?: undefined } | { button: string; text?: undefined }

/** Sending one turn under the page's message id. */
export type SendRequest = TurnInput & {
  userKey: string
  /** The page's unique id for this message; resending it is idempotent. */
  messageId: string
  /** The last turn id the page has seen; the answer holds the feed after it. */
  after: string | null
}

/** Reading the replies after a cursor. */
export interface PollRequest {
  userKey: string
  after: string | null
}

/** How the chat page talks to one target. */
export interface ChatTransport {
  readonly target: ChatTarget
  open(request: OpenRequest): Promise<ApiResult<ChatFeed>>
  send(request: SendRequest): Promise<ApiResult<TurnResponse>>
  /** Replies written in the background (timers, callbacks) since `after`. */
  poll(request: PollRequest): Promise<ApiResult<ChatFeed>>
}

/** The builder calls a preview transport makes. */
export type PreviewApi = Pick<
  BuilderApi,
  "openPreviewConversation" | "sendPreviewTurn" | "previewMessages"
>

/** The open preview a `version` or `draft` transport talks to. */
export interface PreviewBinding {
  api: PreviewApi
  previewId: string
  /** The feed the create call answered with (the opening reply, or the reply to `start`). */
  initial?: PreviewFeed
  /** Every turn answers with the session (turns left, stale, clock). */
  onSession?: (session: PreviewSession) => void
}

export interface TransportDeps {
  chat: ChatApi
  /** Needed by `version` and `draft` targets: the preview session to talk to. */
  preview?: PreviewBinding
}

type TransportFactory = (target: ChatTarget, deps: TransportDeps) => ChatTransport | string

/** The `orchestrator` target: `/v1/chat`, the production routing. */
export function orchestratorTransport(target: ChatTarget, { chat }: TransportDeps): ChatTransport {
  return {
    target,
    open: ({ userKey, fresh }) => chat.openSession({ user_key: userKey, new: fresh }),
    send: ({ userKey, messageId, after, text, button }) =>
      chat.sendTurn({
        user_key: userKey,
        message_id: messageId,
        after,
        ...(button !== undefined ? { button } : { text }),
      }),
    poll: ({ userKey, after }) => chat.readMessages({ userKey, after }),
  }
}

/** Why a version or draft target has no transport yet. */
export const NEEDS_PREVIEW =
  "Start a preview first: a version or a draft runs in its own preview world."

/**
 * A preview session's transport, or `NEEDS_PREVIEW` without one. The world has its own customer,
 * so `userKey` is unused.
 * - `open(fresh: false)`: the create call's feed the first time, then the conversation as it is
 *   (`GET …/messages`, which has no side effect); `open(fresh: true)` closes the conversation
 *   and starts a new one (`POST …/conversation {new: true}`).
 * - `send`: `POST …/turns` with the page's message id, so a retry is the same turn.
 * - `poll`: `GET …/messages?after=` (the world settles its timers and callbacks first).
 */
export function previewTransport(
  target: ChatTarget,
  { preview }: TransportDeps,
): ChatTransport | string {
  if (!preview) return NEEDS_PREVIEW

  const { api, previewId, onSession } = preview
  let initial = preview.initial

  return {
    target,
    open: ({ fresh }) => {
      if (fresh) return api.openPreviewConversation(previewId, true)

      const first = initial

      initial = undefined

      return first
        ? Promise.resolve({ ok: true, data: first, etag: null })
        : api.previewMessages({ previewId, after: null })
    },
    send: async ({ messageId, after, text, button }) => {
      const result = await api.sendPreviewTurn(previewId, {
        message_id: messageId,
        after,
        ...(button !== undefined ? { button } : { text }),
      })

      if (result.ok) onSession?.(result.data.session)

      return result
    },
    poll: ({ after }) => api.previewMessages({ previewId, after }),
  }
}

/** The transport of each target kind. */
const TRANSPORTS: Record<ChatTargetKind, TransportFactory> = {
  orchestrator: orchestratorTransport,
  version: previewTransport,
  draft: previewTransport,
}

/** A target's transport, or why it has none yet. */
export type TransportLookup = { ok: true; transport: ChatTransport } | { ok: false; reason: string }

/** The transport for a target, or why there is none. */
export function transportFor(target: ChatTarget, deps: TransportDeps): TransportLookup {
  const made = TRANSPORTS[target.kind](target, deps)

  return typeof made === "string" ? { ok: false, reason: made } : { ok: true, transport: made }
}
