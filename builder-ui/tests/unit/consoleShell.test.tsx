// @vitest-environment jsdom
/**
 * The console frame (app/layouts/console-shell): the menu, which item is open, and how
 * the sidebar opens and closes.
 */
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { useState, type ReactNode } from "react"
import { MemoryRouter } from "react-router-dom"
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest"

import { ConsoleShell } from "@/app/layouts/console-shell/ConsoleShell"
import { GUIDE, isActive, NAV } from "@/app/layouts/console-shell/nav"
import { CONSOLE_SCOPE_CLASS } from "@/shared/hooks/use-console-scope"
import { useSidebarRail } from "@/shared/hooks/use-sidebar-rail"
import { defined } from "@/shared/lib/defined"

import { stubMatchMedia } from "./support/render"

beforeAll(() => {
  // jsdom has no working matchMedia; the sidebar asks whether the screen is phone-sized.
  stubMatchMedia()
})

afterAll(() => {
  vi.unstubAllGlobals()
})

afterEach(() => {
  cleanup()
})

/** The menu items marked open on a page. */
function openItems(pathname: string): string[] {
  return NAV.flatMap((item) => (isActive(item, pathname) ? [item.label] : []))
}

describe("the menu", () => {
  it("marks an item open on its own path and below it, not on look-alike paths", () => {
    expect(openItems("/connections")).toEqual(["Connections"])
    expect(openItems("/connections/builtin")).toEqual(["Connections"])
    expect(openItems("/connections-archive")).toEqual([])
    expect(isActive(GUIDE, "/help/node-wait-event")).toBe(true)
  })

  it("marks Workflows open on the library and on every workflow's pages, not elsewhere", () => {
    expect(openItems("/")).toEqual(["Workflows"])
    expect(openItems("/new")).toEqual(["Workflows"])
    expect(openItems("/graphs/usage_and_cost/draft")).toEqual(["Workflows"])
    expect(openItems("/help")).toEqual([])
    expect(openItems("/live")).toEqual(["Live workflows"])
    expect(openItems("/live-chat/new")).toEqual(["Live web chat"])
    expect(openItems("/conversations/c1")).toEqual(["Conversations"])
  })
})

function renderShell(page: ReactNode = <p>Page</p>) {
  render(
    <MemoryRouter initialEntries={["/live"]}>
      <ConsoleShell>{page}</ConsoleShell>
    </MemoryRouter>,
  )
}

/** A Build page (Workflows, the version view, …): it shows the sidebar as its rail. */
function Canvas() {
  useSidebarRail()

  return <p>Canvas</p>
}

/** A Build page, and another page one click away. */
function Pages() {
  const [canvas, setCanvas] = useState(true)

  return (
    <>
      {canvas ? <Canvas /> : <p>List</p>}
      <button type="button" onClick={() => setCanvas(!canvas)}>
        Switch page
      </button>
    </>
  )
}

/** The sidebar is open over the page for a look. */
const peeking = () =>
  document.querySelector('[data-slot="sidebar-wrapper"]')?.hasAttribute("data-peek")

/** The desktop sidebar's state: "expanded" or "collapsed". */
const sidebarState = () =>
  document.querySelector('[data-slot="sidebar"]')?.getAttribute("data-state")

describe("ConsoleShell", () => {
  it("links every menu item and marks the open page", async () => {
    renderShell()
    const nav = screen.getByRole("navigation", { name: "Console" })

    expect(
      within(nav)
        .getAllByRole("link")
        .map((link) => link.textContent),
    ).toEqual([
      "Workflows",
      "Live workflows",
      "Test chat",
      "Live web chat",
      "Conversations",
      "Connections",
    ])
    const current = (name: string) =>
      within(nav).getByRole("link", { name }).getAttribute("aria-current")

    expect(current("Live workflows")).toBe("page")
    await userEvent.click(within(nav).getByRole("link", { name: "Workflows" }))
    expect(current("Workflows")).toBe("page")
    expect(current("Live workflows")).toBeNull()
  })

  it("puts the Guide at the foot, and has no sign-in", () => {
    renderShell()

    expect(screen.getByRole("link", { name: "Guide" }).getAttribute("href")).toBe("/help")
    expect(screen.queryByText(/sign in/i)).toBeNull()
  })

  it("starts with the sidebar as its icon rail on every page", () => {
    renderShell()
    expect(sidebarState()).toBe("collapsed")
  })

  it("turns on the console look while shown", () => {
    renderShell()
    expect(document.documentElement.classList.contains(CONSOLE_SCOPE_CLASS)).toBe(true)
  })

  it("shows the icon rail on a Build page, keeps an expand there, and the other pages' own state", async () => {
    renderShell(<Pages />)
    expect(sidebarState()).toBe("collapsed")
    await userEvent.click(
      defined(
        screen.getAllByRole("button", { name: "Expand the menu" })[0],
        "first Expand the menu button",
      ),
    )
    expect(sidebarState()).toBe("expanded")
    // Leaving the Build page ends its expand; the other page starts collapsed.
    await userEvent.click(screen.getByRole("button", { name: "Switch page" }))
    expect(sidebarState()).toBe("collapsed")
    await userEvent.click(
      defined(
        screen.getAllByRole("button", { name: "Expand the menu" })[0],
        "first Expand the menu button",
      ),
    )
    expect(sidebarState()).toBe("expanded")
    // Back on a Build page: the rail; then the other page again: still expanded.
    await userEvent.click(screen.getByRole("button", { name: "Switch page" }))
    expect(sidebarState()).toBe("collapsed")
    await userEvent.click(screen.getByRole("button", { name: "Switch page" }))
    expect(sidebarState()).toBe("expanded")
  })

  it("opens the rail over the page on hover, closes it on leaving, and pins it", async () => {
    renderShell(<Canvas />)
    const container = defined(
      document.querySelector<HTMLElement>('[data-slot="sidebar-container"]'),
      "sidebar container",
    )

    expect(sidebarState()).toBe("collapsed")
    await userEvent.hover(container)
    await waitFor(() => expect(sidebarState()).toBe("expanded"))
    expect(peeking()).toBe(true)
    await userEvent.unhover(container)
    // Leaving waits a moment, so grazing the edge does not close it.
    expect(sidebarState()).toBe("expanded")
    await waitFor(() => expect(sidebarState()).toBe("collapsed"))

    await userEvent.hover(container)
    await userEvent.click(await screen.findByRole("button", { name: "Keep the menu open" }))
    expect(peeking()).toBe(false)
    await userEvent.unhover(container)
    expect(sidebarState()).toBe("expanded")
  })

  it("makes room for the sidebar at once when a peek leads to a page that keeps it open", async () => {
    renderShell(<Pages />)
    const container = defined(
      document.querySelector<HTMLElement>('[data-slot="sidebar-container"]'),
      "sidebar container",
    )

    // The menu kept open on a page that is not a Build page, then back to the Build page.
    await userEvent.click(screen.getByRole("button", { name: "Switch page" }))
    await userEvent.click(
      defined(
        screen.getAllByRole("button", { name: "Expand the menu" })[0],
        "first Expand the menu button",
      ),
    )
    await userEvent.click(screen.getByRole("button", { name: "Switch page" }))
    expect(sidebarState()).toBe("collapsed")
    await userEvent.hover(container)
    await waitFor(() => expect(peeking()).toBe(true))
    // A menu link opens a page that keeps the sidebar open; the pointer is still on the sidebar.
    fireEvent.click(screen.getByRole("button", { name: "Switch page" }))
    expect(sidebarState()).toBe("expanded")
    expect(peeking()).toBe(false)
  })
})
