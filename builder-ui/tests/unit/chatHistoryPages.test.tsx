// @vitest-environment jsdom
/**
 * Conversations and Live web chat: the list with its filters in the address and its paging, one
 * chat's page, saving (twice keeps the link), renaming and deleting, and what a view-only link
 * shows. A real backend is covered by tests/e2e/web-chat.spec.ts.
 */
import { cleanup, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import {
  ConversationPage,
  ConversationsPage,
  LiveChatsPage,
  NewLiveChatPage,
  SavedChatPage,
  SharedChatPage,
} from "@/pages/chat"
import { defined } from "@/shared/lib/defined"
import { parseJson } from "@/shared/lib/json"

import {
  CONVERSATION,
  conversationRow,
  fakeChatHistory,
  GRAPHS,
  MESSAGES,
  SAVED,
  savedChat,
  TOKEN,
  transcript,
} from "./support/chat-history"
import { previewOptions } from "./support/dto-factories"
import { objectAt, textAt } from "./support/json"
import {
  fakeFetch,
  json,
  problem,
  renderRoutes,
  stubMatchMedia,
  type Answer,
  type FetchCall,
} from "./support/render"
import { pickOption } from "./support/select"

beforeEach(() => {
  stubMatchMedia()
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

const ROUTES = [
  { path: "/conversations", element: <ConversationsPage /> },
  { path: "/conversations/:conversationId", element: <ConversationPage /> },
  { path: "/live-chat", element: <LiveChatsPage /> },
  { path: "/live-chat/new", element: <NewLiveChatPage /> },
  { path: "/live-chat/saved/:savedChatId", element: <SavedChatPage /> },
  { path: "/s/:token", element: <SharedChatPage /> },
  { path: "*", element: <p>Elsewhere</p> },
]

/** The app's chat pages at `path`, with both APIs answered by one fake `fetch`. */
function open(path: string, answer: Answer) {
  const { fetch, calls } = fakeFetch(answer)

  vi.stubGlobal("fetch", fetch)

  return { ...renderRoutes(ROUTES, path, { fetch }), calls }
}

const queryOf = (call: FetchCall) => new URL(call.url, "http://test").searchParams
const bodyOf = (call: FetchCall) => objectAt(parseJson(textAt(call.body)))
const listCalls = (calls: readonly FetchCall[]) =>
  calls.filter((c) => c.path === "/v1/chat/conversations").map(queryOf)

const page = (patch: object = {}) =>
  json({ items: [conversationRow()], total: 1, next_cursor: null, ...patch })
const listing =
  (answer: (query: URLSearchParams) => Response): Answer =>
  (call) => {
    if (call.path === "/graphs") return json(GRAPHS)

    return call.path === "/v1/chat/conversations" ? answer(queryOf(call)) : null
  }

const none = () => page({ items: [], total: 0 })

describe("Conversations", () => {
  it("lists a chat with its masked contact, words, workflow by name, language and status", async () => {
    open(
      "/conversations",
      listing(() => page()),
    )
    const row = await screen.findByTestId("conversation-row")

    expect(
      within(row).getByRole("link", { name: "Open the chat with ••••0001" }).getAttribute("href"),
    ).toBe(`/conversations/${CONVERSATION}`)
    await waitFor(() => expect(row.textContent).toContain("Restart an instance"))

    for (const words of ["restart gpu-nil-01", "English", "Open", "Website chat"])
      expect(row.textContent).toContain(words)

    expect(screen.getByTestId("conversation-range").textContent).toBe("1 chat")
  })

  it("keeps the search and filters in the address, and asks the engine for them", async () => {
    const { calls, router } = open(
      "/conversations?status=open",
      listing(() => page()),
    )

    await screen.findByTestId("conversation-row")
    expect(listCalls(calls)[0]?.get("status")).toBe("open")
    await userEvent.type(screen.getByLabelText("Search conversations"), "restart{Enter}")
    await pickOption(screen.getByLabelText("Language"), /Hindi/)
    await pickOption(screen.getByLabelText("Workflow"), "Restart an instance")
    await waitFor(() =>
      expect(router.state.location.search).toBe(
        "?q=restart&status=open&language=hi&workflow=restart_instance",
      ),
    )
    await waitFor(() => {
      const last = defined(listCalls(calls).at(-1), "the last list call")

      expect(Object.fromEntries(last)).toEqual({
        q: "restart",
        status: "open",
        language: "hi",
        graph_id: "restart_instance",
        limit: "25",
      })
    })
    await userEvent.click(screen.getByRole("button", { name: "Clear" }))
    expect(router.state.location.search).toBe("")
    expect(screen.getByLabelText<HTMLInputElement>("Search conversations").value).toBe("")
  })

  it("searches a whole phone number without putting it in the address", async () => {
    const { calls, router } = open(
      "/conversations",
      listing(() => page()),
    )

    await screen.findByTestId("conversation-row")
    await userEvent.type(screen.getByLabelText("Search conversations"), "5550100001{Enter}")
    await waitFor(() => expect(listCalls(calls).at(-1)?.get("q")).toBe("5550100001"))
    expect(router.state.location.search).toBe("")
  })

  it("pages forward and back, and a new filter starts at page 1", async () => {
    const { calls } = open(
      "/conversations",
      listing((query) =>
        query.get("cursor") === "c2"
          ? page({ items: [conversationRow({ contact: "••••0002" })], total: 26 })
          : page({ total: 26, next_cursor: "c2" }),
      ),
    )

    await screen.findByText("••••0001")
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Previous" }).disabled).toBe(true)
    await userEvent.click(screen.getByRole("button", { name: "Next" }))
    expect(await screen.findByText("••••0002")).toBeTruthy()
    expect(screen.getByTestId("conversation-range").textContent).toBe("26–26 of 26")
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Next" }).disabled).toBe(true)
    await pickOption(screen.getByLabelText("Status"), "Closed")
    await waitFor(() => {
      expect(listCalls(calls).at(-1)?.get("status")).toBe("closed")
      expect(listCalls(calls).at(-1)?.has("cursor")).toBe(false)
    })
  })

  it("says when there are none, when none match, and when the list cannot be read", async () => {
    open("/conversations", listing(none))
    expect(await screen.findByText("No conversations yet")).toBeTruthy()
    cleanup()
    open("/conversations?q=zebra", listing(none))
    expect(await screen.findByText("No chat matches")).toBeTruthy()
    await userEvent.click(screen.getByRole("button", { name: "Clear the search and filters" }))
    expect(await screen.findByText("No conversations yet")).toBeTruthy()
    cleanup()
    open(
      "/conversations",
      listing(() => problem(503, "UNAVAILABLE", "the database is away")),
    )
    expect((await screen.findByRole("alert")).textContent).toContain("the database is away")
  })

  it("shows one chat: words as text, its workflow's version, how it was decided, and a cut", async () => {
    open(`/conversations/${CONVERSATION}`, (call) =>
      call.path === "/graphs" ? json(GRAPHS) : json(transcript({ truncated: true })),
    )
    const words = await screen.findByTestId("transcript")

    // Markup in a message stays text.
    expect(words.textContent).toContain("restart <b>gpu-nil-01</b>")
    expect(words.querySelector("b")).toBeNull()
    expect(screen.getByTestId("transcript-truncated").textContent).toContain("latest 2 messages")
    expect(
      (await screen.findByRole("link", { name: "Restart an instance, version 2" })).getAttribute(
        "href",
      ),
    ).toBe("/graphs/restart_instance/v/2")
    expect(screen.getByTestId("trace-plain").textContent).toBe(
      "Started ‘Restart an instance’ (understood by AI)",
    )
  })

  it("saves a chat with a link, and saving again keeps the link", async () => {
    const api = fakeChatHistory()
    const { calls } = open(`/conversations/${CONVERSATION}`, api.answer)

    await userEvent.click(await screen.findByRole("button", { name: "Save & share" }))
    const dialog = await screen.findByRole("dialog")

    expect(dialog.textContent).toContain("only on this computer")
    expect(dialog.textContent).toContain("there is no sign-in")
    await userEvent.type(within(dialog).getByLabelText("Name"), "My demo")
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }))
    const link = await within(dialog).findByTestId<HTMLInputElement>("share-link")

    expect(link.value).toBe(`${window.location.origin}/s/${TOKEN}`)
    api.grow(5)
    await userEvent.click(within(dialog).getByRole("button", { name: "Save again" }))
    await waitFor(() =>
      expect(within(dialog).getByTestId("save-state").textContent).toContain("5 messages"),
    )
    expect(link.value).toBe(`${window.location.origin}/s/${TOKEN}`)
    const saves = calls.filter((c) => c.method === "POST").map(bodyOf)

    // The second save sends no name, so the chat keeps the one it has.
    expect(saves).toEqual([
      { conversation_id: CONVERSATION, name: "My demo" },
      { conversation_id: CONVERSATION },
    ])
  })

  it("says when the link is behind the chat", async () => {
    open(`/conversations/${CONVERSATION}`, (call) =>
      call.path === "/graphs"
        ? json(GRAPHS)
        : json(transcript({ saved: savedChat(), conversation: conversationRow({ messages: 6 }) })),
    )
    await userEvent.click(await screen.findByRole("button", { name: "Save & share" }))
    expect((await screen.findByTestId("save-state")).textContent).toContain(
      "the chat now has 6. Save again",
    )
  })

  it("says when there is no such chat", async () => {
    open("/conversations/nope", () => problem(404, "NOT_FOUND", "no such conversation"))
    expect(await screen.findByText("No such conversation")).toBeTruthy()
  })
})

describe("Live web chat", () => {
  it("finds a saved chat by name, renames it, and deletes it only after a question", async () => {
    const api = fakeChatHistory({ saved: savedChat() })

    open("/live-chat", api.answer)
    await screen.findByRole("link", { name: "Restart demo" })
    await userEvent.type(screen.getByLabelText("Search saved chats by name"), "zebra")
    expect(screen.queryByTestId("saved-chat-row")).toBeNull()
    await userEvent.clear(screen.getByLabelText("Search saved chats by name"))

    await userEvent.click(screen.getByRole("button", { name: "Rename Restart demo" }))
    const name = within(await screen.findByRole("dialog")).getByLabelText("Name")

    await userEvent.clear(name)
    await userEvent.type(name, "New name{Enter}")
    await screen.findByRole("link", { name: "New name" })

    await userEvent.click(screen.getByRole("button", { name: "Delete New name" }))
    const question = await screen.findByRole("alertdialog")

    expect(question.textContent).toContain("Its link stops working")
    expect(api.saved()).not.toBeNull()
    await userEvent.click(within(question).getByRole("button", { name: "Delete" }))
    expect(await screen.findByText("No saved chats yet")).toBeTruthy()
    expect(api.saved()).toBeNull()
  })

  it("copies a saved chat's link", async () => {
    const api = fakeChatHistory({ saved: savedChat() })
    const user = userEvent.setup()

    open("/live-chat", api.answer)
    await user.click(await screen.findByRole("button", { name: "Copy the link to Restart demo" }))
    expect(await navigator.clipboard.readText()).toBe(`${window.location.origin}/s/${TOKEN}`)
  })

  it("opens a saved chat with its trace off, and goes back to the list once it is deleted", async () => {
    const api = fakeChatHistory({ saved: savedChat() })
    const { router } = open(`/live-chat/saved/${SAVED}`, api.answer)

    await screen.findByRole("heading", { name: "Restart demo" })
    expect(screen.queryByTestId("trace-row")).toBeNull()
    await userEvent.click(screen.getByRole("button", { name: "Trace" }))
    expect(screen.getByTestId("trace-row")).toBeTruthy()
    await userEvent.click(screen.getByRole("button", { name: "Delete" }))
    await userEvent.click(
      within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Delete" }),
    )
    await waitFor(() => expect(router.state.location.pathname).toBe("/live-chat"))
  })

  it("starts a new chat as the picked demo customer and shows no key", async () => {
    const { calls, container } = open("/live-chat/new", (call) => {
      if (call.path === "/graphs") return json(GRAPHS)

      if (call.path === "/previews/options") return json(OPTIONS)

      if (call.path === "/v1/chat/sessions")
        return json({
          conversation_id: CONVERSATION,
          cursor: defined(MESSAGES[1], "the reply").id,
          messages: [MESSAGES[1]],
        })

      return null
    })

    expect((await screen.findByLabelText("Customer")).textContent).toContain("Nilgiri Vision Labs")
    await userEvent.click(screen.getByRole("button", { name: "Start chat" }))
    expect(await screen.findByText("Shall I restart it?")).toBeTruthy()
    expect(screen.getByText("Chatting as Nilgiri Vision Labs")).toBeTruthy()
    expect(container.innerHTML).not.toContain("5550100001")
    const opened = calls.filter((c) => c.path === "/v1/chat/sessions").map(bodyOf)

    expect(opened).toEqual([{ user_key: "5550100001", new: true }])
    // The reply is on its way after a choice is tapped: the assistant is typing.
    await userEvent.click(screen.getByRole("button", { name: "Yes" }))
    expect(await screen.findByTestId("typing")).toBeTruthy()
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "No" }).disabled).toBe(true)
  })
})

const OPTIONS = previewOptions({
  fixtures: [
    {
      id: "healthy",
      title: "Healthy",
      summary: "One healthy GPU",
      covers: { intents: [], tools: [] },
    },
  ],
  customers: [{ fixture: "healthy", user_key: "5550100001", label: "Nilgiri Vision Labs" }],
})

describe("a view-only link", () => {
  it("shows the chat's words, read only, and nothing about how it was decided", async () => {
    const api = fakeChatHistory({ saved: savedChat() })

    open(`/s/${TOKEN}`, api.answer)
    await screen.findByRole("heading", { name: "Restart demo" })
    expect(screen.getByTestId("transcript").textContent).toContain("Shall I restart it?")
    expect(screen.getByTestId("transcript-truncated")).toBeTruthy()
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Yes" }).disabled).toBe(true)

    for (const id of ["trace-row", "trace-plain", "trace-graph-link"])
      expect(screen.queryByTestId(id)).toBeNull()

    expect(screen.queryByRole("link")).toBeNull()
    expect(screen.queryByRole("textbox")).toBeNull()
  })

  it("says plainly when it is not active", async () => {
    open("/s/gone", fakeChatHistory().answer)
    expect(await screen.findByText("This link is not active")).toBeTruthy()
    expect(screen.queryByTestId("transcript")).toBeNull()
  })
})
