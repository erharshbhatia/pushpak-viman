// @vitest-environment jsdom
/**
 * The test chat page: what the chat talks to (TargetPicker) and the chat with the live workflows
 * over `/v1/chat`. Preview conversations and their test world are covered by preview.test.tsx, connectedPreview.test.tsx and tests/e2e/chat.spec.ts, preview.spec.ts.
 */
import { cleanup, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest"

import { ChatPage } from "@/pages/chat/ui/ChatPage"
import { TargetPicker } from "@/pages/chat/ui/TargetPicker"
import type { GraphOverview } from "@/shared/api/builder/dto"
import { ORCHESTRATOR, TARGET_KIND_LABELS, type ChatTarget } from "@/shared/config/chat-target"
import { parseJson } from "@/shared/lib/json"

import { objectAt, textAt } from "./support/json"
import { fakeFetch, json, renderWithApi, stubMatchMedia } from "./support/render"
import { optionNames, pickOption } from "./support/select"

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

beforeAll(() => {
  // jsdom has no scrolling; the message box scrolls itself into view.
  Element.prototype.scrollIntoView = () => undefined
})

const published = (version: number) => ({
  version,
  status: "PUBLISHED" as const,
  published_at: "2026-11-21T10:30:00Z",
  published_by: "local",
})

const GRAPHS: GraphOverview[] = [
  {
    graph_id: "restart_instance",
    kind: "ROOT",
    title: "Restart an instance",
    versions: [published(1), published(2)],
    active: 1,
    draft_revision: 3,
  },
  {
    graph_id: "find_account",
    kind: "SUBGRAPH",
    title: "Find the customer's account",
    versions: [published(1)],
    active: null,
    draft_revision: null,
  },
]

describe("Test chat page", () => {
  it("picks a workflow's version or its changes", async () => {
    const onChange = vi.fn()

    render(
      <TargetPicker
        target={{ kind: "version", graphId: "restart_instance", version: 1 }}
        graphs={GRAPHS}
        ready
        onChange={onChange}
      />,
    )

    expect(await optionNames(screen.getByLabelText("Version"))).toContain("version 1 (live)")
    expect(await optionNames(screen.getByLabelText("Graph"))).toContain(
      "Find the customer's account (reusable part)",
    )
    await pickOption(screen.getByLabelText("Version"), "version 2")
    expect(onChange).toHaveBeenLastCalledWith({
      kind: "version",
      graphId: "restart_instance",
      version: 2,
    })
    await pickOption(screen.getByLabelText("Chat target"), TARGET_KIND_LABELS.draft)
    expect(onChange).toHaveBeenLastCalledWith({ kind: "draft", graphId: "restart_instance" })
    expect(await optionNames(screen.getByLabelText("Chat target"))).toEqual([
      TARGET_KIND_LABELS.version,
      TARGET_KIND_LABELS.draft,
      TARGET_KIND_LABELS.orchestrator,
    ])
  })

  it("offers the live workflows, which name no graph and no version", async () => {
    const onChange = vi.fn()
    const picker = (target: ChatTarget) => (
      <TargetPicker target={target} graphs={GRAPHS} ready onChange={onChange} />
    )
    const { rerender } = render(picker({ kind: "draft", graphId: "restart_instance" }))

    await pickOption(screen.getByLabelText("Chat target"), TARGET_KIND_LABELS.orchestrator)
    expect(onChange).toHaveBeenLastCalledWith(ORCHESTRATOR)
    rerender(picker(ORCHESTRATOR))
    expect(screen.queryByLabelText("Graph")).toBeNull()
    expect(screen.queryByLabelText("Version")).toBeNull()
    // Back to a test chat: the first live workflow at its live version.
    await pickOption(screen.getByLabelText("Chat target"), TARGET_KIND_LABELS.version)
    expect(onChange).toHaveBeenLastCalledWith({
      kind: "version",
      graphId: "restart_instance",
      version: 1,
    })
  })
})

const message = (n: number, text: string) => ({
  id: `01900000-0000-7000-8000-${String(n).padStart(12, "0")}`,
  direction: "out",
  at: "2026-10-03T10:00:00Z",
  text,
  choices: [],
})

/** A message in the conversation (the trace column repeats the words). */
const inChat = async (words: string) => within(await screen.findByRole("log")).findByText(words)

describe("Chat with the live workflows", () => {
  const CONVERSATION = "01900000-0000-7000-8000-0000000000c1"

  /** The page at `?target=orchestrator`, with both APIs answered by one fake `fetch`. */
  function openLiveChat() {
    const { fetch, calls } = fakeFetch((call) => {
      if (call.path === "/graphs") return json(GRAPHS)

      if (call.path === "/v1/chat/sessions") {
        const first = message(1, "Hello from Akasha Compute.")

        return json({ conversation_id: CONVERSATION, cursor: first.id, messages: [first] })
      }

      if (call.path === "/v1/chat/turns") {
        const reply = message(3, "Which instance should I restart?")

        return json({
          conversation_id: CONVERSATION,
          cursor: reply.id,
          messages: [reply],
          duplicate: false,
          queued: false,
        })
      }

      return null
    })

    // The chat client is not a builder client: it calls the global fetch.
    vi.stubGlobal("fetch", fetch)
    stubMatchMedia()
    renderWithApi(<ChatPage />, { fetch, path: "/chat?target=orchestrator" })

    const bodies = (path: string) =>
      calls.filter((c) => c.path === path).map((c) => objectAt(parseJson(textAt(c.body)), path))

    return { calls, bodies }
  }

  it("talks to /v1/chat as the shown customer and says the actions are real", async () => {
    const { calls, bodies } = openLiveChat()

    expect(await inChat("Hello from Akasha Compute.")).toBeTruthy()
    expect(screen.getByTestId("live-chat").textContent).toContain("Actions are real.")
    const user = screen.getByLabelText<HTMLInputElement>("Chatting as").value

    expect(bodies("/v1/chat/sessions")).toEqual([{ user_key: user, new: false }])
    await userEvent.type(screen.getByLabelText("Message"), "restart gpu-nil-01{Enter}")
    expect(await inChat("Which instance should I restart?")).toBeTruthy()
    expect(bodies("/v1/chat/turns")).toEqual([
      expect.objectContaining({ user_key: user, text: "restart gpu-nil-01" }),
    ])
    // Never a preview session.
    expect(calls.some((c) => c.path.startsWith("/previews"))).toBe(false)
  })

  it("switching the customer opens that customer's conversation", async () => {
    const { bodies } = openLiveChat()

    await inChat("Hello from Akasha Compute.")
    const user = screen.getByLabelText("Chatting as")
    const button = screen.getByRole<HTMLButtonElement>("button", { name: "Switch customer" })

    expect(button.disabled).toBe(true)
    await userEvent.clear(user)
    await userEvent.type(user, "customer-2")
    await userEvent.click(button)
    await waitFor(() => {
      expect(bodies("/v1/chat/sessions").at(-1)).toEqual({ user_key: "customer-2", new: false })
    })
  })
})
