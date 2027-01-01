// @vitest-environment jsdom
/**
 * The workflow detail page (pages/detail) in the console frame: the header, the "Work with"
 * card, the versions with their confirmations (undo go-live, retire, take offline), the history
 * and a missing workflow. The real engine is covered by tests/e2e/browse.spec.ts, publish.spec.ts
 * and loop.spec.ts.
 */
import { cleanup, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest"

import { ShellRoute } from "@/app/layouts/console-shell/ShellRoute"
import { GraphDetailPage } from "@/pages/detail"
import type { DraftSummary, GraphEvent, GraphOverview } from "@/shared/api/builder/dto"

import { fakeFetch, json, renderRoutes, stubMatchMedia, type FetchCall } from "./support/render"
import { optionNames, pickOption } from "./support/select"

beforeAll(() => {
  stubMatchMedia()
})

afterAll(() => {
  vi.unstubAllGlobals()
})

afterEach(() => {
  cleanup()
})

const published = (version: number, note: string | null = null) => ({
  version,
  status: "PUBLISHED" as const,
  published_at: `2026-11-2${version}T10:30:00Z`,
  published_by: "local",
  note,
})

const OFFICE: GraphOverview = {
  graph_id: "region_finder",
  kind: "ROOT",
  title: "Region Finder",
  versions: [published(1, "First cut")],
  active: 1,
  draft_revision: 4,
}

const FAQ: GraphOverview = {
  graph_id: "help_topics",
  kind: "ROOT",
  title: "FAQs",
  versions: [published(1), published(2)],
  active: 2,
  draft_revision: null,
}

const DRAFTS: DraftSummary[] = [
  {
    graph_id: "region_finder",
    kind: "ROOT",
    revision: 4,
    base_version: 1,
    updated_at: "2026-11-30T08:48:00Z",
    updated_by: "local",
  },
]

const event = (kind: GraphEvent["kind"], version: number | null, n: number): GraphEvent => ({
  event_id: `00000000-0000-0000-0000-00000000000${n}`,
  graph_id: "help_topics",
  version,
  kind,
  actor: "local",
  at: `2026-11-2${n}T10:30:00Z`,
  details: {},
})

function renderDetail(path: string) {
  const { fetch, calls } = fakeFetch(respond)
  const { router } = renderRoutes(
    [
      {
        element: <ShellRoute />,
        children: [{ path: "graphs/:graphId", element: <GraphDetailPage /> }],
      },
    ],
    path,
    { fetch },
  )

  return { calls, router }
}

function respond({ method, path }: FetchCall): Response | null {
  if (method === "PUT" && path === "/graphs/help_topics/active")
    return json({ ref: "help_topics@1", previous: 2, changed: true })

  if (method === "DELETE" && path === "/graphs/help_topics/active")
    return json({
      graph_id: "help_topics",
      previous: 2,
      changed: true,
      open_traversals: 0,
      notes: [],
    })

  if (method === "POST" && path === "/graphs/help_topics/versions/1/retire")
    return json({ ref: "help_topics@1", open_traversals: 0 })

  if (path === "/graphs") return json([OFFICE, FAQ])

  if (path === "/drafts") return json({ items: DRAFTS, next_cursor: null })

  if (path === "/graphs/help_topics/events")
    return json({
      items: [event("ACTIVATED", 2, 3), event("PUBLISHED", 2, 2), event("IMPORTED", 1, 1)],
      next_cursor: "older",
    })

  if (path.endsWith("/events")) return json({ items: [], next_cursor: null })

  const usage = /^\/graphs\/([^/]+)\/versions\/(\d+)\/usage$/.exec(path)

  if (usage)
    return json({
      ref: `${usage[1]}@${usage[2]}`,
      kind: "ROOT",
      status: "PUBLISHED",
      is_active: false,
      open_traversals: 0,
    })

  if (path.endsWith("/callers")) return json({ callers: [], drafts: [] })

  const version = /^\/graphs\/(\w+)\/versions\/(\d+)$/.exec(path)

  if (version)
    return json({
      graph_id: version[1],
      version: Number(version[2]),
      kind: "ROOT",
      status: "PUBLISHED",
      checksum: "abcdef0123456789",
      spec: {},
      layout: null,
      scenarios: [{ id: "a" }, { id: "b" }],
      published_at: "2026-11-01T10:00:00Z",
      published_by: "ada@example.com",
      retired_at: null,
      retired_by: null,
    })

  return null
}

describe("Workflow detail", () => {
  it("shows the workflow, your changes to work with, and its versions", async () => {
    renderDetail("/graphs/region_finder")

    expect((await screen.findByTestId("graph-title")).textContent).toBe("Region Finder")
    expect(screen.getByTestId("graph-status").textContent).toBe(
      "Live: version 1Unpublished changes",
    )
    expect(screen.getByRole("link", { name: "Workflows", current: "page" })).toBeTruthy()

    const card = screen.getByTestId("draft-section")
    const target = within(card).getByTestId("work-target")

    expect(target.textContent).toContain("Your changes (not live yet)")
    expect(await optionNames(target)).toEqual(["Your changes (not live yet)", "Version 1 (live)"])
    expect(within(card).getByTestId("work-chat").getAttribute("href")).toContain("target=draft")
    expect(await within(card).findByText(/^Changes to version 1, last saved/)).toBeTruthy()
    expect(within(card).getByTestId("work-run-tests").textContent).toBe("Run all tests")

    expect(await screen.findByTestId("version-draft")).toBeTruthy()
    const live = screen.getByTestId("version-row-1")

    expect(live.dataset.group).toBe("live")
    expect(live.textContent).toContain("‘First cut’")
    expect(within(live).getByTestId<HTMLButtonElement>("undo-go-live").disabled).toBe(true)
    expect(within(live).getByTestId("take-offline")).toBeTruthy()
    expect(screen.getByTestId("versions-section").hasAttribute("open")).toBe(true)
    expect(screen.getByTestId("history-section").hasAttribute("open")).toBe(false)
  })

  it("works with a picked version: open it and run its tests", async () => {
    const { router } = renderDetail("/graphs/region_finder")

    await pickOption(await screen.findByTestId("work-target"), "Version 1 (live)")

    expect(router.state.location.search).toBe("?work=1")
    expect(screen.getByRole("link", { name: "Open version 1" }).getAttribute("href")).toBe(
      "/graphs/region_finder/v/1",
    )
    expect((await screen.findByTestId("version-run-tests")).textContent).toBe("Run all tests")
    expect(screen.getByTestId("version-tests").textContent).toContain("2 tests")
  })

  it("undoes a go-live after confirming", async () => {
    const { calls } = renderDetail("/graphs/help_topics")

    const live = await screen.findByTestId("version-row-2")

    await userEvent.click(within(live).getByTestId("undo-go-live"))
    const dialog = await screen.findByTestId("activate-confirm")

    expect(dialog.textContent).toContain("Undo the go-live: make version 1 live again?")
    await userEvent.click(within(dialog).getByTestId("activate-confirm-yes"))

    expect((await screen.findByTestId("activate-result")).textContent).toContain(
      "Version 1 is live (it was version 2).",
    )
    expect(calls.find((c) => c.method === "PUT")?.body).toBe(JSON.stringify({ version: 1 }))
    expect(screen.queryByTestId("activate-confirm")).toBeNull()
  })

  it("retires a version only once the box is ticked", async () => {
    renderDetail("/graphs/help_topics")

    const previous = await screen.findByTestId("version-row-1")

    expect(previous.dataset.group).toBe("previous")
    await userEvent.click(within(previous).getByRole("button", { name: "Retire…" }))
    const dialog = await screen.findByTestId("retire-dialog")

    expect((await within(dialog).findByTestId("open-traversals")).textContent).toBe("0")
    const retire = within(dialog).getByRole<HTMLButtonElement>("button", {
      name: "Retire version 1",
    })

    expect(retire.disabled).toBe(true)
    await userEvent.click(within(dialog).getByRole("checkbox"))
    expect(retire.disabled).toBe(false)
    await userEvent.click(retire)
    expect((await within(dialog).findByTestId("retire-result")).textContent).toContain(
      "Version 1 is retired.",
    )
  })

  it("takes the workflow offline after confirming", async () => {
    renderDetail("/graphs/help_topics")

    await userEvent.click(
      within(await screen.findByTestId("version-row-2")).getByTestId("take-offline"),
    )
    const dialog = await screen.findByTestId("offline-dialog")

    expect(dialog.textContent).toContain("Customers will no longer be offered this workflow")
    await userEvent.click(within(dialog).getByTestId("offline-confirm-yes"))
    expect((await screen.findByTestId("offline-result")).textContent).toContain(
      "‘FAQs’ is offline.",
    )
  })

  it("lists the history in plain words, with older events on demand", async () => {
    renderDetail("/graphs/help_topics")

    const history = await screen.findByTestId("audit-log")
    const events = within(history).getAllByTestId("audit-event")

    expect(events.map((e) => e.dataset.kind)).toEqual(["ACTIVATED", "PUBLISHED", "IMPORTED"])
    expect(events[0]?.textContent).toContain("Version 2 was made live")
    expect(within(history).getByRole("button", { name: "Show older" })).toBeTruthy()
  })

  it("says when there is no such workflow", async () => {
    renderDetail("/graphs/nothing_here")

    expect(await screen.findByText(/No such workflow/)).toBeTruthy()
    expect(screen.getByRole("link", { name: "Back to the workflows" }).getAttribute("href")).toBe(
      "/",
    )
  })
})
