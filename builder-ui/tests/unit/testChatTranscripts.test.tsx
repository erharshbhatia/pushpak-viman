import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { createElement, type ReactNode } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { MemoryRouter } from "react-router-dom"
import { describe, expect, it } from "vitest"

import {
  conversationStarts,
  endedWords,
  ranWords,
  transcriptFileName,
  transcriptJson,
} from "@/pages/chat/model/transcripts"
import { PreviewControls } from "@/pages/chat/ui/preview/PreviewControls"
import { HistoryLine, TranscriptMessages } from "@/pages/chat/ui/preview/TestChatHistory"
import { ApiProvider } from "@/shared/api/builder/api-context"
import { createBuilderApi } from "@/shared/api/builder/client"
import type { TestChatTranscript, TranscriptMessage } from "@/shared/api/builder/dto"
import { createHttp } from "@/shared/api/builder/http"

import { openChatSession } from "./support/chat-session"
import { previewOptions } from "./support/dto-factories"

const FIRST = "00000000-0000-0000-0000-000000000007"
const SECOND = "00000000-0000-0000-0000-000000000008"

function message(
  id: number,
  direction: "in" | "out",
  text: string,
  conversation = FIRST,
): TranscriptMessage {
  return {
    id: `00000000-0000-0000-0000-${String(id).padStart(12, "0")}`,
    direction,
    at: "2026-12-02T10:00:00Z",
    text,
    button: null,
    message_id: null,
    choices: direction === "out" ? [{ label: "Yes", payload: "yes", description: null }] : [],
    list_label: null,
    link: null,
    meta: null,
    conversation_id: conversation,
  }
}

const chat: TestChatTranscript = {
  preview_id: "01a0e233-2dc0-7742-9faf-f1fb13d82785",
  mode: "connected",
  target_kind: "version",
  graph_id: "bf1_customer_lookup",
  target_ref: "bf1_customer_lookup@2",
  channel: "web",
  fixture: null,
  created_by: "local",
  started_at: "2026-12-02T16:16:07Z",
  ended_at: "2026-12-02T16:20:00Z",
  end_reason: "closed",
  turns: 0,
  customer_messages: 1,
  unreadable_messages: 0,
  messages: [
    message(1, "out", "Hello! What can I do for you today?"),
    message(2, "in", "hi"),
    message(3, "out", "Again", SECOND),
  ],
}

function draw(node: ReactNode): string {
  const api = createBuilderApi(
    createHttp("/v1/builder", () => Promise.reject(new Error("No network in render tests"))),
  )

  return renderToStaticMarkup(
    <MemoryRouter>
      <ApiProvider api={api}>
        <QueryClientProvider client={new QueryClient()}>{node}</QueryClientProvider>
      </ApiProvider>
    </MemoryRouter>,
  )
}

describe("test chat transcripts", () => {
  it("names the download after the workflow, what ran and when it started", () => {
    expect(transcriptFileName(chat)).toMatch(
      /^test-chat-bf1_customer_lookup-2-2026-12-02-\d{4}\.json$/,
    )
    expect(
      transcriptFileName({ ...chat, target_ref: "part@draft:5", target_kind: "draft" }),
    ).toMatch(/^test-chat-bf1_customer_lookup-draft-5-/)
    expect(JSON.parse(transcriptJson(chat))).toEqual(chat)
  })

  it("describes how the chat ran and ended in plain words", () => {
    expect(ranWords(chat)).toBe("version 2")
    expect(ranWords({ ...chat, target_kind: "draft", target_ref: "part@draft:5" })).toBe(
      "draft (revision 5)",
    )
    expect(endedWords(chat)).toBe("closed")
    expect(endedWords({ ...chat, end_reason: "expired" })).toBe("closed after it was left idle")
    expect(endedWords({ ...chat, end_reason: null, ended_at: null })).toBe("still open")
  })

  it("marks where a new conversation started in the same chat", () => {
    expect([...conversationStarts(chat.messages)]).toEqual([2])
  })

  it("draws a saved conversation with the chat bubbles, choices read only", () => {
    const html = draw(createElement(TranscriptMessages, { chat }))

    expect(html).toContain("Hello! What can I do for you today?")
    expect(html.match(/data-testid="chat-in"/g)).toHaveLength(1)
    expect(html.match(/data-testid="chat-out"/g)).toHaveLength(2)
    expect(html).toContain("A new conversation started here.")
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Yes/)
    expect(html).not.toContain("could not be shown")
    expect(
      draw(createElement(TranscriptMessages, { chat: { ...chat, unreadable_messages: 2 } })),
    ).toContain("2 saved messages could not be shown")
    const line = draw(createElement(HistoryLine, { chat, graphs: [] }))

    expect(line).toContain("Connected backend test")
    expect(line).toContain("the customer sent 1 message")
  })

  it("offers the download next to closing an open test chat, in every mode", () => {
    const options = previewOptions()
    const conversation = openChatSession()
    const html = draw(
      createElement(PreviewControls, {
        previewId: chat.preview_id,
        session: undefined,
        options,
        chat: conversation,
        state: { kind: "none" },
        sourceLabel: (s: string) => s,
        onRecord: () => undefined,
        ending: false,
        onEnd: () => undefined,
        onNewSettings: () => undefined,
      }),
    )

    expect(html).toMatch(/Close test chat<\/button><button[^>]*data-testid="download-transcript"/)
  })
})
