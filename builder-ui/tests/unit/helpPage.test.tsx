// @vitest-environment jsdom
/**
 * The Guide page (pages/help) in the console frame: the index, a deep link landing on its
 * entry, search, and a link to a topic that doesn't exist. The live catalog blocks need the
 * engine and are covered by tests/e2e/help.spec.ts; here they stay "Reading…".
 */
import { cleanup, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest"

import { ShellRoute } from "@/app/layouts/console-shell/ShellRoute"
import { HelpPage } from "@/pages/help"
import { defined } from "@/shared/lib/defined"

import { renderRoutes, stubMatchMedia, stubScrollTo } from "./support/render"

const scrollIntoView = vi.fn()

beforeAll(() => {
  // jsdom has no working matchMedia or scrolling; the sidebar and the deep link use them.
  stubMatchMedia()
  stubScrollTo()
  Element.prototype.scrollIntoView = scrollIntoView
})

afterAll(() => {
  vi.unstubAllGlobals()
})

afterEach(() => {
  cleanup()
})

/** The Guide at `path`; the builder API never answers, so the live catalog blocks stay "Reading…". */
function renderGuide(path: string) {
  const { router } = renderRoutes(
    [
      {
        element: <ShellRoute />,
        children: [
          { path: "help", element: <HelpPage /> },
          { path: "help/:topic", element: <HelpPage /> },
        ],
      },
    ],
    path,
  )

  return router
}

describe("Guide", () => {
  it("lists every topic by group, in the console frame", () => {
    renderGuide("/help")

    expect(screen.getByTestId("help-index")).toBeTruthy()
    expect(screen.getByRole("heading", { level: 1, name: "Guide" })).toBeTruthy()
    expect(screen.getByRole("link", { name: "Guide" }).getAttribute("aria-current")).toBe("page")
    expect(
      within(screen.getByRole("navigation", { name: "Console" })).getByRole("link", {
        name: "Workflows",
      }),
    ).toBeTruthy()
    const contents = screen.getByRole("complementary", { name: "Guide contents" })

    expect(within(contents).getByRole("link", { name: "Wait for an event" })).toBeTruthy()
  })

  it("lands a deep link on its entry, marks it, and opens its topic in the contents", () => {
    renderGuide("/help/node-wait-event#source")

    const target = screen.getByTestId("help-target")

    expect(target.id).toBe("source")
    expect(screen.getByTestId("help-topic").dataset.topic).toBe("node-wait-event")
    expect(scrollIntoView).toHaveBeenCalled()
    const contents = screen.getByRole("complementary", { name: "Guide contents" })

    expect(
      within(contents)
        .getByRole("link", { name: "Wait for an event" })
        .getAttribute("aria-current"),
    ).toBe("page")
    // The heading that holds the field gets the accent on the rail.
    expect(within(contents).getByRole("link", { name: "Fields" }).className).toContain(
      "border-primary",
    )
  })

  it("searches every topic and opens a hit at its entry", async () => {
    const router = renderGuide("/help")

    await userEvent.type(screen.getByLabelText("Search the guide"), "freshness stale")
    const hits = await screen.findAllByTestId("help-hit")

    expect(hits.length).toBeGreaterThan(0)
    expect(router.state.location.search).toBe("?q=freshness+stale")
    await userEvent.click(within(defined(hits[0], "first hit")).getByRole("link"))
    expect(router.state.location.pathname).toMatch(/^\/help\//)
    expect(router.state.location.search).toBe("")
  })

  it("says when nothing matches", async () => {
    renderGuide("/help?q=zzzz%20nothing")

    expect(await screen.findByText(/Nothing matches/)).toBeTruthy()
  })

  it("explains a link to a topic that doesn't exist", () => {
    renderGuide("/help/node-wait-evnt")

    expect(screen.getByTestId("help-missing").textContent).toContain("node-wait-evnt")
    expect(screen.getByRole("link", { name: "Back to the guide" }).getAttribute("href")).toBe(
      "/help",
    )
  })
})
