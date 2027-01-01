// @vitest-environment jsdom
/**
 * The Workflows library (pages/library) in the console frame: both groups with status, changes
 * in progress, last change, Test chat and Edit; the filters (search, kind, changes in progress)
 * and the count. The real engine is covered by tests/e2e/browse.spec.ts and smoke.spec.ts.
 */
import { cleanup, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest"

import { ShellRoute } from "@/app/layouts/console-shell/ShellRoute"
import { LibraryPage } from "@/pages/library"
import type { DraftSummary, GraphOverview } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"

import { fakeFetch, json, renderRoutes, stubMatchMedia } from "./support/render"

beforeAll(() => {
  stubMatchMedia()
})

afterAll(() => {
  vi.unstubAllGlobals()
})

afterEach(() => {
  cleanup()
})

const published = (version: number) => ({
  version,
  status: "PUBLISHED" as const,
  published_at: `2026-11-2${version}T10:30:00Z`,
  published_by: "asha",
})

const GRAPHS: GraphOverview[] = [
  {
    graph_id: "restart_instance",
    kind: "ROOT",
    title: "Restart an instance",
    versions: [published(1)],
    active: 1,
    draft_revision: null,
  },
  {
    graph_id: "usage_and_cost",
    kind: "ROOT",
    title: "Usage and cost",
    versions: [published(1)],
    active: 1,
    draft_revision: 4,
  },
  {
    graph_id: "gpu_faq",
    kind: "ROOT",
    title: "GPU-basics questions",
    versions: [],
    active: null,
    draft_revision: 2,
  },
  {
    graph_id: "open_ticket",
    kind: "SUBGRAPH",
    title: "Open a support ticket",
    versions: [published(1), published(2)],
    active: null,
    draft_revision: null,
  },
]

const DRAFTS: DraftSummary[] = [
  {
    graph_id: "usage_and_cost",
    kind: "ROOT",
    revision: 4,
    base_version: 1,
    updated_at: "2026-11-30T08:48:00Z",
    updated_by: "asha",
  },
]

function renderLibrary(listed: () => Response = () => json(GRAPHS)) {
  const { fetch } = fakeFetch(({ url }) => {
    if (url.includes("/graphs")) return listed()

    if (url.includes("/drafts")) return json({ items: DRAFTS, next_cursor: null })

    return null
  })

  renderRoutes(
    [{ element: <ShellRoute />, children: [{ index: true, element: <LibraryPage /> }] }],
    "/",
    {
      fetch,
    },
  )
}

const rowOf = (id: string) =>
  defined(
    screen.getAllByTestId("graph-row").find((row) => row.dataset.graphId === id),
    `graph row ${id}`,
  )

describe("Workflows", () => {
  it("lists customer workflows, then reusable parts, with status and actions", async () => {
    renderLibrary()

    expect(await screen.findAllByTestId("graph-row")).toHaveLength(4)
    expect(screen.getByTestId("graph-count").textContent).toBe("4 of 4")
    expect(within(screen.getByTestId("group-ROOT")).getAllByTestId("graph-row")).toHaveLength(3)
    expect(within(screen.getByTestId("group-SUBGRAPH")).getAllByTestId("graph-row")).toHaveLength(1)
    expect(within(rowOf("restart_instance")).getByTestId("graph-status").textContent).toBe(
      "Live · version 1",
    )
    expect(within(rowOf("usage_and_cost")).getByTestId("graph-changes")).toBeTruthy()
    expect(within(rowOf("gpu_faq")).getByTestId("graph-status").textContent).toContain("Not live")
    expect(within(rowOf("open_ticket")).getByTestId("graph-status").textContent).toBe(
      "Ready to use · version 2",
    )
    const restart = within(rowOf("restart_instance"))

    expect(restart.getByRole("link", { name: "Restart an instance" }).getAttribute("href")).toBe(
      "/graphs/restart_instance",
    )
    expect(restart.getByRole("link", { name: "Edit" }).getAttribute("href")).toBe(
      "/graphs/restart_instance/draft",
    )
    expect(restart.getByRole("link", { name: "Test chat" }).getAttribute("href")).toContain(
      "graph=restart_instance",
    )
    // Nothing stored yet: the test chat runs the changes.
    expect(
      within(rowOf("gpu_faq")).getByRole("link", { name: "Test chat" }).getAttribute("href"),
    ).toContain("target=draft")
    expect(screen.getByTestId("library-new-graph").getAttribute("href")).toBe("/new")
  })

  it("filters by kind, by changes in progress and by name", async () => {
    renderLibrary()
    await screen.findAllByTestId("graph-row")

    const kind = screen.getByRole("group", { name: "Kind" })

    await userEvent.click(within(kind).getByRole("button", { name: "Reusable parts" }))
    expect(screen.getAllByTestId("graph-row")).toHaveLength(1)
    expect(screen.queryByTestId("group-ROOT")).toBeNull()

    await userEvent.click(within(kind).getByRole("button", { name: "All" }))
    await userEvent.click(screen.getByRole("switch", { name: "With changes in progress" }))
    expect(screen.getAllByTestId("graph-row").map((row) => row.dataset.graphId)).toEqual([
      "gpu_faq",
      "usage_and_cost",
    ])
    expect(screen.getByTestId("graph-count").textContent).toBe("2 of 4")

    await userEvent.type(screen.getByLabelText("Search graphs"), "ticket")
    expect(screen.queryAllByTestId("graph-row")).toHaveLength(0)
    expect(screen.getByText("No workflow matches the filter")).toBeTruthy()
  })

  it("says why the list failed: the detail, status and code", async () => {
    renderLibrary(
      () =>
        new Response(
          JSON.stringify({
            status: 503,
            title: "Service Unavailable",
            code: "UNAVAILABLE",
            detail: "The graph store is not reachable.",
          }),
          { status: 503, headers: { "Content-Type": "application/problem+json" } },
        ),
    )

    const alert = await screen.findByRole("alert")

    expect(alert.textContent).toContain("Couldn't list the workflows")
    expect(alert.textContent).toContain("The graph store is not reachable.")
    expect(alert.textContent).toContain("503 UNAVAILABLE")
    expect(screen.queryByTestId("graph-list")).toBeNull()
  })
})
