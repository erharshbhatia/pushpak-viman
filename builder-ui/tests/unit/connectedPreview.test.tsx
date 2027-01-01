import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { createElement, type ReactNode } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { MemoryRouter } from "react-router-dom"
import { describe, expect, it, vi } from "vitest"

import { loadRecording, recordedStartOf, saveRecording } from "@/entities/scenario/model/recording"
import {
  canAutostartMode,
  canReplaySession,
  requestForMode,
  testChatMode,
} from "@/pages/chat/model/test-chat-mode"
import { PreviewBar } from "@/pages/chat/ui/preview/PreviewBar"
import { PreviewControls } from "@/pages/chat/ui/preview/PreviewControls"
import { SaveAsTest } from "@/pages/chat/ui/preview/SaveAsTest"
import { TestChatNotice } from "@/pages/chat/ui/preview/TestChatNotice"
import { ApiProvider } from "@/shared/api/builder/api-context"
import { createBuilderApi } from "@/shared/api/builder/client"
import type { PreviewCreate, PreviewOptions, PreviewSession } from "@/shared/api/builder/dto"
import { createHttp } from "@/shared/api/builder/http"

import { openChatSession } from "./support/chat-session"

const options: PreviewOptions = {
  configured: true,
  connected_configured: true,
  connected_channels: ["web"],
  connected_tools: ["backend.lookup", "backend.send_otp", "engine.counter.increment"],
  model_configured: true,
  channels: ["web", "whatsapp"],
  customers: [],
  fixtures: [],
  event_sources: [{ name: "restart", statuses: ["RESTARTED"] }],
  limits: { ttl_s: 1800, max_sessions: 4, max_turns: 200 },
}

const session: PreviewSession = {
  preview_id: "00000000-0000-4000-8000-000000000001",
  mode: "connected",
  target: {
    kind: "draft",
    graph_id: "part",
    graph_kind: "SUBGRAPH",
    revision: 5,
    version: null,
    checksum: "test",
    installed_as: "part@1",
    target_ref: "part@draft:5",
    retired: false,
  },
  installed_as: "part@1",
  world: {
    channel: "web",
    fixture: null,
    user_key: "connected-customer",
    clock_at: "2026-11-24T12:00:00Z",
    graphs: ["part@1"],
    active: ["harness@1"],
    via: null,
    harness: "harness@1",
  },
  notes: [],
  stale: true,
  current_revision: 6,
  created_at: "2026-11-24T12:00:00Z",
  created_by: "local",
  last_used_at: "2026-11-24T12:00:00Z",
  expires_at: "2026-11-24T12:30:00Z",
  turns: 1,
  turns_left: 199,
  model_calls: 0,
  draft_errors: [],
}
const base: PreviewCreate = {
  target: { kind: "draft", graph_id: "part", revision: 5 },
  channel: "web",
  fixture: "old-mock",
  user_key: "old-mock-customer",
  inputs: { accounts: [] },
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

describe("automatic test chat setup", () => {
  it("validates the internal mode, generated customer key and supported channel, without inheriting a fixture", () => {
    expect(
      requestForMode({
        request: base,
        mode: "connected",
        channelKey: "customer-key",
        options: {
          ...options,
          connected_configured: false,
        },
      }),
    ).toMatchObject({ ok: false })
    expect(
      requestForMode({ request: base, mode: "connected", channelKey: "   ", options }),
    ).toMatchObject({ ok: false })
    expect(
      requestForMode({
        request: { ...base, channel: "whatsapp" },
        mode: "connected",
        channelKey: "customer-key",
        options,
      }),
    ).toMatchObject({
      ok: false,
    })
    const made = requestForMode({
      request: base,
      mode: "connected",
      channelKey: " customer-key ",
      options,
    })

    expect(made).toEqual({
      ok: true,
      request: {
        target: base.target,
        channel: "web",
        mode: "connected",
        user_key: "customer-key",
        inputs: { accounts: [] },
      },
    })
    expect(base).toHaveProperty("fixture", "old-mock")
    expect(requestForMode({ request: base, mode: "preview", channelKey: "", options })).toEqual({
      ok: true,
      request: { ...base, mode: "preview" },
    })
  })

  it("does not autostart a connected test or skip the notice when the server offers it", () => {
    expect(canAutostartMode("connected", options)).toBe(false)
    expect(canAutostartMode("preview", options)).toBe(false)
    expect(canAutostartMode("preview", { ...options, connected_configured: false })).toBe(true)
  })

  it("automatically uses supported backend calls while preserving legacy and no-API previews", () => {
    const spec = {
      nodes: { lookup: { type: "FETCH", calls: { result: { tool: "backend.lookup" } } } },
    }

    expect(testChatMode({ options, spec })).toBe("connected")
    expect(testChatMode({ options: { ...options, configured: false }, spec })).toBe("connected")
    expect(testChatMode({ options: { ...options, connected_configured: false }, spec })).toBe(
      "preview",
    )
    expect(testChatMode({ options: { ...options, connected_tools: undefined }, spec })).toBe(
      "preview",
    )
    expect(
      testChatMode({ options, spec: { nodes: { act: { type: "ACT", tool: "legacy.raise" } } } }),
    ).toBe("preview")
    expect(
      testChatMode({ options, spec: { nodes: { talk: { type: "SAY", text: "Hello" } } } }),
    ).toBe("preview")
    expect(
      testChatMode({
        options,
        spec: {
          nodes: { count: { type: "ACT", tool: "engine.counter.increment" } },
        },
      }),
    ).toBe("preview")
    expect(
      testChatMode({
        options,
        spec: {
          nodes: { ...spec.nodes, child: { type: "SUBGRAPH", graph: "child@1" } },
        },
      }),
    ).toBe("preview")
    expect(testChatMode({ options, spec, viaCaller: true })).toBe("preview")
  })

  it("shows the real-call notice before Start without a mode selector or customer-key field", () => {
    const connected = renderToStaticMarkup(createElement(TestChatNotice, { mode: "connected" }))

    expect(connected).toContain("real backend calls")
    expect(connected).toContain("OTP requests can send a real code after you give permission")
    expect(connected).not.toContain('type="radio"')
    expect(connected).not.toContain("Customer channel key")
    expect(connected).not.toContain("Test with backend")
    const preview = renderToStaticMarkup(createElement(TestChatNotice, { mode: "preview" }))

    expect(preview).toContain("simulated systems")
    expect(preview).not.toContain('type="radio"')
  })
})

describe("connected session safeguards", () => {
  it("labels real backend calls and offers a manual restart instead of replay, even when a caller offers replay", () => {
    const html = draw(
      createElement(PreviewBar, {
        session,
        graphs: [],
        customer: null,
        now: Date.parse(session.created_at),
        restarting: false,
        canReplay: true,
        onReplay: () => {},
        onRestart: () => {},
      }),
    )

    expect(html).toContain("Connected backend test")
    expect(html).toContain("real backend calls")
    expect(html).not.toContain("nothing reaches real customers")
    expect(html).not.toContain("Replay this chat")
    expect(html).toContain("Try the new version")
    expect(canReplaySession(session)).toBe(false)
    expect(canReplaySession({ ...session, mode: "preview" })).toBe(true)
    expect(canReplaySession(null)).toBe(false)
  })

  it("hides clock, event and Save as test controls while retaining close and new settings", () => {
    const chat = openChatSession()
    const html = draw(
      createElement(PreviewControls, {
        previewId: session.preview_id,
        session,
        options,
        chat,
        state: { kind: "event", nodeId: "wait", graph: "part@1", source: "restart" },
        sourceLabel: (name: string) => name,
        onRecord: () => {},
        ending: false,
        onEnd: () => {},
        onNewSettings: () => {},
        extra: createElement("button", null, "Unsafe save button"),
      }),
    )

    expect(html).not.toContain("Jump ahead")
    expect(html).not.toContain("Send a system update")
    expect(html).not.toContain("Unsafe save button")
    expect(html).toContain("Close test chat")
    expect(html).toContain("Try another customer")
  })

  it("refuses the Save as test component itself for a connected session", () => {
    expect(
      draw(
        createElement(SaveAsTest, {
          graphId: "part",
          version: null,
          hasDraft: true,
          session,
          recording: { start: recordedStartOf({ ...base, mode: "connected" }), actions: [] },
          messages: [],
          report: null,
        }),
      ),
    ).not.toContain("Save as test")
  })

  it("never writes connected customer input or OTP turns to browser storage and discards legacy connected records", () => {
    const stored = new Map<string, string>()
    const setItem = vi.fn((key: string, value: string) => {
      stored.set(key, value)
    })
    const storage = {
      getItem: (key: string) => stored.get(key) ?? null,
      setItem,
      removeItem: (key: string) => {
        stored.delete(key)
      },
    }

    vi.stubGlobal("window", { localStorage: storage, sessionStorage: storage })

    try {
      const connected = {
        start: recordedStartOf({ ...base, mode: "connected" }),
        actions: [{ kind: "says" as const, text: "sensitive-code" }],
      }

      expect(connected.start).not.toHaveProperty("inputs")
      expect(connected.start.userKey).toBeNull()
      saveRecording(session.preview_id, connected)
      expect(setItem).not.toHaveBeenCalled()
      expect(loadRecording(session.preview_id)).toBeNull()
      stored.set(`builder-ui:preview-recording:${session.preview_id}`, JSON.stringify(connected))
      expect(loadRecording(session.preview_id)).toBeNull()
      expect(stored.size).toBe(0)
    } finally {
      vi.unstubAllGlobals()
    }
  })
})
