/** Stored, saved and shared chats as the chat API sends them, and a small fake of that API. */
import type {
  ChatMessage,
  ConversationRow,
  ConversationTranscript,
  SavedChat,
  WorkflowRun,
} from "@/pages/chat/api/chat"
import { parseJson } from "@/shared/lib/json"

import { objectAt, textAt } from "./json"
import { json, type Answer } from "./render"

export const CONVERSATION = "01900000-0000-7000-8000-0000000000c1"
export const SAVED = "01900000-0000-7000-8000-0000000000a1"
export const TOKEN = "token-1"

export function run(patch: Partial<WorkflowRun> = {}): WorkflowRun {
  return {
    traversal_id: "01900000-0000-7000-8000-0000000000d1",
    graph_id: "restart_instance",
    graph_version: 2,
    status: "AWAITING_INPUT",
    outcome: null,
    started_at: "2026-12-31T10:00:00Z",
    ...patch,
  }
}

export function conversationRow(patch: Partial<ConversationRow> = {}): ConversationRow {
  return {
    conversation_id: CONVERSATION,
    channel: "web",
    contact: "••••0001",
    status: "open",
    language: "en",
    started_at: "2026-12-31T10:00:00Z",
    last_activity_at: "2026-12-31T10:05:00Z",
    closed_at: null,
    messages: 2,
    last_customer_text: "restart gpu-nil-01",
    workflows: [run()],
    ...patch,
  }
}

export function savedChat(patch: Partial<SavedChat> = {}): SavedChat {
  return {
    id: SAVED,
    conversation_id: CONVERSATION,
    name: "Restart demo",
    share_token: TOKEN,
    messages: 2,
    created_at: "2026-12-31T10:06:00Z",
    updated_at: "2026-12-31T10:06:00Z",
    ...patch,
  }
}

export const MESSAGES: ChatMessage[] = [
  {
    id: "01900000-0000-7000-8000-000000000001",
    direction: "in",
    at: "2026-12-31T10:00:00Z",
    text: "restart <b>gpu-nil-01</b>",
  },
  {
    id: "01900000-0000-7000-8000-000000000002",
    direction: "out",
    at: "2026-12-31T10:00:02Z",
    text: "Shall I restart it?",
    choices: [
      { label: "Yes", payload: "y" },
      { label: "No", payload: "n" },
    ],
    meta: {
      source: "turn",
      layer: "model",
      act: "Start",
      target_graph: "restart_instance",
      target_ref: "restart_instance@2",
      traversal_id: "01900000-0000-7000-8000-0000000000d1",
    },
  },
]

export function transcript(patch: Partial<ConversationTranscript> = {}): ConversationTranscript {
  return {
    conversation: conversationRow(),
    messages: MESSAGES,
    truncated: false,
    saved: null,
    ...patch,
  }
}

export const GRAPHS = [
  {
    graph_id: "restart_instance",
    kind: "ROOT",
    title: "Restart an instance",
    versions: [
      {
        version: 2,
        status: "PUBLISHED",
        published_at: "2026-12-01T00:00:00Z",
        published_by: "local",
      },
    ],
    active: 2,
    draft_revision: null,
  },
]

const notFound = (detail: string) =>
  json({ type: "about:blank", title: "Not Found", status: 404, detail }, { status: 404 })

/** The saved-chat part of the API, in memory: one conversation, saved or not. */
export function fakeChatHistory(start: { saved: SavedChat | null } = { saved: null }) {
  let { saved } = start
  let messages = 2

  const answer: Answer = (call) => {
    if (call.path === "/graphs") return json(GRAPHS)

    if (call.path === "/v1/chat/saved" && call.method === "POST") {
      const name = objectAt(parseJson(textAt(call.body))).name

      saved = savedChat({
        ...saved,
        messages,
        ...(typeof name === "string" ? { name } : {}),
      })

      return json(saved)
    }

    if (call.path === "/v1/chat/saved") return json({ items: saved ? [saved] : [] })

    if (call.path === `/v1/chat/saved/${SAVED}`) {
      if (!saved) return notFound("no such saved chat")

      if (call.method === "DELETE") {
        saved = null

        return new Response(null, { status: 204 })
      }

      if (call.method === "PATCH") {
        saved = { ...saved, name: textAt(objectAt(parseJson(textAt(call.body))).name) }

        return json(saved)
      }

      return json(transcript({ saved }))
    }

    if (call.path === `/v1/chat/conversations/${CONVERSATION}`)
      return json(transcript({ saved, conversation: conversationRow({ messages }) }))

    if (call.path === `/v1/chat/shared/${TOKEN}` && saved)
      return json({
        name: saved.name,
        saved_at: saved.updated_at,
        truncated: true,
        messages: MESSAGES.map((m) => ({
          direction: m.direction,
          at: m.at,
          text: m.text,
          choices: (m.choices ?? []).map((choice) => choice.label),
        })),
      })

    if (call.path.startsWith("/v1/chat/shared/")) return notFound("this link is not active")

    return null
  }

  return {
    answer,
    saved: () => saved,
    /** The chat goes on: it now holds this many messages. */
    grow: (count: number) => {
      messages = count
    },
  }
}
