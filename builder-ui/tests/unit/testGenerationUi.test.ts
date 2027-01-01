import { createElement } from "react"
import { renderToStaticMarkup } from "react-dom/server"
import { MemoryRouter } from "react-router-dom"
import { describe, expect, it, vi } from "vitest"

import { withStoredFixtures } from "@/entities/scenario/model/customers"
import {
  findLatestCheck,
  followedKey,
  requestExplore,
} from "@/features/check-run/api/check-queries"
import { CheckRunView } from "@/features/check-run/ui/CheckReport"
import { acceptSuggestedTest } from "@/pages/draft/api/suggestion-queries"
import { fixtureRequest } from "@/pages/draft/model/tests/fixture-form"
import { scenarioOwnFits } from "@/pages/draft/model/tests/forms"
import { CoverageSummary } from "@/pages/draft/ui/tests/CoverageBar"
import { createBuilderApi } from "@/shared/api/builder/client"
import type {
  CheckRun,
  DraftWithEtag,
  Fixture,
  GraphEvent,
  PreviewOptions,
} from "@/shared/api/builder/dto"
import { ApiError } from "@/shared/api/builder/errors"
import { createHttp, type FetchLike } from "@/shared/api/builder/http"
import { queryKeys } from "@/shared/api/builder/queries"
import { defined } from "@/shared/lib/defined"

import { jsonBodyOf } from "./support/fetch-calls"

const draft: DraftWithEtag = {
  etag: '"2"',
  draft: {
    graph_id: "g",
    kind: "ROOT",
    revision: 2,
    base_version: null,
    spec: {},
    layout: null,
    scenarios: [],
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-02T00:00:00Z",
    created_by: "local",
    updated_by: "local",
  },
}
const run = (id: string, kind?: "GATE" | "EXPLORE"): CheckRun => ({
  check_id: id,
  graph_id: "g",
  draft_revision: 2,
  candidate_checksum: "c",
  status: "PASSED",
  requested_at: "2026-01-03T00:00:00Z",
  requested_by: "local",
  started_at: null,
  finished_at: "2026-01-03T00:01:00Z",
  attempts: 1,
  report: null,
  kind: kind ?? "GATE",
  suggestion_ids: [],
  scenario_ids: [],
})
const event = (id: string, at: string): GraphEvent => ({
  event_id: id,
  graph_id: "g",
  version: null,
  kind: "CHECK_REQUESTED",
  actor: "local",
  at,
  details: { check_id: id, draft_revision: 2 },
})
const fixture: Fixture = {
  id: "custom",
  base: null,
  data: {},
  covers: [],
  origin: "HAND",
  created_by: "local",
  revision: 1,
}
const options: PreviewOptions = {
  configured: true,
  model_configured: false,
  channels: [],
  event_sources: [],
  fixtures: [],
  customers: [],
  limits: { ttl_s: 60, max_sessions: 10, max_turns: 2 },
}
const render = (element: ReturnType<typeof createElement>) =>
  renderToStaticMarkup(createElement(MemoryRouter, null, element))
const respond = (data: unknown, status = 200) =>
  Promise.resolve(new Response(JSON.stringify(data), { status }))

describe("test generation server helpers", () => {
  it("keeps draft/version coverage, suggestion filters and gate/explore generations separate", () => {
    expect(queryKeys.coverage("g")).not.toEqual(queryKeys.versionCoverage("g", 2))
    expect(queryKeys.coverage("g", 2)).not.toEqual(queryKeys.coverage("g", 3))
    expect(followedKey({ graphId: "g", draft })).not.toEqual(
      followedKey({ graphId: "g", draft, kind: "EXPLORE" }),
    )
    expect(followedKey({ graphId: "g", draft })).not.toEqual(
      followedKey({ graphId: "g", draft: { ...draft, draft: { ...draft.draft, revision: 3 } } }),
    )
    expect(followedKey({ graphId: "g", draft })).not.toEqual(
      followedKey({
        graphId: "g",
        draft: { ...draft, draft: { ...draft.draft, created_at: "2026-02-01" } },
      }),
    )
  })

  it("accepts with the draft ETag and returns the saved draft and response ETag", async () => {
    const saved = { ...draft.draft, revision: 3 }
    const fetcher = vi
      .fn<FetchLike>()
      .mockResolvedValue(new Response(JSON.stringify(saved), { headers: { ETag: '"saved"' } }))
    const api = createBuilderApi(createHttp("/v1/builder", fetcher))

    expect(await acceptSuggestedTest({ api, id: "s1", etag: draft.etag })).toEqual({
      draft: saved,
      etag: '"saved"',
    })
    const init = defined(fetcher.mock.calls[0], "first fetcher call")[1]

    expect(new Headers(init.headers).get("If-Match")).toBe('"2"')
  })

  it("uses the revision fallback and preserves a 409 for the conflict path", async () => {
    const api = createBuilderApi(createHttp("/v1/builder", () => respond(draft.draft)))

    expect((await acceptSuggestedTest({ api, id: "s1", etag: '"1"' })).etag).toBe('"2"')
    const conflict = createBuilderApi(
      createHttp("/v1/builder", () => respond({ code: "CONFLICT", detail: "Changed" }, 409)),
    )

    await expect(
      acceptSuggestedTest({ api: conflict, id: "s1", etag: '"1"' }),
    ).rejects.toMatchObject({ status: 409 })
  })

  it("requests exploration with only the selected suggestion ids, including an empty selection", async () => {
    const fetcher = vi.fn<FetchLike>().mockImplementation(() => respond(run("e", "EXPLORE")))
    const api = createBuilderApi(createHttp("/v1/builder", fetcher))

    await requestExplore({ api, graphId: "g", suggestionIds: ["s1", "s2"] })
    await requestExplore({ api, graphId: "g", suggestionIds: [] })
    expect(fetcher.mock.calls.map((call) => jsonBodyOf(call[1]))).toEqual([
      { kind: "EXPLORE", suggestion_ids: ["s1", "s2"] },
      { kind: "EXPLORE", suggestion_ids: [] },
    ])
  })

  it("finds gate checks behind newer exploration runs and across audit pages", async () => {
    const fetcher = vi.fn<FetchLike>().mockImplementation((url) => {
      const path = url
      const data = path.includes("/checks/e")
        ? run("e", "EXPLORE")
        : path.includes("/checks/gate")
          ? run("gate")
          : path.includes("cursor=older")
            ? { items: [event("gate", "2026-01-02T00:00:00Z")], next_cursor: null }
            : { items: [event("e", "2026-01-03T00:00:00Z")], next_cursor: "older" }

      return respond(data)
    })
    const api = createBuilderApi(createHttp("/v1/builder", fetcher))

    expect(await findLatestCheck({ api, graphId: "g", draft, kind: "GATE" })).toBe("gate")
    expect(await findLatestCheck({ api, graphId: "g", draft, kind: "EXPLORE" })).toBe("e")
  })

  it("handles no run and surfaces audit and check-read errors rather than claiming a gate passed", async () => {
    const empty = createBuilderApi(
      createHttp("/v1/builder", () => respond({ items: [], next_cursor: null })),
    )

    expect(await findLatestCheck({ api: empty, graphId: "g", draft, kind: "GATE" })).toBeNull()
    const failed = createBuilderApi(createHttp("/v1/builder", () => respond({}, 503)))

    await expect(
      findLatestCheck({ api: failed, graphId: "g", draft, kind: "GATE" }),
    ).rejects.toBeInstanceOf(ApiError)
    const checkFailed = createBuilderApi(
      createHttp("/v1/builder", (url) =>
        url.includes("/events")
          ? respond({ items: [event("e", "2026-01-03")], next_cursor: null })
          : respond({}, 404),
      ),
    )

    await expect(
      findLatestCheck({ api: checkFailed, graphId: "g", draft, kind: "GATE" }),
    ).rejects.toMatchObject({
      status: 404,
    })
  })
})

describe("test customer integration", () => {
  it("merges stored fixtures into preview options and keeps existing customer identities without duplicates", () => {
    const merged = withStoredFixtures(options, [fixture, fixture])

    expect(merged.fixtures).toHaveLength(1)
    expect(merged.customers).toHaveLength(1)
    expect(merged.customers[0]).toMatchObject({
      fixture: fixture.id,
      user_key: "",
      label: fixture.id,
    })
    const authoritative = {
      ...merged,
      customers: [{ fixture: fixture.id, user_key: "7400", label: "Ravi" }],
    }

    expect(withStoredFixtures(authoritative, [fixture])).toEqual(authoritative)
    expect(withStoredFixtures(options, [])).toEqual(options)
    expect(options.fixtures).toEqual([])
  })

  it("trims fixture summaries without changing data or base and lets a form edit generated patched fixtures", () => {
    expect(fixtureRequest({ id: "  Customer  ", base: "standard", data: { balance: 0 } })).toEqual({
      id: "Customer",
      base: "standard",
      data: { balance: 0 },
    })
    expect(fixtureRequest({ id: "  ", data: {} }).id).toBe("")
    const scenario = {
      id: "G1",
      script: [],
      fixture: { base: "standard", patch: { balance: 0 } },
      generated: { path_id: "p1", criterion: "EDGES" },
    }

    expect(scenarioOwnFits(scenario)).toBe(true)
    expect(scenarioOwnFits({ ...scenario, fixture: { base: "standard", patch: [] } })).toBe(false)
    expect(scenarioOwnFits({ ...scenario, generated: { path_id: "", criterion: "EDGES" } })).toBe(
      false,
    )
  })
})

describe("test-generation report rendering", () => {
  it("renders coverage links and an explicit no-check state", () => {
    const html = render(
      createElement(CoverageSummary, {
        graphId: "g",
        coverage: {
          total_edges: 1,
          covered_edges: 0,
          total_nodes: 2,
          covered_nodes: 0,
          uncovered_edges: ["ask->end:yes"],
          uncovered_nodes: ["end"],
        },
      }),
    )

    expect(html).toContain("0 of 1 ways covered")
    expect(html).toContain("Nothing counts as covered until the tests have run")
    expect(html).toContain("?focus=ask")
    expect(html).toContain('value="0"')
  })

  it("labels exploration as non-gating and renders grouped findings, route/test refs and report coverage", () => {
    const html = render(
      createElement(CheckRunView, {
        run: {
          ...run("e", "EXPLORE"),
          report: {
            duration_s: 0,
            status: "PASSED",
            findings: [
              {
                kind: "NO_OUTCOME",
                node: "ask",
                path_id: "p1",
                message: "No ending was recorded.",
              },
            ],
            coverage: {
              total_edges: 18,
              covered_edges: 14,
              total_nodes: 2,
              covered_nodes: 1,
              uncovered_edges: [],
              uncovered_nodes: [],
            },
          },
        },
        context: {
          scenarios: [],
          nameOf: () => "Ask for the instance",
          linkOf: () => "/graphs/g/draft?focus=ask",
        },
      }),
    )

    expect(html).toContain("Exploration run (doesn&#x27;t affect publishing)")
    expect(html).toContain("No ending recorded")
    expect(html).toContain("14")
    expect(html).toContain("of")
    expect(html).not.toContain("Route p1")
    expect(html).toContain("Why this did not pass")
    expect(html).not.toContain("Test G1")
    expect(html).toContain("?focus=ask")
    const gate = render(createElement(CheckRunView, { run: run("g") }))

    expect(gate).not.toContain("Exploration run")
    expect(gate).not.toContain("ways covered")
  })
})
