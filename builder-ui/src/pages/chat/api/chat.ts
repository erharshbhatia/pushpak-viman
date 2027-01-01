import { ApiError, BAD_RESPONSE, HTTP_ERROR, NETWORK } from "@/shared/api/builder/errors"
import type { ApiResult, FetchLike } from "@/shared/api/builder/http"
import type { ResponseCheck } from "@/shared/api/wire-schema"
import { isArray, isObject } from "@/shared/lib/guards"

/**
 * The typed client for the `web` channel's chat API, `/v1/chat` (engine/entrypoints/api/chat.py):
 * the orchestrator a tester talks to. Types come from engine-api's OpenAPI
 * (`chat-schema.d.ts`, `node scripts/gen-chat-api.mjs`).
 *
 * Kept apart from the builder client (`client.ts`, `operations.ts`): `/v1/chat` is not a builder
 * operation, so the builder API coverage test is unaffected, and no `X-Builder-Client` header is
 * sent. Like the builder client it never throws: every call returns an `ApiResult`.
 *
 * - `openSession` → `POST /sessions {user_key, new}`: the conversation's feed, opening reply included.
 * - `sendTurn` → `POST /turns {user_key, message_id, text | button, after}`: the feed after `after`.
 *   A retried `message_id` returns the stored reply (`duplicate: true`).
 * - `readMessages` → `GET /messages?user_key=&after=`: background replies; 404 without an open
 *   conversation.
 *
 * Reading chats back and saving them (engine/entrypoints/api/chat_history.py):
 * - `conversations`, `conversation` → `GET /conversations`, `GET /conversations/{id}`.
 * - `savedChats`, `savedChat`, `saveChat`, `renameSavedChat`, `deleteSavedChat` → `/saved`. Saving
 *   a chat again moves its link on to the latest message and keeps the link.
 * - `sharedChat` → `GET /shared/{token}`: the words only; 404 when the link is not active.
 */
import type { components } from "./chat-schema"
import { isChatSchema } from "./chat-schema-wire"

type Schemas = components["schemas"]

export type ChatFeed = Schemas["ChatFeed"]
export type ChatMessage = Schemas["ChatMessage"]
export type ChatLinkCard = Schemas["LinkCard"]
/** How a reply's turn was bound (the trace reads it). */
export type MessageMeta = Schemas["MessageMeta"]
/** The body that opens a conversation. */
export type SessionRequest = Schemas["SessionRequest"]
/** The body that sends one customer turn. */
export type TurnRequest = Schemas["TurnRequest"]
/** A turn's answer: the feed after `after`, flagged when queued or a duplicate. */
export type TurnResponse = Schemas["TurnResponse"]

export type ConversationPage = Schemas["ConversationPage"]
export type ConversationRow = Schemas["ConversationRow"]
export type ConversationTranscript = Schemas["ConversationTranscript"]
export type ChatStatus = ConversationRow["status"]
/** One workflow started in a chat. */
export type WorkflowRun = Schemas["WorkflowRun"]
export type SavedChat = Schemas["SavedChatRow"]
export type SavedChats = Schemas["SavedChats"]
export type SaveRequest = Schemas["SaveRequest"]
type RenameRequest = Schemas["RenameRequest"]
export type SharedChat = Schemas["SharedChatView"]

/** What `GET /conversations` filters and pages by; a field left out does not filter. */
export interface ConversationQuery {
  q?: string
  status?: ChatStatus
  language?: string
  graph_id?: string
  since?: string
  until?: string
  cursor?: string
  limit?: number
}

export const CHAT_BASE_URL = "/v1/chat"

export type ChatApi = ReturnType<typeof createChatApi>

/** The error code of an HTTP status the chat API names; any other status is `HTTP_ERROR`. */
const ERROR_CODES: Readonly<Partial<Record<number, string>>> = {
  404: "NOT_FOUND",
  422: "INVALID_REQUEST",
}

interface CallInput<T> {
  method: "GET" | "POST" | "PATCH" | "DELETE"
  path: string
  options: {
    check: ResponseCheck<T>
    body?: SessionRequest | TurnRequest | SaveRequest | RenameRequest
  }
}

/** The check of an answer without a body (204). */
function isEmpty(value: unknown): value is null {
  return value === null
}

interface ReadMessagesInput {
  userKey: string
  after: string | null
}

/** A `/v1/chat` client at `baseUrl`; every call answers with an `ApiResult`. */
export function createChatApi(baseUrl: string = CHAT_BASE_URL, fetchImpl?: FetchLike) {
  const base = baseUrl.replace(/\/$/, "")
  const doFetch: FetchLike = fetchImpl ?? ((input, init) => fetch(input, init))

  async function call<T>({ method, path, options }: CallInput<T>): Promise<ApiResult<T>> {
    const { check, body } = options
    const headers: Record<string, string> = { Accept: "application/json" }

    const sends = method === "POST" || method === "PATCH"

    if (sends) headers["Content-Type"] = "application/json"

    let response: Response

    try {
      response = await doFetch(`${base}${path}`, {
        method,
        headers,
        body: sends ? JSON.stringify(body ?? {}) : undefined,
      })
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : String(cause)

      return {
        ok: false,
        error: new ApiError({
          status: 0,
          code: NETWORK,
          detail: `the chat API could not be reached (${message})`,
        }),
      }
    }

    const text = await response.text()

    if (!response.ok)
      return {
        ok: false,
        error: chatError({
          status: response.status,
          statusText: response.statusText,
          bodyText: text,
        }),
      }

    let data: unknown

    try {
      data = response.status === 204 ? null : JSON.parse(text)
    } catch {
      return {
        ok: false,
        error: new ApiError({
          status: response.status,
          code: BAD_RESPONSE,
          detail: `${method} ${path}: the answer is not JSON`,
        }),
      }
    }

    const problems: string[] = []

    if (!check(data, problems)) {
      return {
        ok: false,
        error: new ApiError({
          status: response.status,
          code: BAD_RESPONSE,
          detail: `${method} ${path}: the answer does not have the expected shape (at ${problems.join(", ") || "$"})`,
        }),
      }
    }

    return { ok: true, data, etag: null }
  }

  return {
    baseUrl: base,
    openSession: (request: SessionRequest) =>
      call({
        method: "POST",
        path: "/sessions",
        options: { check: isChatSchema("ChatFeed"), body: request },
      }),
    sendTurn: (request: TurnRequest) =>
      call({
        method: "POST",
        path: "/turns",
        options: { check: isChatSchema("TurnResponse"), body: request },
      }),
    readMessages: ({ userKey, after }: ReadMessagesInput) => {
      const query = new URLSearchParams({ user_key: userKey })

      if (after) query.set("after", after)

      return call({
        method: "GET",
        path: `/messages?${query.toString()}`,
        options: { check: isChatSchema("ChatFeed") },
      })
    },
    conversations: (filter: ConversationQuery) => {
      const query = new URLSearchParams()

      for (const [name, value] of Object.entries(filter))
        if (value !== undefined) query.set(name, String(value))

      return call({
        method: "GET",
        path: `/conversations?${query.toString()}`,
        options: { check: isChatSchema("ConversationPage") },
      })
    },
    conversation: (id: string) =>
      call({
        method: "GET",
        path: `/conversations/${encodeURIComponent(id)}`,
        options: { check: isChatSchema("ConversationTranscript") },
      }),
    savedChats: () =>
      call({ method: "GET", path: "/saved", options: { check: isChatSchema("SavedChats") } }),
    savedChat: (id: string) =>
      call({
        method: "GET",
        path: `/saved/${encodeURIComponent(id)}`,
        options: { check: isChatSchema("ConversationTranscript") },
      }),
    saveChat: (request: SaveRequest) =>
      call({
        method: "POST",
        path: "/saved",
        options: { check: isChatSchema("SavedChatRow"), body: request },
      }),
    renameSavedChat: (id: string, name: string) =>
      call({
        method: "PATCH",
        path: `/saved/${encodeURIComponent(id)}`,
        options: { check: isChatSchema("SavedChatRow"), body: { name } },
      }),
    deleteSavedChat: (id: string) =>
      call({
        method: "DELETE",
        path: `/saved/${encodeURIComponent(id)}`,
        options: { check: isEmpty },
      }),
    sharedChat: (token: string) =>
      call({
        method: "GET",
        path: `/shared/${encodeURIComponent(token)}`,
        options: { check: isChatSchema("SharedChatView") },
      }),
  }
}

interface ChatErrorInput {
  status: number
  statusText: string
  bodyText: string
}

/**
 * FastAPI's error bodies: `{detail: "text"}` (404) or `{detail: [{loc, msg}]}` (422 validation).
 * Both become one `ApiError` with a readable detail; anything else keeps the raw text.
 */
export function chatError({ status, statusText, bodyText }: ChatErrorInput): ApiError {
  let detail: string | null = null

  try {
    const body: unknown = JSON.parse(bodyText)

    if (isObject(body)) detail = readDetail(body.detail)
  } catch {
    detail = null
  }

  const code = ERROR_CODES[status] ?? HTTP_ERROR

  return new ApiError({
    status,
    code,
    detail: detail ?? (bodyText.trim().slice(0, 300) || statusText || `HTTP ${status}`),
  })
}

/** FastAPI's `detail`: its text, or its validation items as `loc: msg`; null for anything else. */
function readDetail(raw: unknown): string | null {
  if (typeof raw === "string") return raw

  if (!isArray(raw)) return null

  const lines: string[] = []

  for (const item of raw) {
    // An item that is not an object keeps the raw body as the detail.
    if (!isObject(item)) return null

    const { loc, msg } = item
    const where = isArray(loc) ? loc.join(".") : ""

    lines.push(
      `${where ? `${where}: ` : ""}${typeof msg === "string" ? msg : JSON.stringify(item)}`,
    )
  }

  return lines.join("; ")
}
