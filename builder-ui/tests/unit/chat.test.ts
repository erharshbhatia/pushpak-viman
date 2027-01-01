/**
 * The chat test panel: the feed reducer (merge and dedupe by id, cursor only forward,
 * pending turns by message id, stale conversations ignored), the trace, chat targets and their
 * transports, the `/v1/chat` client (shapes sent, errors as values) and the random test user key.
 */
import { describe, expect, it } from "vitest"

import { chatError, createChatApi, type ChatFeed, type ChatMessage } from "@/pages/chat/api/chat"
import { NEEDS_PREVIEW, transportFor } from "@/pages/chat/api/transport"
import { randomUserKey } from "@/pages/chat/lib/user-key"
import { explainRow, traceRows } from "@/pages/chat/model/conversation-trace"
import {
  EMPTY_FEED,
  feedReducer,
  laterCursor,
  newMessageId,
  type FeedState,
} from "@/pages/chat/model/feed"
import { ApiError } from "@/shared/api/builder/errors"
import type { FetchLike } from "@/shared/api/builder/http"
import { parseTarget, targetQuery, type ChatTarget } from "@/shared/config/chat-target"

import { jsonBodyOf } from "./support/fetch-calls"

// UUIDv7-shaped ids: the text order is the time order.
const id = (n: number) => `01900000-0000-7000-8000-${String(n).padStart(12, "0")}`
const CONV = "01900000-0000-7000-8000-0000000000c1"

function out(n: number, extra: Partial<ChatMessage> = {}): ChatMessage {
  return {
    id: id(n),
    direction: "out",
    at: "2026-10-03T10:00:00Z",
    text: `reply ${n}`,
    choices: [],
    ...extra,
  }
}

function inbound(n: number, messageId: string, text = `said ${n}`): ChatMessage {
  return { id: id(n), direction: "in", at: "2026-10-03T10:00:00Z", text, message_id: messageId }
}

function feed(
  messages: ChatMessage[],
  cursor: string | null = messages.at(-1)?.id ?? null,
  conv = CONV,
): ChatFeed {
  return { conversation_id: conv, cursor, messages }
}

const opened = (messages: ChatMessage[]): FeedState =>
  feedReducer(EMPTY_FEED, { type: "opened", feed: feed(messages) })

describe("feedReducer", () => {
  it("opens on the session feed: messages, conversation and cursor", () => {
    const state = opened([out(1)])

    expect(state.conversationId).toBe(CONV)
    expect(state.cursor).toBe(id(1))
    expect(state.messages.map((m) => m.id)).toEqual([id(1)])
  })

  it("merges by id: a repeated message is kept once, the newer copy wins", () => {
    let state = opened([out(1), out(2)])

    state = feedReducer(state, {
      type: "received",
      feed: feed([out(2, { text: "again" }), out(3)]),
    })
    expect(state.messages.map((m) => m.id)).toEqual([id(1), id(2), id(3)])
    expect(state.messages[1]?.text).toBe("again")
  })

  it("a window returned in full (aged-out cursor) adds nothing twice", () => {
    let state = opened([out(1), out(2)])
    const before = state.messages

    state = feedReducer(state, { type: "received", feed: feed([out(1), out(2)]) })
    expect(state.messages).toHaveLength(before.length)
  })

  it("keeps messages in id (time) order whatever order answers arrive in", () => {
    let state = opened([out(1)])

    state = feedReducer(state, { type: "received", feed: feed([out(5)]) })
    state = feedReducer(state, { type: "received", feed: feed([out(3)]) })
    expect(state.messages.map((m) => m.id)).toEqual([id(1), id(3), id(5)])
  })

  it("moves the cursor only forward: a slow poll answering late does not move it back", () => {
    let state = opened([out(1)])

    state = feedReducer(state, { type: "received", feed: feed([out(4)]) })
    state = feedReducer(state, { type: "received", feed: feed([out(2)], id(2)) })
    expect(state.cursor).toBe(id(4))
    // Nothing new: the API returns the given cursor (or null); the page keeps its own.
    state = feedReducer(state, { type: "received", feed: feed([], null) })
    expect(state.cursor).toBe(id(4))
  })

  it("shows a sent turn at once and drops it when the feed carries its message id", () => {
    let state = opened([out(1)])

    state = feedReducer(state, {
      type: "sending",
      turn: { messageId: "ui-a", text: "hi", shown: "hi" },
    })
    expect(state.pending.map((p) => [p.messageId, p.status])).toEqual([["ui-a", "sending"]])
    state = feedReducer(state, { type: "received", feed: feed([inbound(2, "ui-a", "hi"), out(3)]) })
    expect(state.pending).toEqual([])
    expect(state.messages.map((m) => m.direction)).toEqual(["out", "in", "out"])
  })

  it("keeps a failed turn with its message id and error, and a retry replaces it", () => {
    let state = opened([out(1)])

    state = feedReducer(state, {
      type: "sending",
      turn: { messageId: "ui-b", button: "p:1", shown: "Yes" },
    })
    const error = new ApiError({ status: 0, code: "NETWORK", detail: "down" })

    state = feedReducer(state, { type: "failed", messageId: "ui-b", error })
    expect(state.pending[0]).toMatchObject({
      messageId: "ui-b",
      button: "p:1",
      status: "failed",
      error,
    })
    state = feedReducer(state, {
      type: "sending",
      turn: { messageId: "ui-b", button: "p:1", shown: "Yes" },
    })
    expect(state.pending).toHaveLength(1)
    expect(state.pending[0]?.status).toBe("sending")
  })

  it('ignores a feed of another conversation (a poll from before "New conversation")', () => {
    const state = opened([out(1)])
    const next = feedReducer(state, {
      type: "received",
      feed: feed([out(9)], id(9), "other-conversation"),
    })

    expect(next).toBe(state)
  })

  it("opening again starts over; reset empties everything", () => {
    let state = opened([out(1), out(2)])

    state = feedReducer(state, {
      type: "sending",
      turn: { messageId: "ui-c", text: "x", shown: "x" },
    })
    state = feedReducer(state, { type: "opened", feed: feed([out(7)], id(7), "new-conversation") })
    expect(state).toMatchObject({ conversationId: "new-conversation", cursor: id(7), pending: [] })
    expect(state.messages.map((m) => m.id)).toEqual([id(7)])
    expect(feedReducer(state, { type: "reset" })).toEqual(EMPTY_FEED)
  })

  it("laterCursor and newMessageId", () => {
    expect(laterCursor(null, id(1))).toBe(id(1))
    expect(laterCursor(id(2), null)).toBe(id(2))
    expect(laterCursor(id(3), id(2))).toBe(id(3))
    expect(newMessageId(() => "abc")).toBe("ui-abc")
    expect(newMessageId()).not.toBe(newMessageId())
  })
})

/** How the trace explains one reply with this `meta`. */
const words = (meta: Partial<NonNullable<ChatMessage["meta"]>>) =>
  traceRows([out(1, { meta: { source: "turn", ...meta } })]).map((row) =>
    explainRow(row, (graph) => `title of ${graph}`),
  )

describe("trace", () => {
  const tid = "01900000-0000-7000-8000-0000000000d1"
  const messages: ChatMessage[] = [
    out(1, { meta: { source: "system" } }),
    inbound(2, "ui-1", "menu"),
    out(3, {
      meta: {
        source: "turn",
        layer: "SHORTCUT",
        act: "MENU",
        policy_rule: "menu_keyword",
        shortcut: "MenuRequest",
      },
    }),
    inbound(4, "ui-2", "Start"),
    out(5, {
      meta: {
        source: "turn",
        layer: "SHORTCUT",
        act: "NEW_INTENT",
        policy_rule: "intent_button",
        shortcut: "payload.intent",
        target_graph: "some_root",
        traversal_id: tid,
      },
    }),
    out(6, { meta: { source: "system", traversal_id: tid } }),
  ]

  it("has one row per outbound message with its binding", () => {
    const rows = traceRows(messages)

    expect(rows.map((r) => r.messageId)).toEqual([id(1), id(3), id(5), id(6)])
    expect(rows[1]).toMatchObject({
      source: "turn",
      layer: "SHORTCUT",
      act: "MENU",
      policyRule: "menu_keyword",
    })
    expect(rows[2]).toMatchObject({ act: "NEW_INTENT", targetGraph: "some_root", traversalId: tid })
  })

  it("says in words how the engine read each turn, and never blames a button for a model failure", () => {
    expect(words({ layer: "form", act: "Start", target_graph: "g1" })).toEqual([
      "Started ‘title of g1’ (a button or an exact answer, no AI needed)",
    ])
    expect(words({ layer: "model", act: "Deliver" })).toEqual([
      "An answer to the question (understood by AI)",
    ])
    expect(words({ layer: "none", act: "Reask", policy_rule: "model_down" })).toEqual([
      "The AI model did not answer, so the message could not be read",
    ])
    expect(words({ layer: "none", act: "SomethingNew" })).toEqual(["A customer turn"])
  })

  it("names the graph of a background reply from its traversal", () => {
    expect(traceRows(messages)[3]).toMatchObject({
      source: "system",
      targetGraph: "some_root",
      traversalId: tid,
    })
  })
})

describe("chat targets and transports", () => {
  const targets: ChatTarget[] = [
    { kind: "orchestrator" },
    { kind: "version", graphId: "g1", version: 3 },
    { kind: "draft", graphId: "g1" },
  ]

  it("round-trips every target through the query string", () => {
    for (const t of targets) expect(parseTarget(new URLSearchParams(targetQuery(t)))).toEqual(t)
  })

  it("reads anything malformed as the orchestrator", () => {
    expect(parseTarget(new URLSearchParams(""))).toEqual({ kind: "orchestrator" })
    expect(parseTarget(new URLSearchParams("target=version&graph=g1&version=0"))).toEqual({
      kind: "orchestrator",
    })
    expect(parseTarget(new URLSearchParams("target=draft"))).toEqual({ kind: "orchestrator" })
  })

  it("every target has a transport; a version or draft needs its preview session first", () => {
    const chat = createChatApi("/v1/chat", () => Promise.reject(new Error("unused")))

    expect(transportFor({ kind: "orchestrator" }, { chat }).ok).toBe(true)

    for (const t of targets.slice(2))
      expect(transportFor(t, { chat })).toEqual({ ok: false, reason: NEEDS_PREVIEW })
  })

  it("the orchestrator transport maps to /v1/chat with exactly one of text or button", async () => {
    const calls: { url: string; init: RequestInit }[] = []
    const fetchImpl: FetchLike = (url, init) => {
      calls.push({ url, init })

      return Promise.resolve(new Response(JSON.stringify(feed([])), { status: 200 }))
    }
    const lookup = transportFor(
      { kind: "orchestrator" },
      { chat: createChatApi("/v1/chat", fetchImpl) },
    )

    if (!lookup.ok) throw new Error("no transport")

    const t = lookup.transport

    await t.open({ userKey: "u1", fresh: true })
    await t.send({ userKey: "u1", messageId: "ui-1", after: id(1), button: "p:yes" })
    await t.send({ userKey: "u1", messageId: "ui-2", after: null, text: "hello" })
    await t.poll({ userKey: "u 1", after: id(2) })
    await t.poll({ userKey: "u1", after: null })
    expect(calls.map((c) => `${c.init.method} ${c.url}`)).toEqual([
      "POST /v1/chat/sessions",
      "POST /v1/chat/turns",
      "POST /v1/chat/turns",
      `GET /v1/chat/messages?user_key=u+1&after=${id(2)}`,
      "GET /v1/chat/messages?user_key=u1",
    ])
    const bodies = calls.slice(0, 3).map((c) => jsonBodyOf(c.init))

    expect(bodies).toEqual([
      { user_key: "u1", new: true },
      { user_key: "u1", message_id: "ui-1", after: id(1), button: "p:yes" },
      { user_key: "u1", message_id: "ui-2", after: null, text: "hello" },
    ])
    expect(new Headers(calls[0]?.init.headers).get("X-Builder-Client")).toBeNull()
  })
})

describe("chat client errors are values", () => {
  it("maps FastAPI details: a 404 text and 422 validation entries", () => {
    const notFound = chatError({
      status: 404,
      statusText: "Not Found",
      bodyText: JSON.stringify({ detail: "no open conversation for this user" }),
    })

    expect([notFound.status, notFound.code, notFound.detail]).toEqual([
      404,
      "NOT_FOUND",
      "no open conversation for this user",
    ])
    const invalid = chatError({
      status: 422,
      statusText: "Unprocessable",
      bodyText: JSON.stringify({
        detail: [{ loc: ["body"], msg: "Value error, send exactly one of `text` or `button`" }],
      }),
    })

    expect(invalid.code).toBe("INVALID_REQUEST")
    expect(invalid.detail).toBe("body: Value error, send exactly one of `text` or `button`")
    expect(chatError({ status: 502, statusText: "Bad Gateway", bodyText: "" }).detail).toBe(
      "Bad Gateway",
    )
  })

  it("a network failure and a non-JSON answer come back as results, not throws", async () => {
    const down = createChatApi("/v1/chat", () => Promise.reject(new Error("refused")))
    const result = await down.openSession({ user_key: "u", new: false })

    expect(result.ok).toBe(false)

    if (!result.ok) expect(result.error.code).toBe("NETWORK")

    const html = createChatApi("/v1/chat", () =>
      Promise.resolve(new Response("<html>", { status: 200 })),
    )
    const bad = await html.readMessages({ userKey: "u", after: null })

    expect(bad.ok ? null : bad.error.code).toBe("BAD_RESPONSE")
  })
})

describe("test user key", () => {
  it("makes distinct keys the chat API takes", () => {
    const a = randomUserKey()

    expect(a).toMatch(/^tester-[0-9a-f]{8}$/)
    expect(randomUserKey()).not.toBe(a)
  })
})
