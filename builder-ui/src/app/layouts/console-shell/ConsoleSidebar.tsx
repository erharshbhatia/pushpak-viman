import { PushPinIcon } from "@phosphor-icons/react"
import { useRef } from "react"
import { Link, useLocation } from "react-router-dom"

import { cn } from "@/shared/lib/cn"
import { Button } from "@/shared/ui/button"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarRail,
  SidebarTrigger,
  useSidebar,
} from "@/shared/ui/sidebar"
import { Wordmark } from "@/shared/ui/wordmark"

import { GUIDE, isActive, NAV, type NavItem } from "./nav"
import { useSidebarPeek, type SidebarPeek } from "./use-sidebar-peek"

interface ConsoleSidebarProps {
  /** The collapsed sidebar is open over the page for a look (hover or keyboard focus). */
  peek: boolean
  /** How the sidebar asks the shell to open or close the peek. */
  peekControl: SidebarPeek
  /** Keep the peeking sidebar open. */
  onPin: () => void
}

/** The sidebar: the wordmark, the menu, and the Guide at the foot. */
export function ConsoleSidebar({ peek, peekControl, onPin }: ConsoleSidebarProps) {
  const { pathname } = useLocation()
  const { state, toggleSidebar } = useSidebar()
  const collapsed = state === "collapsed"
  const hover = useSidebarPeek(peekControl)
  const monogram = useRef<HTMLButtonElement>(null)

  return (
    <Sidebar
      collapsible="icon"
      ref={hover.root}
      className="border-r border-sidebar-border"
      onMouseEnter={hover.onMouseEnter}
      onMouseLeave={hover.onMouseLeave}
      // The monogram gives way to the pin button when the sidebar opens, so focus on it must not
      // open it: Enter on it expands the menu.
      onFocus={(event) => {
        if (event.nativeEvent.target !== monogram.current) hover.onFocus()
      }}
      onBlur={hover.onBlur}
    >
      <SidebarHeader>
        {/* Both marks sit in the same spot and cross-fade, so the menu below never shifts. */}
        <div className="relative flex items-start justify-between">
          <Wordmark
            className={cn(
              "shrink-0 px-rail whitespace-nowrap",
              FADE,
              collapsed && "invisible opacity-0",
            )}
          />
          <button
            ref={monogram}
            type="button"
            onClick={toggleSidebar}
            aria-label="Expand the menu"
            tabIndex={collapsed ? 0 : -1}
            className={cn(
              "absolute top-0 left-0 flex w-11 justify-center rounded-md outline-none focus-visible:ring-2 focus-visible:ring-sidebar-ring",
              FADE,
              !collapsed && "invisible opacity-0",
            )}
          >
            <Wordmark size="monogram" />
          </button>
          <div className={cn(FADE, collapsed && "invisible opacity-0")}>
            {peek ? (
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label="Keep the menu open"
                title="Keep the menu open"
                onClick={onPin}
                className="size-[30px] text-text-tertiary hover:bg-surface hover:text-text-secondary"
              >
                <PushPinIcon aria-hidden="true" className="size-[18px]" />
              </Button>
            ) : (
              <SidebarTrigger aria-label="Collapse the menu" />
            )}
          </div>
        </div>
      </SidebarHeader>
      <SidebarContent>
        <nav aria-label="Console" className="contents">
          <SidebarGroup>
            <SidebarMenu>
              {NAV.map((item) => (
                <NavLink key={item.to} item={item} current={pathname} />
              ))}
            </SidebarMenu>
          </SidebarGroup>
        </nav>
      </SidebarContent>
      <SidebarFooter>
        <SidebarMenu>
          <NavLink item={GUIDE} current={pathname} />
        </SidebarMenu>
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  )
}

/** The header marks cross-fade: the one that is not showing stays out of the tab order too. */
const FADE = "transition-[opacity,visibility] duration-150 ease-out"

/** One menu link; the current page's is marked for the eye and for screen readers. */
function NavLink({ item, current }: { item: NavItem; current: string }) {
  const active = isActive(item, current)

  return (
    <SidebarMenuItem>
      <SidebarMenuButton
        isActive={active}
        tooltip={item.label}
        aria-current={active ? "page" : undefined}
        render={<Link to={item.to} data-testid={item.testId} />}
      >
        <item.icon />
        <span>{item.label}</span>
      </SidebarMenuButton>
    </SidebarMenuItem>
  )
}
