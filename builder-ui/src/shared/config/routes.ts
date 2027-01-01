/** Every route of the app, as path builders (pages and links use these, never string literals). */
import { targetQuery, type ChatTarget } from "./chat-target"

const seg = encodeURIComponent

interface DiffInput {
  graphId: string
  a: number
  b: number | "draft"
}

export const routes = {
  library: () => "/",
  /** New graph or import a document. */
  newGraph: () => "/new",
  graph: (graphId: string) => `/graphs/${seg(graphId)}`,
  version: (graphId: string, version: number) => `/graphs/${seg(graphId)}/v/${version}`,
  /** A stored version's tests, read-only. */
  versionTests: (graphId: string, version: number) => `/graphs/${seg(graphId)}/v/${version}/tests`,
  /** `b` may be a version number or `draft`. */
  diff: ({ graphId, a, b }: DiffInput) => `/graphs/${seg(graphId)}/diff?a=${a}&b=${b}`,
  /** The guide; `features/help/lib/refs.ts` builds links to a topic and anchor. */
  help: () => "/help",
  draft: (graphId: string, tab: DraftTab = "canvas") =>
    `/graphs/${seg(graphId)}/draft${tab === "canvas" ? "" : `/${tab}`}`,
  /** Which graph serves each intent, on which channels, with which menu buttons. */
  live: () => "/live",
  /** The test chat and what it talks to; the first live workflow by default. */
  chat: (target?: ChatTarget) => (target ? `/chat?${targetQuery(target)}` : "/chat"),
  /** Saved chats, and starting a full-screen chat with the live workflows. */
  liveChats: () => "/live-chat",
  newLiveChat: () => "/live-chat/new",
  savedChat: (savedChatId: string) => `/live-chat/saved/${seg(savedChatId)}`,
  /** A saved chat's view-only link, outside the console. */
  sharedChat: (token: string) => `/s/${seg(token)}`,
  /** Every stored chat, and one chat's transcript. */
  conversations: () => "/conversations",
  conversation: (conversationId: string) => `/conversations/${seg(conversationId)}`,
  /** Installed connectors, read only; with an id, that connector's card. */
  connections: (connectorId?: string) =>
    connectorId ? `/connections#${connectorAnchor(connectorId)}` : "/connections",
}

/** The element id of a connector's card on the Connections page. */
export function connectorAnchor(connectorId: string): string {
  return `connector-${connectorId.replace(/[^A-Za-z0-9_-]/g, "_")}`
}

/** The draft editor's tabs, as their path segments, in the order the header shows them. */
export const DRAFT_TABS = ["canvas", "settings", "scenarios", "publish"] as const
export type DraftTab = (typeof DRAFT_TABS)[number]

/** The draft editor's Tests tab with one test picked (`?test=`). */
export function draftTestPath({ graphId, testId }: { graphId: string; testId: string }): string {
  return `${routes.draft(graphId, "scenarios")}?test=${encodeURIComponent(testId)}`
}

/** The chat page with a preview of `target` started at once (`go=1`). */
export function previewChatPath(
  target: Extract<ChatTarget, { kind: "version" | "draft" }>,
): string {
  return `${routes.chat(target)}&go=1`
}
