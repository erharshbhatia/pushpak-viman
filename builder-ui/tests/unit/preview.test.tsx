/**
 * Preview sessions in the chat: the preview transport (create feed first, idempotent
 * turns by message id, polling, a new conversation), the mock controls (events, clock with
 * checked durations), the subgraph inputs form, the callers that pin a subgraph, trace links to
 * the exact version or draft, preview refusals in plain words, and the bar and controls as drawn.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { MemoryRouter } from "react-router-dom"
import { describe, expect, it } from "vitest"

import { parseTargetRef } from "@/entities/flow/model/graph-ref"
import {
  EXPLANATIONS,
  explainPreview,
  PREVIEW_EXPLANATIONS,
} from "@/entities/release/model/refusals"
import { inputFields, readInputs, widgetFor } from "@/entities/scenario/model/subgraph-inputs"
import { createChatApi } from "@/pages/chat/api/chat"
import { transportFor } from "@/pages/chat/api/transport"
import type { ChatState } from "@/pages/chat/model/chat-status"
import { CLOCK_PRESETS, parseDuration } from "@/pages/chat/model/clock-duration"
import { callersPinning, canvasPath, nodeHome, worldRefLink } from "@/pages/chat/model/graph-links"
import { intentIds } from "@/pages/chat/model/intent-ids"
import { apiTarget, servesTarget } from "@/pages/chat/model/preview-target"
import { timeLeft } from "@/pages/chat/model/time-words"
import {
  advanceClock,
  eventChoices,
  sendMockEvent,
  statusesFor,
} from "@/pages/chat/model/world-controls"
import { PreviewBar } from "@/pages/chat/ui/preview/PreviewBar"
import { PreviewControls } from "@/pages/chat/ui/preview/PreviewControls"
import { ApiProvider } from "@/shared/api/builder/api-context"
import { createBuilderApi } from "@/shared/api/builder/client"
import type { PreviewFeed, PreviewOptions, PreviewSession } from "@/shared/api/builder/dto"
import { createHttp, type FetchLike } from "@/shared/api/builder/http"
import { defined } from "@/shared/lib/defined"
import { parseJson, type JsonValue } from "@/shared/lib/json"

import { openChatSession } from "./support/chat-session"

const PID = "01900000-aaaa-7000-8000-000000000001"
const CONV = "01900000-0000-7000-8000-0000000000c1"
const id = (n: number) => `01900000-0000-7000-8000-${String(n).padStart(12, "0")}`

function feed(n: number): PreviewFeed {
  return {
    conversation_id: CONV,
    cursor: id(n),
    messages: [
      { id: id(n), direction: "out", at: "2026-10-03T10:00:00Z", text: `reply ${n}`, choices: [] },
    ],
  }
}

function session(over: Partial<PreviewSession> = {}): PreviewSession {
  return {
    preview_id: PID,
    target: {
      kind: "draft",
      graph_id: "g1",
      graph_kind: "ROOT",
      version: null,
      revision: 7,
      checksum: "c",
      installed_as: "g1@3",
      target_ref: "g1@draft:7",
      retired: false,
    },
    installed_as: "g1@3",
    world: {
      channel: "web",
      fixture: "f1",
      user_key: "5550100002",
      clock_at: "2026-10-03T10:00:00Z",
      graphs: ["g1@3", "sub@1"],
      active: ["g1@3"],
      via: null,
      harness: null,
    },
    notes: [],
    stale: false,
    current_revision: 7,
    created_at: "2026-10-03T10:00:00Z",
    created_by: "local",
    last_used_at: "2026-10-03T10:00:00Z",
    expires_at: "2026-10-03T10:30:00Z",
    turns: 0,
    turns_left: 200,
    model_calls: 0,
    draft_errors: [],
    ...over,
  }
}

const OPTIONS: PreviewOptions = {
  configured: true,
  model_configured: true,
  channels: ["web", "whatsapp"],
  fixtures: [{ id: "f1", title: "Fixture one" }],
  customers: [{ fixture: "f1", user_key: "5550100002", label: "Asha" }],
  event_sources: [
    { name: "instance_operation", statuses: ["SUCCEEDED", "FAILED"] },
    { name: "hook", statuses: ["captured"] },
  ],
  limits: { ttl_s: 1800, max_sessions: 4, max_turns: 200 },
}

interface Call {
  method: string
  url: string
  body: JsonValue | undefined
  headers: Headers
}

/** The JSON body the client sent, if any; the builder client sends JSON text. */
function sentBody(body: RequestInit["body"]): JsonValue | undefined {
  if (!body) return undefined

  if (typeof body !== "string") throw new TypeError("the client sent a body that is not text")

  return parseJson(body)
}

/** A builder client over a recording fetch that answers each call with `answer(call)`. */
function recording(answer: (call: Call) => unknown = () => feed(1), status = 200) {
  const calls: Call[] = []
  const fetchImpl: FetchLike = (url, init) => {
    const call: Call = {
      method: init.method ?? "GET",
      url,
      body: sentBody(init.body),
      headers: new Headers(init.headers),
    }

    calls.push(call)

    return Promise.resolve(new Response(JSON.stringify(answer(call)), { status }))
  }

  return { api: createBuilderApi(createHttp("/v1/builder", fetchImpl)), calls }
}

const chat = createChatApi("/v1/chat", () => Promise.reject(new Error("unused")))

describe("preview transport", () => {
  it('opens on the create feed without a call, then reads the conversation; "new" starts another', async () => {
    const { api, calls } = recording()
    const lookup = transportFor(
      { kind: "draft", graphId: "g1" },
      { chat, preview: { api, previewId: PID, initial: feed(9) } },
    )

    if (!lookup.ok) throw new Error(lookup.reason)

    const t = lookup.transport
    const first = await t.open({ userKey: "x", fresh: false })

    expect(first.ok && first.data.cursor).toBe(id(9))
    expect(calls).toHaveLength(0)
    await t.open({ userKey: "x", fresh: false })
    await t.open({ userKey: "x", fresh: true })
    expect(calls.map((c) => `${c.method} ${c.url}`)).toEqual([
      `GET /v1/builder/previews/${PID}/messages`,
      `POST /v1/builder/previews/${PID}/conversation`,
    ])
    expect(calls[1]?.body).toEqual({ new: true })
    expect(calls[1]?.headers.get("X-Builder-Client")).toBe("builder-ui")
  })

  it("sends a turn with the page’s message id (a retry is the same id) and reports the session", async () => {
    const turned = {
      ...feed(2),
      duplicate: false,
      queued: false,
      session: session({ turns: 1, turns_left: 199 }),
    }
    const { api, calls } = recording(() => turned)
    const seen: PreviewSession[] = []
    const lookup = transportFor(
      { kind: "version", graphId: "g1", version: 2 },
      { chat, preview: { api, previewId: PID, onSession: (s) => seen.push(s) } },
    )

    if (!lookup.ok) throw new Error(lookup.reason)

    await lookup.transport.send({ userKey: "x", messageId: "ui-1", after: id(1), button: "p:yes" })
    await lookup.transport.send({ userKey: "x", messageId: "ui-1", after: id(1), button: "p:yes" })
    await lookup.transport.send({ userKey: "x", messageId: "ui-2", after: null, text: "hello" })
    expect(calls.map((c) => c.body)).toEqual([
      { message_id: "ui-1", after: id(1), button: "p:yes" },
      { message_id: "ui-1", after: id(1), button: "p:yes" },
      { message_id: "ui-2", after: null, text: "hello" },
    ])
    expect(
      calls.every((c) => c.method === "POST" && c.url === `/v1/builder/previews/${PID}/turns`),
    ).toBe(true)
    expect(seen.map((s) => s.turns_left)).toEqual([199, 199, 199])
  })

  it("polls the world’s messages after the cursor; a failed call is a value", async () => {
    const { api, calls } = recording()
    const lookup = transportFor(
      { kind: "draft", graphId: "g1" },
      { chat, preview: { api, previewId: PID } },
    )

    if (!lookup.ok) throw new Error(lookup.reason)

    await lookup.transport.poll({ userKey: "x", after: id(3) })
    expect(calls[0]?.url).toBe(`/v1/builder/previews/${PID}/messages?after=${id(3)}`)
    const gone = recording(
      () => ({
        type: "about:blank",
        title: "Not found",
        status: 404,
        detail: "it ended or expired",
        code: "NOT_FOUND",
      }),
      404,
    )
    const failing = transportFor(
      { kind: "draft", graphId: "g1" },
      { chat, preview: { api: gone.api, previewId: PID } },
    )

    if (!failing.ok) throw new Error(failing.reason)

    const result = await failing.transport.poll({ userKey: "x", after: null })

    expect(result.ok ? null : result.error.code).toBe("NOT_FOUND")
  })
})

const drawControls = (state: ChatState) => {
  const conversation = openChatSession()

  return renderToStaticMarkup(
    <MemoryRouter>
      <ApiProvider api={recording().api}>
        <QueryClientProvider client={new QueryClient()}>
          <PreviewControls
            previewId={PID}
            session={session()}
            options={OPTIONS}
            chat={conversation}
            state={state}
            sourceLabel={(s: string) => (s === "instance_operation" ? "the restart system" : s)}
            onRecord={() => undefined}
            ending={false}
            onEnd={() => undefined}
            onNewSettings={() => undefined}
          />
        </QueryClientProvider>
      </ApiProvider>
    </MemoryRouter>,
  )
}

describe("mock controls", () => {
  it("reads durations as the API accepts them", () => {
    expect(parseDuration(" 15M ")).toMatchObject({ ok: true, text: "15m", seconds: 900 })
    expect(parseDuration("1h30m")).toMatchObject({ ok: true, seconds: 5400 })
    expect(parseDuration("30d")).toMatchObject({ ok: true, seconds: 30 * 86_400 })

    for (const bad of ["", "15", "m", "0m", "31d", "1w", "-5m", "1.5h"])
      expect(parseDuration(bad).ok).toBe(false)

    for (const preset of CLOCK_PRESETS) expect(parseDuration(preset).ok).toBe(true)
  })

  it("advances the clock with a checked duration and never sends a bad one", async () => {
    const { api, calls } = recording(() => ({ clock_at: "2026-10-03T11:00:00Z", feed: feed(4) }))
    const bad = await advanceClock({ api, previewId: PID, raw: "0s", after: null })

    expect(bad).toEqual({ ok: false, error: "The duration must be more than zero." })
    expect(calls).toHaveLength(0)
    const moved = await advanceClock({ api, previewId: PID, raw: "1H", after: id(3) })

    expect(moved).toMatchObject({ ok: true, text: "1h", clockAt: "2026-10-03T11:00:00Z" })
    expect(calls[0]).toMatchObject({ method: "POST", url: `/v1/builder/previews/${PID}/clock` })
    expect(calls[0]?.body).toEqual({ advance: "1h", after: id(3) })
  })

  it("sends a mock event without a key (the record the chat waits on) unless one is given", async () => {
    const { api, calls } = recording()

    await sendMockEvent({
      api,
      previewId: PID,
      event: { source: "instance_operation", status: "SUCCEEDED" },
      after: id(5),
    })
    await sendMockEvent({
      api,
      previewId: PID,
      event: { source: "instance_operation", status: "SUCCEEDED", key: "  " },
      after: id(5),
    })
    await sendMockEvent({
      api,
      previewId: PID,
      event: { source: "instance_operation", status: "FAILED", key: "ord-1" },
      after: null,
    })
    expect(calls.map((c) => c.body)).toEqual([
      { source: "instance_operation", status: "SUCCEEDED", after: id(5) },
      { source: "instance_operation", status: "SUCCEEDED", after: id(5) },
      { source: "instance_operation", status: "FAILED", key: "ord-1", after: null },
    ])
    expect(calls[0]?.url).toBe(`/v1/builder/previews/${PID}/events`)
    expect(statusesFor(OPTIONS, "instance_operation")).toEqual(["SUCCEEDED", "FAILED"])
    expect(statusesFor(OPTIONS, "nope")).toEqual([])
  })

  it("labels statuses in plain words, with the labels the API sends", () => {
    expect(eventChoices(OPTIONS, "instance_operation")).toEqual([
      { value: "SUCCEEDED", label: "Succeeded" },
      { value: "FAILED", label: "Failed" },
    ])
    const labelled = {
      ...OPTIONS,
      event_sources: [
        {
          name: "maintenance",
          title: "Maintenance updates",
          statuses: ["ENGINEER_ASSIGNED", "DONE"],
          status_labels: { ENGINEER_ASSIGNED: "Engineer assigned" },
        },
      ],
    } satisfies PreviewOptions

    expect(eventChoices(labelled, "maintenance")).toEqual([
      { value: "ENGINEER_ASSIGNED", label: "Engineer assigned" },
      { value: "DONE", label: "Done" },
    ])
  })

  it("follows what the chat waits for: one plain button per update, no key field, clock jumps", () => {
    const html = drawControls({
      kind: "event",
      nodeId: "wait_restart",
      graph: "g1@3",
      source: "instance_operation",
    })

    expect(html).toContain("Send a system update (the restart system)")

    for (const text of [
      "Succeeded",
      "Failed",
      "5 minutes",
      "1 hour",
      "1 day",
      "Try another customer",
      "Close test chat",
    ])
      expect(html).toContain(text)

    expect(html).not.toContain("Event key")
    expect(html).not.toContain("key (default")
  })

  it("folds the update control away while the chat waits for the customer", () => {
    const html = drawControls({ kind: "customer", nodeId: "ask", graph: "g1@3" })

    expect(html).not.toContain("Send a system update (")
    expect(html).toContain("Send a system update")
  })
})

const draw = (s: PreviewSession) =>
  renderToStaticMarkup(
    createElement(
      MemoryRouter,
      null,
      createElement(PreviewBar, {
        session: s,
        graphs: [
          {
            graph_id: "g1",
            title: "Restart an instance",
            kind: "ROOT",
            versions: [],
            active: 3,
            draft_revision: 7,
          },
        ],
        customer: null,
        now: Date.parse("2026-10-03T10:10:00Z"),
        restarting: false,
        canReplay: true,
        onReplay: () => undefined,
        onRestart: () => undefined,
      }),
    ),
  )

describe("preview bar", () => {
  it("names the workflow in plain words; refs, turns left and expiry sit under Engineering details", () => {
    const html = draw(session())

    expect(html).toContain("Test chat")
    expect(html).toContain("Restart an instance")
    expect(html).toContain("your latest saved changes")
    expect(html).toContain("nothing reaches real customers")
    expect(html).toContain("The default test customer")
    const details = html.slice(html.indexOf("Engineering details"))

    expect(details).toContain("the draft of g1 (revision 7)")
    expect(details).toContain("g1@3")
    expect(details).toContain("200")
    expect(details).toContain("in 20 min")
    expect(html.slice(0, html.indexOf("Engineering details"))).not.toMatch(/revision|g1@3/)
    expect(html).not.toContain("Your draft changed")
  })

  it("offers to replay the chat on the new version when the draft changed", () => {
    const html = draw(session({ stale: true, current_revision: 9 }))

    expect(html).toContain("Your draft changed —")
    expect(html).toContain("Replay this chat on the new version")
    expect(html).toContain("Start over on the new version")
    expect(html).not.toContain("Restart on revision")
  })

  it("notes a retired version and the world’s notes", () => {
    const base = session()
    const html = draw(
      session({
        target: {
          ...base.target,
          kind: "version",
          version: 1,
          revision: null,
          target_ref: "g1@1",
          retired: true,
        },
        notes: ["other@1 left out of this world"],
      }),
    )

    expect(html).toContain("This version is retired")
    expect(html).toContain("other@1 left out of this world")
  })

  it("warns in plain words when the draft it runs has errors (draft_errors)", () => {
    expect(draw(session())).not.toContain("preview-draft-errors")
    const html = draw(
      session({
        draft_errors: [
          { code: "V029", severity: "error", message: "empty text", yaml_path: "responses.hello" },
        ],
      }),
    )

    expect(html).toContain('data-testid="preview-draft-errors"')
    expect(html).toContain("This draft has a problem")
    // The subject is named.
    expect(html).toContain("The message ‘Hello’ is empty.")
    expect(html).not.toContain("V029")
  })
})

const caller = (sub: string) => ({ nodes: { run: { type: "SUBGRAPH", graph: sub } } })

describe("subgraph inputs", () => {
  const spec = {
    interface: {
      inputs: {
        purpose: { type: "string", required: false },
        count: { type: "int" },
        amount: { type: "decimal" },
        urgent: { type: "bool" },
        level: { type: "enum[L0, L1, L2]" },
        tags: { type: "list<string>", required: false },
      },
    },
  }

  it("builds a typed field per declared input (required unless said otherwise)", () => {
    const fields = inputFields(spec)

    expect(fields.map((f) => [f.name, f.widget.kind, f.required])).toEqual([
      ["purpose", "text", false],
      ["count", "number", true],
      ["amount", "number", true],
      ["urgent", "bool", true],
      ["level", "enum", true],
      ["tags", "json", false],
    ])
    expect(widgetFor("enum[A,B]")).toEqual({ kind: "enum", values: ["A", "B"] })
    expect(widgetFor("date")).toMatchObject({ kind: "text" })
    expect(widgetFor("local.Thing").kind).toBe("json")
  })

  it("turns the form into the JSON the harness takes, leaving out empty optional fields", () => {
    const fields = inputFields(spec)

    expect(
      readInputs(fields, { count: "3", amount: "12.50", urgent: true, level: "L1", tags: '["a"]' }),
    ).toEqual({
      ok: true,
      inputs: { count: 3, amount: "12.50", urgent: true, level: "L1", tags: ["a"] },
    })
  })

  it("names each field that does not read", () => {
    const result = readInputs(inputFields(spec), {
      count: "2.5",
      amount: "x",
      level: "L9",
      tags: "[",
    })

    expect(result.ok).toBe(false)

    if (!result.ok)
      expect(Object.keys(result.errors).toSorted()).toEqual(
        ["amount", "count", "level", "tags"].toSorted(),
      )

    const missing = readInputs(inputFields(spec), {})

    expect(missing.ok ? [] : Object.keys(missing.errors).toSorted()).toEqual([
      "amount",
      "count",
      "level",
    ])
  })

  it("lists the stored root versions that pin a subgraph version (via caller)", () => {
    const roots = [
      { graphId: "b", version: 1, spec: caller("sub@1") },
      { graphId: "a", version: 2, spec: caller("sub@1") },
      { graphId: "a", version: 3, spec: caller("sub@2") },
    ]

    expect(callersPinning(roots, "sub@1")).toEqual(["a@2", "b@1"])
    expect(callersPinning(roots, "sub@9")).toEqual([])
  })
})

describe("targets and trace links", () => {
  it("maps chat targets to the API and matches open sessions to them", () => {
    expect(apiTarget({ kind: "version", graphId: "g1", version: 2 })).toEqual({
      kind: "version",
      graph_id: "g1",
      version: 2,
    })
    expect(apiTarget({ kind: "draft", graphId: "g1" })).toEqual({ kind: "draft", graph_id: "g1" })
    expect(apiTarget({ kind: "draft", graphId: "g1" }, 8)).toEqual({
      kind: "draft",
      graph_id: "g1",
      revision: 8,
    })
    expect(servesTarget(session(), { kind: "draft", graphId: "g1" })).toBe(true)
    expect(servesTarget(session(), { kind: "version", graphId: "g1", version: 3 })).toBe(false)
  })

  it("reads the start intents of a root graph", () => {
    expect(intentIds({ intents: [{ id: "PAY" }, { id: "ASK" }, { nope: 1 }] })).toEqual([
      "PAY",
      "ASK",
    ])
    expect(intentIds({})).toEqual([])
  })

  it("links a target_ref to the exact version or the draft, focused on the node", () => {
    expect(canvasPath(defined(parseTargetRef("g1@3"), "target ref g1@3"), "confirm_one")).toBe(
      "/graphs/g1/v/3?focus=confirm_one",
    )
    expect(canvasPath(defined(parseTargetRef("g1@draft:7"), "target ref g1@draft:7"), null)).toBe(
      "/graphs/g1/draft",
    )
    expect(canvasPath(defined(parseTargetRef("g1@draft:7"), "target ref g1@draft:7"), "ask")).toBe(
      "/graphs/g1/draft?focus=ask",
    )
    expect(parseTargetRef("preview_harness")).toBeNull()
    expect(parseTargetRef(null)).toBeNull()
  })

  it("links a world graph to what it stands for: the draft for its installed version, none for the harness", () => {
    expect(worldRefLink("g1@3", session())).toEqual({ kind: "draft", graphId: "g1", revision: 7 })
    expect(worldRefLink("sub@1", session())).toEqual({
      kind: "version",
      graphId: "sub",
      version: 1,
    })
    const harnessed = session({ world: { ...session().world, harness: "preview_harness@1" } })

    expect(worldRefLink("preview_harness@1", harnessed)).toBeNull()
  })

  it("finds the graph that holds a node: the target, else a subgraph it pins", () => {
    const root = { kind: "version" as const, graphId: "root", version: 2 }
    const rootSpec = { nodes: { start: { type: "RESPOND" } } }
    const pinned = [
      { graphId: "sub", version: 1, spec: { nodes: { confirm_one: { type: "CONFIRM" } } } },
    ]

    expect(nodeHome({ home: root, homeSpec: rootSpec, nodeId: "start", pinned })).toBe(root)
    expect(nodeHome({ home: root, homeSpec: rootSpec, nodeId: "confirm_one", pinned })).toEqual({
      kind: "version",
      graphId: "sub",
      version: 1,
    })
    expect(nodeHome({ home: root, homeSpec: rootSpec, nodeId: "elsewhere", pinned })).toBe(root)
  })

  it("says how long until expiry", () => {
    const now = Date.parse("2026-10-03T10:00:00Z")

    expect(timeLeft("2026-10-03T10:00:30Z", now)).toBe("in 30 s")
    expect(timeLeft("2026-10-03T10:20:00Z", now)).toBe("in 20 min")
    expect(timeLeft("2026-10-03T09:00:00Z", now)).toBe("expired")
  })
})

describe("preview refusals in plain words", () => {
  it.each([
    "NOT_PREVIEWABLE",
    "PREVIEW_LIMIT",
    "REFUSED",
    "NOT_FOUND",
    "CONFLICT",
    "INVALID",
    "BAD_REQUEST",
  ])("explains %s for a preview", (code) => {
    const why = explainPreview(code)

    expect(why.meaning.length).toBeGreaterThan(20)
    expect(why.action.length).toBeGreaterThan(10)
  })

  it("says in plain words why a test chat is refused, never server settings", () => {
    for (const text of Object.values(PREVIEW_EXPLANATIONS).flatMap((e) => [
      e.title,
      e.meaning,
      e.action,
    ]))
      expect(text).not.toMatch(/RE_BUILDER|GOOGLE_API_KEY|README|engine-api|preview/i)

    expect(PREVIEW_EXPLANATIONS.REFUSED?.action).toContain("administrator")
    expect(EXPLANATIONS.PREVIEW_LIMIT?.meaning).not.toMatch(/RE_BUILDER|PREVIEW/)
    expect(explainPreview("NOT_PREVIEWABLE")).toBe(EXPLANATIONS.NOT_PREVIEWABLE)
    expect(explainPreview("SOMETHING_NEW").title).toBe("SOMETHING_NEW")
  })
})
