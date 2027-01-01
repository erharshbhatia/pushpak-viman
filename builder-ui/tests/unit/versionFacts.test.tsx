// @vitest-environment jsdom
/**
 * The version view's header and facts panel (pages/view): the name and where the version
 * stands, links to all versions and to what changed since the version before, the facts, the
 * test chat, the subgraphs it pins and its sections. The canvas is covered by the flow specs.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { afterEach, describe, expect, it } from "vitest"

import { VersionFacts } from "@/pages/view/ui/VersionFacts"
import { VersionHeader } from "@/pages/view/ui/VersionHeader"
import { ApiProvider } from "@/shared/api/builder/api-context"
import { createBuilderApi } from "@/shared/api/builder/client"
import type { GraphOverview, GraphVersion } from "@/shared/api/builder/dto"
import { createHttp } from "@/shared/api/builder/http"

afterEach(() => {
  cleanup()
})

const VERSION: GraphVersion = {
  graph_id: "region_finder",
  version: 2,
  kind: "ROOT",
  status: "PUBLISHED",
  checksum: "85b0e8338660aaaabbbb",
  spec: {
    nodes: {
      ask: { type: "COLLECT" },
      identify: { type: "SUBGRAPH", graph: "find_account@1" },
    },
    responses: { ask: { text: "Hi" } },
  },
  layout: null,
  scenarios: [{ id: "a" }],
  published_at: "2026-11-25T14:04:14Z",
  published_by: "local",
  retired_at: null,
  retired_by: null,
}

const GRAPH: GraphOverview = {
  graph_id: "region_finder",
  kind: "ROOT",
  title: "Region Finder",
  versions: [],
  active: 2,
  draft_revision: null,
}

function renderWith(node: React.ReactNode) {
  const api = createBuilderApi(
    createHttp("/v1/builder", () => new Promise<Response>(() => undefined)),
  )

  render(
    <ApiProvider api={api}>
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter>{node}</MemoryRouter>
      </QueryClientProvider>
    </ApiProvider>,
  )
}

describe("Version view", () => {
  it("names the version, where it stands, and links to all versions and the one before", () => {
    renderWith(<VersionHeader version={VERSION} graph={GRAPH} status="29 steps · read-only" />)

    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Region Finder · Version 2")
    expect(screen.getByText("Live")).toBeTruthy()
    expect(screen.getByTestId("view-status").textContent).toBe("29 steps · read-only")
    expect(screen.getByRole("link", { name: "All versions" }).getAttribute("href")).toBe(
      "/graphs/region_finder",
    )
    expect(
      screen.getByRole("link", { name: "Compare with version 1" }).getAttribute("href"),
    ).toContain("/graphs/region_finder/diff")
  })

  it("lists the facts, the test chat, the subgraphs it pins and its sections", () => {
    renderWith(<VersionFacts version={VERSION} active={2} />)
    const facts = screen.getByTestId("version-facts")

    expect(facts.textContent).toContain("region_finder@2")
    expect(facts.textContent).toContain("ROOT · PUBLISHED")
    expect(within(facts).getByTitle("85b0e8338660aaaabbbb").textContent).toBe("85b0e8338660")
    const chat = within(facts).getByTestId("chat-with")

    expect(
      within(chat)
        .getByRole("link", { name: "Try this version in a test chat" })
        .getAttribute("href"),
    ).toBe("/chat?target=version&graph=region_finder&version=2&go=1")
    expect(within(chat).getByRole("link", { name: "Chat as a customer would today" })).toBeTruthy()
    expect(within(facts).getByTestId("version-run-tests").textContent).toBe("Run tests")
    expect(
      within(screen.getByTestId("subgraph-uses"))
        .getByRole("link", { name: "find_account@1" })
        .getAttribute("href"),
    ).toBe("/graphs/find_account/v/1")
    expect(screen.getByTestId("sections-panel").textContent).toContain("responses")
    expect(screen.getByTestId("sections-panel").textContent).toContain("2 steps")
  })

  it("offers no customer chat for a version that is not live", () => {
    renderWith(<VersionFacts version={VERSION} active={1} />)

    expect(screen.queryByRole("link", { name: "Chat as a customer would today" })).toBeNull()
  })
})
