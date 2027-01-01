import type { Icon } from "@phosphor-icons/react"
import {
  AppWindowIcon,
  BroadcastIcon,
  ChatsCircleIcon,
  ChatTeardropTextIcon,
  FlowArrowIcon,
  PlugsConnectedIcon,
  QuestionIcon,
} from "@phosphor-icons/react"

import { routes } from "@/shared/config/routes"

export interface NavItem {
  label: string
  to: string
  icon: Icon
  /** Other paths (and their sub-paths) that also mark this item as the current one. */
  also?: readonly string[]
  /** For the end-to-end tests. */
  testId?: string
}

/** The menu's pages, in order. */
export const NAV: readonly NavItem[] = [
  {
    label: "Workflows",
    to: routes.library(),
    icon: FlowArrowIcon,
    also: [routes.newGraph(), "/graphs"],
  },
  { label: "Live workflows", to: routes.live(), icon: BroadcastIcon, testId: "shell-live" },
  { label: "Test chat", to: routes.chat(), icon: ChatTeardropTextIcon },
  {
    label: "Live web chat",
    to: routes.liveChats(),
    icon: AppWindowIcon,
    testId: "shell-live-chat",
  },
  {
    label: "Conversations",
    to: routes.conversations(),
    icon: ChatsCircleIcon,
    testId: "shell-conversations",
  },
  {
    label: "Connections",
    to: routes.connections(),
    icon: PlugsConnectedIcon,
    testId: "shell-connections",
  },
]

/** The guide, kept apart from the menu at the foot of the sidebar. */
export const GUIDE: NavItem = {
  label: "Guide",
  to: routes.help(),
  icon: QuestionIcon,
  testId: "shell-guide",
}

/** The item whose path, or one of its `also` paths, is the current path or a parent of it. */
export function isActive(item: NavItem, pathname: string): boolean {
  return [item.to, ...(item.also ?? [])].some(
    (path) => pathname === path || (path !== "/" && pathname.startsWith(`${path}/`)),
  )
}
