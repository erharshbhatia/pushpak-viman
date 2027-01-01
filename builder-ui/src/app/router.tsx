/**
 * Routes: `/` library; `/graphs/:graphId` detail;
 * `/graphs/:graphId/v/:version` version view, `…/tests` its tests (read-only); `/graphs/:graphId/diff?a=1&b=2|draft` diff;
 * `/graphs/:graphId/draft` editor with tabs Canvas | Settings | Scenarios | Publish; `/new` new
 * graph or import; `/live` intents → root graphs → active versions, `/chat?target=…` the
 * test chat; `/live-chat` the saved chats, `/live-chat/new` a full-screen chat and
 * `/live-chat/saved/:id` a saved one; `/conversations` every stored chat and `/conversations/:id`
 * one; `/s/:token` a saved chat's view-only link, outside the console frame; `/help` and `/help/:topic#anchor` the guide; `/connections` the installed connectors,
 * read only.
 * Pages that draw a canvas load lazily, so the library does not pull in xyflow and elkjs.
 */
import { lazy, Suspense, type ReactNode } from "react"
import { createBrowserRouter, type RouteObject } from "react-router-dom"

import { CanvasTab, PublishTab, ScenariosTab, SettingsTab } from "@/pages/draft/tabs"
import { Loading } from "@/shared/ui/loading"

import { ConsoleContent } from "./layouts/console-shell/ConsoleContent"

const DraftLayout = lazy(() => import("@/pages/draft").then((m) => ({ default: m.DraftLayout })))
const NewGraphPage = lazy(() => import("@/pages/draft").then((m) => ({ default: m.NewGraphPage })))
const HelpPage = lazy(() => import("@/pages/help").then((m) => ({ default: m.HelpPage })))
const LibraryPage = lazy(() => import("@/pages/library").then((m) => ({ default: m.LibraryPage })))
const GraphDetailPage = lazy(() =>
  import("@/pages/detail").then((m) => ({ default: m.GraphDetailPage })),
)
const VersionPage = lazy(() => import("@/pages/view").then((m) => ({ default: m.VersionPage })))
const VersionTestsPage = lazy(() =>
  import("@/pages/view").then((m) => ({ default: m.VersionTestsPage })),
)
const DiffPage = lazy(() => import("@/pages/diff").then((m) => ({ default: m.DiffPage })))
const LivePage = lazy(() => import("@/pages/live").then((m) => ({ default: m.LivePage })))
const ChatPage = lazy(() => import("@/pages/chat").then((m) => ({ default: m.ChatPage })))
const LiveChatsPage = lazy(() => import("@/pages/chat").then((m) => ({ default: m.LiveChatsPage })))
const NewLiveChatPage = lazy(() =>
  import("@/pages/chat").then((m) => ({ default: m.NewLiveChatPage })),
)
const SavedChatPage = lazy(() => import("@/pages/chat").then((m) => ({ default: m.SavedChatPage })))
const SharedChatPage = lazy(() =>
  import("@/pages/chat").then((m) => ({ default: m.SharedChatPage })),
)
const ConversationsPage = lazy(() =>
  import("@/pages/chat").then((m) => ({ default: m.ConversationsPage })),
)
const ConversationPage = lazy(() =>
  import("@/pages/chat").then((m) => ({ default: m.ConversationPage })),
)
const ConnectionsPage = lazy(() =>
  import("@/pages/connections").then((m) => ({ default: m.ConnectionsPage })),
)
const ShellRoute = lazy(() =>
  import("./layouts/console-shell/ShellRoute").then((m) => ({ default: m.ShellRoute })),
)
const NotFoundPage = lazy(() =>
  import("@/pages/not-found").then((m) => ({ default: m.NotFoundPage })),
)

function load(page: ReactNode): ReactNode {
  return <Suspense fallback={<Loading />}>{page}</Suspense>
}

export const routeTree: RouteObject[] = [
  // A view-only link: no menu and nothing of the console around it.
  { path: "s/:token", element: load(<SharedChatPage />) },
  {
    element: load(<ShellRoute />),
    children: [
      { index: true, element: <ConsoleContent>{load(<LibraryPage />)}</ConsoleContent> },
      { path: "help", element: load(<HelpPage />) },
      { path: "help/:topic", element: load(<HelpPage />) },
      {
        path: "connections",
        element: <ConsoleContent>{load(<ConnectionsPage />)}</ConsoleContent>,
      },
      {
        path: "graphs/:graphId",
        element: <ConsoleContent>{load(<GraphDetailPage />)}</ConsoleContent>,
      },
      {
        path: "graphs/:graphId/v/:version/tests",
        element: <ConsoleContent>{load(<VersionTestsPage />)}</ConsoleContent>,
      },
      { path: "live", element: <ConsoleContent>{load(<LivePage />)}</ConsoleContent> },
      { path: "chat", element: <ConsoleContent>{load(<ChatPage />)}</ConsoleContent> },
      { path: "live-chat", element: <ConsoleContent>{load(<LiveChatsPage />)}</ConsoleContent> },
      {
        path: "conversations",
        element: <ConsoleContent>{load(<ConversationsPage />)}</ConsoleContent>,
      },
      // Chat screens: like the canvas pages, they lay out their own full-height area.
      { path: "live-chat/new", element: load(<NewLiveChatPage />) },
      { path: "live-chat/saved/:savedChatId", element: load(<SavedChatPage />) },
      { path: "conversations/:conversationId", element: load(<ConversationPage />) },
      // Canvas pages: they lay out their own full-height area.
      { path: "graphs/:graphId/v/:version", element: load(<VersionPage />) },
      { path: "graphs/:graphId/diff", element: load(<DiffPage />) },
      {
        path: "graphs/:graphId/draft",
        element: load(<DraftLayout />),
        children: [
          { index: true, element: load(<CanvasTab />) },
          { path: "settings", element: load(<SettingsTab />) },
          { path: "scenarios", element: load(<ScenariosTab />) },
          { path: "publish", element: load(<PublishTab />) },
        ],
      },
      { path: "new", element: load(<NewGraphPage />) },
      // Ranks below every path above, so it only catches addresses nothing else matches.
      { path: "*", element: <ConsoleContent>{load(<NotFoundPage />)}</ConsoleContent> },
    ],
  },
]

export function createAppRouter() {
  return createBrowserRouter(routeTree)
}
