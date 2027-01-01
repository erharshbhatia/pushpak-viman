// @vitest-environment jsdom
/**
 * The diagnosis host (pages/draft/model/tests/use-diagnosis-host) with the real router, react-query
 * and builder API over a fake `fetch`: applying or removing an expectation through the draft save,
 * the saved-fix feedback, opening the test, suggestion or customer form, re-running, dismissing,
 * and the shareable canvas route.
 */
import { act, cleanup, screen, waitFor } from "@testing-library/react"
import { useEffect } from "react"
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest"

import { NO_HIGHLIGHT } from "@/entities/flow/model/highlight"
import { exitsOf } from "@/entities/flow/model/path"
import { deriveDiagnosis } from "@/features/check-run/model/diagnosis/diagnosis"
import {
  diagnosisCanvasLink,
  diagnosisRouteParam,
} from "@/features/check-run/model/diagnosis/links"
import { withDiagnosisRoute } from "@/features/check-run/model/diagnosis/overlay"
import type { DiagnosisSubject } from "@/features/check-run/ui/DiagnosisCard"
import { diagnosisRouteClass } from "@/features/flow-canvas/model/marks"
import {
  diagnosisRerunRequest,
  useDiagnosisHost,
} from "@/pages/draft/model/tests/use-diagnosis-host"
import { DiagnosisFeedback } from "@/pages/draft/ui/tests/DiagnosisFeedback"
import type { Fix } from "@/shared/api/builder/diagnosis"
import type { DraftWithEtag, Suggestion } from "@/shared/api/builder/dto"
import { queryKeys } from "@/shared/api/builder/queries"
import { defined } from "@/shared/lib/defined"
import type { JsonObject, JsonValue } from "@/shared/lib/json"

import { fakeFetch, json, problem, renderRoutes, type FetchCall } from "./support/render"

beforeAll(() => {
  // jsdom has no scrolling; the saved-fix confirmation scrolls itself into view.
  Element.prototype.scrollIntoView = () => undefined
})

afterEach(() => {
  cleanup()
})

type Host = ReturnType<typeof useDiagnosisHost>
type EditSuggestion = (id: string, entry: number | null | undefined) => void

const RESTARTED: JsonObject = {
  id: "restarted",
  fixture: { ref: "customer" },
  script: [{ expect: { cursor: "ask" } }],
}

/** The open draft of graph `g`, with `scenarios` as its tests. */
const draftWith = (scenarios: JsonValue[] = [RESTARTED]): DraftWithEtag => ({
  etag: '"1"',
  draft: {
    graph_id: "g",
    kind: "ROOT",
    base_version: null,
    created_by: "local",
    updated_by: "local",
    updated_at: "today",
    layout: null,
    revision: 1,
    created_at: "today",
    spec: { nodes: {} },
    scenarios,
  },
})

/** A new suggested test for the draft. */
const suggestionOf = (id: string, scenarioId: string, pathId = "p"): Suggestion => ({
  id,
  graph_id: "g",
  draft_revision: 1,
  path_id: pathId,
  criterion: "EDGES",
  scenario: { id: scenarioId },
  fixture_ref: null,
  status: "NEW",
  reason: null,
  needs_model: false,
})

const fix: Fix = {
  action: "UPDATE_EXPECTATION",
  title: "Use ending",
  detail: "Use a customer with one stopped instance.",
  target: { entry_index: 0, check: "cursor", suggested_value: "end" },
}

const GATE_RUN = {
  check_id: "c",
  graph_id: "g",
  draft_revision: 1,
  candidate_checksum: "abc",
  status: "PENDING",
  kind: "GATE",
  suggestion_ids: [],
  scenario_ids: [],
  requested_at: "2026-12-01T10:00:00Z",
  requested_by: "ada@example.com",
  started_at: null,
  finished_at: null,
  attempts: 0,
  report: null,
}

/** Renders the hook in a component that shows its feedback, and reports what it returns. */
function Probe({
  draft,
  edit,
  onHost,
}: {
  draft: DraftWithEtag
  edit?: EditSuggestion
  onHost: (host: Host) => void
}) {
  const result = useDiagnosisHost({ graphId: "g", draft, editSuggestion: edit })

  useEffect(() => {
    onHost(result)
  })

  return <DiagnosisFeedback feedback={result.feedback} />
}

interface Setup {
  search?: string
  draft?: DraftWithEtag
  edit?: EditSuggestion
  suggestions?: Suggestion[]
  /** How the draft save (`PUT /drafts/g`) answers; by default it stores the draft. */
  save?: (call: FetchCall) => Response
}

/** The hook on the draft's Tests tab at `?search`, with the builder API answering over `fetch`. */
async function renderHost({
  search = "",
  draft = draftWith(),
  edit,
  suggestions = [],
  save,
}: Setup) {
  let latest: Host | undefined
  const { fetch, calls } = fakeFetch((call) => {
    if (call.method === "GET" && call.path === "/drafts/g/suggestions") return json(suggestions)

    if (call.method === "PUT" && call.path === "/drafts/g")
      return save ? save(call) : json({ ...draft.draft, revision: 2 }, { etag: '"2"' })

    if (call.method === "POST" && call.path === "/drafts/g/checks") {
      const body: { kind?: string } = JSON.parse(call.body ?? "{}")

      return json({ ...GATE_RUN, kind: body.kind ?? "GATE" })
    }

    if (call.method === "POST" && call.path.endsWith(":dismiss"))
      return json({ ...suggestions[0], status: "DISMISSED" })

    return null
  })
  const { router, client } = renderRoutes(
    [{ path: "*", element: <Probe draft={draft} edit={edit} onHost={(h) => (latest = h)} /> }],
    `/graphs/g/draft/scenarios${search ? `?${search}` : ""}`,
    { fetch },
  )
  const host = (subject: DiagnosisSubject) => defined(latest, "diagnosis host").host(subject)

  // The suggestions have arrived once the host finds the first one.
  if (suggestions[0])
    await waitFor(() =>
      expect(
        host({ suggestionId: defined(suggestions[0], "first suggestion").id }).dismiss,
      ).toBeDefined(),
    )

  const location = () => `${router.state.location.pathname}${router.state.location.search}`
  // The bodies of the draft saves and of the test-run requests, oldest first.
  const saved = () =>
    calls.flatMap((c): { scenarios: JsonValue[] }[] =>
      c.method === "PUT" ? [JSON.parse(c.body ?? "{}")] : [],
    )
  const checks = () =>
    calls.flatMap((c): JsonObject[] =>
      c.method === "POST" && c.path === "/drafts/g/checks" ? [JSON.parse(c.body ?? "{}")] : [],
    )

  return { host, location, saved, checks, calls, client }
}

describe("real diagnosis host actions and shareable routes", () => {
  it("keeps a subset rerun available after saving removes the previous revision report", async () => {
    await renderHost({ search: "test=restarted&fixSaved=expectation" })

    expect(screen.getByRole("status").textContent).toContain("Expectation saved.")
    expect(screen.getByRole("button", { name: "Re-run this test" })).toBeTruthy()
    cleanup()
    await renderHost({ search: "test=restarted&fixSaved=expectation", edit: vi.fn() })
    expect(document.body.textContent).not.toContain("Expectation saved")
    cleanup()
    await renderHost({ search: "test=missing&fixSaved=expectation" })
    expect(screen.queryByRole("button")).toBeNull()
  })
  it("applies an expectation through the existing draft save and exposes save conflicts", async () => {
    let conflict = false
    const { host, location, saved } = await renderHost({
      save: () =>
        conflict
          ? problem(409, "CONFLICT", "Changed")
          : json({ ...draftWith().draft, revision: 2 }, { etag: '"2"' }),
    })
    const restarted = host({ scenarioId: "restarted" })

    expect(
      defined(restarted.expectationDisabled, "expectationDisabled of the restarted host")(fix),
    ).toBeNull()
    await act(() =>
      defined(restarted.updateExpectation, "updateExpectation of the restarted host")(fix),
    )
    expect(saved()).toEqual([
      expect.objectContaining({
        scenarios: [{ ...RESTARTED, script: [{ expect: { cursor: "end" } }] }],
      }),
    ])
    expect(location()).toContain("fixSaved=expectation")
    conflict = true
    await act(() =>
      expect(
        defined(restarted.updateExpectation, "updateExpectation of the restarted host")(fix),
      ).rejects.toMatchObject({
        status: 409,
        code: "CONFLICT",
      }),
    )
  })
  it("retains removal-specific feedback after the draft refetch", async () => {
    await renderHost({ search: "test=restarted&fixSaved=removed" })
    const status = screen.getByRole("status").textContent

    expect(status).toContain("Check removed. Run the test again to check it.")
    expect(status).not.toContain("Expectation saved")
    expect(screen.getByRole("button", { name: "Re-run this test" })).toBeTruthy()
  })
  it("saves explicit removal and refuses absent, ambiguous and value-conflicting removals", async () => {
    const { host, location, saved } = await renderHost({
      draft: draftWith([
        {
          id: "restarted",
          script: [{ user: "Restart" }, { expect: { says: ["Ready"], cursor: "ask" } }],
        },
      ]),
    })
    const restarted = host({ scenarioId: "restarted" })
    const removal: Fix = { ...fix, target: { check: "says", entry_index: 1, remove_check: true } }

    expect(
      defined(restarted.expectationDisabled, "expectationDisabled of the restarted host")(removal),
    ).toBeNull()
    await act(() =>
      defined(restarted.updateExpectation, "updateExpectation of the restarted host")(removal),
    )
    expect(location()).toContain("fixSaved=removed")
    expect(saved()).toEqual([
      expect.objectContaining({
        scenarios: [
          { id: "restarted", script: [{ user: "Restart" }, { expect: { cursor: "ask" } }] },
        ],
      }),
    ])

    for (const target of [
      { check: "says", entry_index: 0, remove_check: true },
      { check: "missing", entry_index: 1, remove_check: true },
      { check: "says", entry_index: 1, remove_check: true, suggested_value: null },
      { check: "says", entry_index: 1 },
    ])
      expect(
        defined(
          restarted.expectationDisabled,
          "expectationDisabled of the restarted host",
        )({ ...fix, target }),
      ).toBeTruthy()
  })
  it("still saves an explicit null replacement instead of removing a check", async () => {
    const { host, saved } = await renderHost({
      draft: draftWith([{ id: "restarted", script: [{ expect: { ctx: { optional: true } } }] }]),
    })

    await act(() =>
      defined(
        host({ scenarioId: "restarted" }).updateExpectation,
        "updateExpectation of the restarted host",
      )({
        ...fix,
        target: { check: "ctx.optional", entry_index: 0, suggested_value: null },
      }),
    )
    expect(saved()).toEqual([
      expect.objectContaining({
        scenarios: [{ id: "restarted", script: [{ expect: { ctx: { optional: null } } }] }],
      }),
    ])
  })
  it("opens the saved test entry or existing suggestion editor, and customer form with base and note", async () => {
    const { host, location } = await renderHost({})
    const restarted = host({ scenarioId: "restarted" })

    act(() => defined(restarted.editTest, "editTest of the restarted host")(fix))
    expect(location()).toBe("/graphs/g/draft/scenarios?test=restarted&entry=0")
    act(() => defined(restarted.editCustomer, "editCustomer of the restarted host")(fix))
    expect(location()).toContain("customerBase=customer")
    expect(location()).toContain("customerNote=Use+a+customer")
    act(() =>
      defined(
        restarted.editCustomer,
        "editCustomer of the restarted host",
      )({
        ...fix,
        action: "CREATE_TEST_DATA",
        target: { suggested_value: "new_customer" },
      }),
    )
    expect(location()).toContain("customerId=new_customer")
    cleanup()
    const edit = vi.fn<EditSuggestion>()
    const generated = await renderHost({ edit, suggestions: [suggestionOf("s", "generated")] })

    defined(
      generated.host({ scenarioId: "generated" }).editTest,
      "editTest of the generated host",
    )(fix)
    expect(edit).toHaveBeenCalledWith("s", 0)
    cleanup()
    const routed = await renderHost({
      edit,
      suggestions: [suggestionOf("s", "generated", "route")],
    })

    defined(routed.host({ pathId: "route" }).editTest, "editTest of the route host")(fix)
    expect(edit).toHaveBeenLastCalledWith("s", 0)
  })
  it("reruns saved tests with subset GATE and unaccepted suggestions with EXPLORE", async () => {
    const { host, checks, client, location } = await renderHost({
      suggestions: [suggestionOf("s", "restarted")],
    })
    const generated = host({ scenarioId: "restarted" })

    expect(generated.rerunLabel).toBe("Re-run this test")
    await act(() => defined(generated.rerun, "rerun of the generated host")())
    expect(checks().at(-1)).toEqual({ kind: "GATE", scenario_ids: ["restarted"] })
    await act(() => defined(host({ suggestionId: "s" }).rerun, "rerun of the suggestion host")())
    expect(checks().at(-1)).toEqual({ kind: "EXPLORE", suggestion_ids: ["s"] })
    expect(location()).toBe("/graphs/g/draft/scenarios?report=explore")
    expect(diagnosisRerunRequest({ scenarioId: "restarted" })).toEqual({
      body: { kind: "GATE", scenario_ids: ["restarted"] },
      label: "Re-run this test",
    })
    cleanup()
    const saved = await renderHost({})

    await act(() =>
      defined(saved.host({ scenarioId: "restarted" }).rerun, "rerun of the saved restarted host")(),
    )
    expect(saved.checks().at(-1)).toEqual({ kind: "GATE", scenario_ids: ["restarted"] })
    expect(saved.location()).toBe("/graphs/g/draft/scenarios?report=gate")
    expect(diagnosisRerunRequest({})).toEqual({
      body: { kind: "GATE" },
      label: "Run all tests again",
    })
    // The run is cached under its id, so the report shows it without another request.
    expect(client.getQueryData(queryKeys.check("c"))).toMatchObject({ check_id: "c" })
    expect(saved.client.getQueryData(queryKeys.check("c"))).toMatchObject({ kind: "GATE" })
  })
  it("round trips a shareable canvas route and marks planned/taken exits and the divergence card", () => {
    const spec = {
      nodes: {
        ask: { type: "BRANCH", config: {}, edges: { yes: "restarted", no: "end" } },
        restarted: { type: "END", config: {}, edges: {} },
        end: { type: "END", config: {}, edges: {} },
      },
    }
    const diagnosis = defined(
      deriveDiagnosis({ status: "FAILED", failure_node: "ask" }),
      "diagnosis",
    )

    diagnosis.route = { planned: ["ask->restarted:yes"], taken: ["ask->end:no"], diverged_at: 0 }
    const url = defined(
      diagnosisCanvasLink({ graphId: "g", spec, diagnosis }),
      "canvas link of the diagnosis",
    )
    const params = new URL(url, "http://local").searchParams

    expect(params.get("focus")).toBe("ask")
    expect(params.get("canvas")).toBe("flow")
    expect(diagnosisRouteParam(params.get("diagnosisRoute"))).toEqual(diagnosis.route)
    expect(diagnosisRouteParam("bad")).toBeNull()
    const marks = withDiagnosisRoute({
      highlight: NO_HIGHLIGHT,
      route: diagnosis.route,
      exits: exitsOf(spec),
    })

    expect(marks.nodes.get("ask")?.kind).toBe("warning")
    expect(diagnosisRouteClass({ planned: new Set(["p"]), taken: new Set(["t"]) }, ["p"])).toBe(
      "diagnosis-planned",
    )
    expect(diagnosisRouteClass({ planned: new Set(["p"]), taken: new Set(["t"]) }, ["t"])).toBe(
      "diagnosis-taken",
    )
    expect(diagnosisRouteClass(undefined, ["x"])).toBe("")
  })
  it("ignores a contradictory route by dismissing its associated suggestion", async () => {
    const { host, calls } = await renderHost({
      suggestions: [suggestionOf("s", "generated", "route")],
    })

    await act(() => defined(host({ pathId: "route" }).dismiss, "dismiss of the route host")())
    expect(calls.filter((c) => c.method === "POST").map((c) => c.path)).toEqual([
      "/suggestions/s:dismiss",
    ])
  })
})
