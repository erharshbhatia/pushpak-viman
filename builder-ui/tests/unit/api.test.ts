import { describe, expect, it } from "vitest"

import { isNoContent, isStringList } from "@/shared/api/builder/checks"
import { createBuilderApi } from "@/shared/api/builder/client"
import {
  ApiError,
  BAD_RESPONSE,
  errorFromResponse,
  HTTP_ERROR,
  isApiError,
  NETWORK,
} from "@/shared/api/builder/errors"
import { CLIENT_HEADER, createHttp, unwrap, type FetchLike } from "@/shared/api/builder/http"
import { isBuilderSchema } from "@/shared/api/builder/schema-wire"
import { defined } from "@/shared/lib/defined"
import { parseJson } from "@/shared/lib/json"

import { headersOf } from "./support/fetch-calls"

interface Call {
  url: string
  method: string
  headers: Record<string, string>
  body: string | undefined
}

function fakeFetch(answer: (call: Call) => Response): { fetch: FetchLike; calls: Call[] } {
  const calls: Call[] = []
  const fetch: FetchLike = (url, init) => {
    const call: Call = {
      url,
      method: init.method ?? "GET",
      headers: headersOf(init),
      body: typeof init.body === "string" ? init.body : undefined,
    }

    calls.push(call)

    return Promise.resolve(answer(call))
  }

  return { fetch, calls }
}

const json = (status: number, body: unknown, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  })
const problem = (status: number, body: Record<string, unknown>) =>
  new Response(JSON.stringify({ type: "about:blank", title: "T", status, ...body }), {
    status,
    headers: { "Content-Type": "application/problem+json" },
  })

const draft = {
  graph_id: "g",
  kind: "ROOT",
  revision: 3,
  base_version: 1,
  spec: {},
  layout: null,
  scenarios: [],
  created_at: "2026-01-01T00:00:00Z",
  created_by: "local",
  updated_at: "2026-01-01T00:00:00Z",
  updated_by: "local",
}

const suggestion = (id: string, status: string) => ({
  id,
  graph_id: "g",
  draft_revision: 3,
  path_id: `path-${id}`,
  criterion: "EDGES",
  scenario: {},
  fixture_ref: null,
  status,
  reason: null,
  needs_model: false,
})

const customer = (id: string) => ({
  id,
  revision: 1,
  base: null,
  data: {},
  covers: [],
  origin: "HAND",
  created_by: "local",
})

describe("stored test customer pagination", () => {
  it("returns customers from a single page", async () => {
    const { fetch, calls } = fakeFetch(() =>
      json(200, { items: [customer("first")], next_cursor: null }),
    )
    const api = createBuilderApi(createHttp("/v1/builder", fetch))

    expect(await api.listFixtures()).toMatchObject({ ok: true, data: [customer("first")] })
    expect(calls.map((c) => c.url)).toEqual(["/v1/builder/fixtures?limit=100"])
  })

  it("collects every page, including after an empty page, using only supported parameters", async () => {
    const pages = [
      { items: [customer("first")], next_cursor: "a/b ?+" },
      { items: [], next_cursor: "last" },
      { items: [customer("last")], next_cursor: null },
    ]
    let page = 0
    const { fetch, calls } = fakeFetch(() => json(200, pages[page++]))
    const api = createBuilderApi(createHttp("/v1/builder", fetch))

    expect(await api.listFixtures()).toMatchObject({
      ok: true,
      data: [customer("first"), customer("last")],
    })
    expect(calls.map((c) => c.url)).toEqual([
      "/v1/builder/fixtures?limit=100",
      "/v1/builder/fixtures?limit=100&cursor=a%2Fb+%3F%2B",
      "/v1/builder/fixtures?limit=100&cursor=last",
    ])
  })

  it("returns an empty customer list", async () => {
    const { fetch, calls } = fakeFetch(() => json(200, { items: [], next_cursor: null }))
    const api = createBuilderApi(createHttp("/v1/builder", fetch))

    expect(await api.listFixtures()).toMatchObject({ ok: true, data: [] })
    expect(calls).toHaveLength(1)
  })

  it.each([false, true])(
    "returns errors without a partial customer list (later page: %s)",
    async (later) => {
      const { fetch } = fakeFetch((call) =>
        later && !call.url.includes("cursor=")
          ? json(200, { items: [customer("first")], next_cursor: "last" })
          : problem(503, { detail: "Customer storage is unavailable" }),
      )
      const api = createBuilderApi(createHttp("/v1/builder", fetch))

      expect(await api.listFixtures()).toMatchObject({ ok: false, error: { status: 503 } })
    },
  )

  it("rejects a repeated cursor instead of looping or presenting an incomplete list", async () => {
    const { fetch, calls } = fakeFetch(() => json(200, { items: [], next_cursor: "same" }))
    const api = createBuilderApi(createHttp("/v1/builder", fetch))

    expect(await api.listFixtures()).toMatchObject({ ok: false, error: { code: BAD_RESPONSE } })
    expect(calls).toHaveLength(2)
  })

  it("rejects the obsolete bare-array response", async () => {
    const { fetch } = fakeFetch(() => json(200, []))
    const api = createBuilderApi(createHttp("/v1/builder", fetch))

    expect(await api.listFixtures()).toMatchObject({ ok: false, error: { code: BAD_RESPONSE } })
  })
})

describe("errorFromResponse (problem+json → ApiError)", () => {
  it("maps a conflict", () => {
    const error = errorFromResponse({
      status: 409,
      statusText: "Conflict",
      bodyText: JSON.stringify({
        title: "Conflict",
        status: 409,
        detail: "at revision 4",
        code: "CONFLICT",
      }),
    })

    expect(error).toBeInstanceOf(ApiError)
    expect([error.status, error.code, error.detail, error.diagnostics]).toEqual([
      409,
      "CONFLICT",
      "at revision 4",
      [],
    ])
    expect(error.isConflict).toBe(true)
  })

  it("keeps a refusal’s diagnostics and drops malformed ones", () => {
    const body = {
      title: "Unprocessable Entity",
      status: 422,
      detail: "not valid",
      code: "INVALID",
      diagnostics: [
        {
          code: "V006",
          severity: "error",
          message: "undeclared",
          yaml_path: "nodes.a.save_as",
          hint: null,
        },
        { code: "X", severity: "fatal", message: "m", yaml_path: "p" },
        "junk",
      ],
    }
    const error = errorFromResponse({ status: 422, statusText: "", bodyText: JSON.stringify(body) })

    expect(error.code).toBe("INVALID")
    expect(error.diagnostics.map((d) => d.code)).toEqual(["V006"])
  })

  it("uses the title when a problem has no detail and HTTP_ERROR when it has no code", () => {
    const error = errorFromResponse({
      status: 403,
      statusText: "Forbidden",
      bodyText: JSON.stringify({ title: "Forbidden", status: 403 }),
    })

    expect([error.code, error.detail]).toEqual([HTTP_ERROR, "Forbidden"])
  })

  it("maps a body that is not a problem", () => {
    expect(
      errorFromResponse({
        status: 502,
        statusText: "Bad Gateway",
        bodyText: "<html>proxy error</html>",
      }).detail,
    ).toBe("<html>proxy error</html>")
    expect(
      errorFromResponse({ status: 500, statusText: "Internal Server Error", bodyText: "" }).detail,
    ).toBe("Internal Server Error")
    expect(
      errorFromResponse({ status: 500, statusText: "", bodyText: '{"not":"a problem"}' }).code,
    ).toBe(HTTP_ERROR)
  })
})

describe("http transport", () => {
  it("answers BAD_RESPONSE, with where, when the body fails the call's check", async () => {
    const { fetch } = fakeFetch(() => json(200, ["a", 2]))
    const result = await createHttp("/v1/builder", fetch).request({
      method: "GET",
      path: "/catalog/filters",
      options: {
        check: isStringList,
      },
    })

    expect(result.ok ? "ok" : [result.error.code, result.error.detail]).toEqual([
      BAD_RESPONSE,
      "GET /catalog/filters: the answer does not have the expected shape (at $[1])",
    ])
  })

  it("sends GETs without the client header or a body", async () => {
    const { fetch, calls } = fakeFetch(() => json(200, []))
    const result = await createHttp("/v1/builder/", fetch).request({
      method: "GET",
      path: "/graphs",
      options: {
        check: isStringList,
        query: { limit: 5, cursor: null },
      },
    })

    expect(result).toEqual({ ok: true, data: [], etag: null })
    expect(calls[0]).toMatchObject({
      url: "/v1/builder/graphs?limit=5",
      method: "GET",
      body: undefined,
    })
    expect(defined(calls[0], "first call").headers[CLIENT_HEADER]).toBeUndefined()
  })

  it("sends X-Builder-Client and a JSON body on every POST and PUT, {} when empty", async () => {
    const { fetch, calls } = fakeFetch(() => json(200, []))
    const http = createHttp("/v1/builder", fetch)

    await http.request({
      method: "POST",
      path: "/drafts/g/validate",
      options: { check: isStringList },
    })
    await http.request({
      method: "PUT",
      path: "/graphs/g/active",
      options: { check: isStringList, body: { version: 2 } },
    })
    expect(
      calls.map((c) => [c.method, c.headers[CLIENT_HEADER], c.headers["Content-Type"], c.body]),
    ).toEqual([
      ["POST", "builder-ui", "application/json", "{}"],
      ["PUT", "builder-ui", "application/json", '{"version":2}'],
    ])
  })

  it("sends X-Builder-Client on DELETE without a body", async () => {
    const { fetch, calls } = fakeFetch(() => json(200, { graph_id: "g", revision: 1 }))

    await createHttp("/v1/builder", fetch).request({
      method: "DELETE",
      path: "/drafts/g",
      options: {
        check: isBuilderSchema("DraftDeletedOut"),
      },
    })
    expect(defined(calls[0], "first call").headers[CLIENT_HEADER]).toBe("builder-ui")
    expect(defined(calls[0], "first call").body).toBeUndefined()
    expect(defined(calls[0], "first call").headers["Content-Type"]).toBeUndefined()
  })

  it("returns errors as values: problem, network, not JSON", async () => {
    const answers = [
      () => problem(404, { detail: "g has no draft", code: "NOT_FOUND" }),
      () => {
        throw new TypeError("fetch failed")
      },
      () => new Response("not json", { status: 200 }),
    ]
    const results = []

    for (const answer of answers) {
      const { fetch } = fakeFetch(answer)

      results.push(
        await createHttp("/v1/builder", fetch).request({
          method: "GET",
          path: "/x",
          options: { check: isNoContent },
        }),
      )
    }

    const codes = results.map((r) => (r.ok ? "ok" : `${r.error.status} ${r.error.code}`))

    expect(codes).toEqual(["404 NOT_FOUND", `0 ${NETWORK}`, `200 ${BAD_RESPONSE}`])
  })

  it("unwrap throws the ApiError", async () => {
    const { fetch } = fakeFetch(() => problem(409, { detail: "stale", code: "CONFLICT" }))
    const error: unknown = await unwrap(
      createHttp("/v1/builder", fetch).request({
        method: "PUT",
        path: "/drafts/g",
        options: { check: isNoContent },
      }),
    ).catch((e: unknown) => e)

    expect(isApiError(error) && error.code).toBe("CONFLICT")
  })
})

describe("builder client", () => {
  it("reads truncation and fixture revision headers and filters suggestions locally", async () => {
    const { fetch, calls } = fakeFetch((call) => {
      if (call.url.endsWith("/paths")) return json(200, [], { "X-Paths-Truncated": "true" })

      if (call.url.endsWith("/suggestions"))
        return json(200, [suggestion("a", "NEW"), suggestion("b", "ACCEPTED")])

      return json(200, { ...customer("f"), revision: 7 }, { ETag: '"7"' })
    })
    const api = createBuilderApi(createHttp("/v1/builder", fetch))

    expect(await unwrap(api.getPaths("g"))).toEqual({ paths: [], truncated: true })
    expect(await unwrap(api.listSuggestions("g", "NEW"))).toEqual([suggestion("a", "NEW")])
    expect(calls[1]?.url).toBe("/v1/builder/drafts/g/suggestions")
    expect(await api.getFixture("f")).toMatchObject({ etag: '"7"' })
    expect(
      await api.updateFixture({ fixtureId: "f", etag: '"6"', body: { data: {} } }),
    ).toMatchObject({ etag: '"7"' })
    expect(calls[3]?.headers["If-Match"]).toBe('"6"')
  })
  it("retains missing revision errors instead of treating them as successful writes", async () => {
    const { fetch } = fakeFetch(() =>
      problem(428, { code: "PRECONDITION_REQUIRED", detail: "If-Match required" }),
    )
    const api = createBuilderApi(createHttp("/v1/builder", fetch))

    expect(await api.acceptSuggestion({ suggestionId: "s", draftEtag: "" })).toMatchObject({
      ok: false,
      error: { status: 428 },
    })
    expect(await api.updateFixture({ fixtureId: "f", etag: "", body: { data: {} } })).toMatchObject(
      {
        ok: false,
        error: { status: 428 },
      },
    )
  })
  it("sends test-generation URLs, filters, bodies and concurrency headers", async () => {
    const { fetch, calls } = fakeFetch((call) =>
      json(
        200,
        call.method === "GET" && call.url.includes("/fixtures?")
          ? { items: [], next_cursor: null }
          : [],
      ),
    )
    const api = createBuilderApi(createHttp("/v1/builder", fetch))
    const fixture = { id: "customer", data: {} }
    const generate = {
      criterion: "SIMPLE_PATHS" as const,
      k: 2,
      max_paths: 10,
      use_model: false,
    }

    await api.getPaths("a/b", { criterion: "SIMPLE_PATHS", k: 2, max_paths: 10 })
    await api.getDraftCoverage("a/b")
    await api.getVersionCoverage("a/b", 3)
    await api.generateSuggestions("a/b", generate)
    await api.listSuggestions("a/b", "NEW")
    await api.acceptSuggestion({ suggestionId: "s/1", draftEtag: '"4"' })
    await api.dismissSuggestion("s/1")
    await api.listFixtures()
    await api.createFixture(fixture)
    await api.getFixture("f/1")
    await api.updateFixture({ fixtureId: "f/1", etag: '"2"', body: fixture })
    await api.deleteFixture({ fixtureId: "f/1", etag: '"3"' })
    await api.describeFixture({ description: "Customer", base: "f/1" })
    await api.requestCheck("a/b", { kind: "EXPLORE", suggestion_ids: ["s/1"] })
    expect(
      calls.map(({ method, url, body, headers }) => [
        method,
        url.replace("/v1/builder", ""),
        body === undefined ? undefined : parseJson(body),
        headers["If-Match"],
        headers[CLIENT_HEADER],
      ]),
    ).toEqual([
      [
        "GET",
        "/drafts/a%2Fb/paths?criterion=SIMPLE_PATHS&k=2&max_paths=10",
        undefined,
        undefined,
        undefined,
      ],
      ["GET", "/drafts/a%2Fb/coverage", undefined, undefined, undefined],
      ["GET", "/graphs/a%2Fb/versions/3/coverage", undefined, undefined, undefined],
      ["POST", "/drafts/a%2Fb/suggestions:generate", generate, undefined, "builder-ui"],
      ["GET", "/drafts/a%2Fb/suggestions", undefined, undefined, undefined],
      ["POST", "/suggestions/s%2F1:accept", {}, '"4"', "builder-ui"],
      ["POST", "/suggestions/s%2F1:dismiss", {}, undefined, "builder-ui"],
      ["GET", "/fixtures?limit=100", undefined, undefined, undefined],
      ["POST", "/fixtures", fixture, undefined, "builder-ui"],
      ["GET", "/fixtures/f%2F1", undefined, undefined, undefined],
      ["PUT", "/fixtures/f%2F1", fixture, '"2"', "builder-ui"],
      ["DELETE", "/fixtures/f%2F1", undefined, '"3"', "builder-ui"],
      [
        "POST",
        "/fixtures:describe",
        { description: "Customer", base: "f/1" },
        undefined,
        "builder-ui",
      ],
      [
        "POST",
        "/drafts/a%2Fb/checks",
        { kind: "EXPLORE", suggestion_ids: ["s/1"] },
        undefined,
        "builder-ui",
      ],
    ])
  })

  it("sends only supported path query parameters", async () => {
    const { fetch, calls } = fakeFetch(() => json(200, []))
    const api = createBuilderApi(createHttp("/v1/builder", fetch))
    const query = {
      criterion: "EDGES" as const,
      k: 1,
      max_paths: 25,
      use_model: true,
      obsolete: "ignored",
    }

    await api.getPaths("g", query)
    expect(defined(calls[0], "first call").url).toBe(
      "/v1/builder/drafts/g/paths?criterion=EDGES&k=1&max_paths=25",
    )
  })

  it("omits optional filters and lets the engine apply generation defaults", async () => {
    const { fetch, calls } = fakeFetch(() => json(200, []))
    const api = createBuilderApi(createHttp("/v1/builder", fetch))

    await api.getPaths("g")
    await api.listSuggestions("g")
    expect(await unwrap(api.generateSuggestions("g"))).toEqual([])
    expect(calls.map((c) => [c.url, c.body])).toEqual([
      ["/v1/builder/drafts/g/paths", undefined],
      ["/v1/builder/drafts/g/suggestions", undefined],
      ["/v1/builder/drafts/g/suggestions:generate", "{}"],
    ])
  })

  it("preserves accept ETags, empty deletion responses and problem errors", async () => {
    const answers = [
      () => json(200, draft, { ETag: '"4"' }),
      () => new Response(null, { status: 204 }),
      () => problem(409, { code: "CONFLICT", detail: "stale draft" }),
      () => problem(409, { code: "CONFLICT", detail: "packaged fixture" }),
      () => problem(503, { code: "model_not_configured" }),
    ]
    const { fetch } = fakeFetch(() => defined(answers.shift(), "next mock answer")())
    const api = createBuilderApi(createHttp("/v1/builder", fetch))

    expect(await api.acceptSuggestion({ suggestionId: "s", draftEtag: '"3"' })).toMatchObject({
      ok: true,
      etag: '"4"',
      data: { draft },
    })
    expect(await api.deleteFixture({ fixtureId: "f", etag: '"1"' })).toEqual({
      ok: true,
      data: null,
      etag: null,
    })
    expect(await api.acceptSuggestion({ suggestionId: "s", draftEtag: '"2"' })).toMatchObject({
      ok: false,
      error: { status: 409, code: "CONFLICT" },
    })
    expect(await api.deleteFixture({ fixtureId: "packaged", etag: '"1"' })).toMatchObject({
      ok: false,
      error: { status: 409 },
    })
    expect(await api.describeFixture({ description: "Customer" })).toMatchObject({
      ok: false,
      error: { status: 503, code: "model_not_configured" },
    })
  })

  it("reads a draft with its ETag and saves it with If-Match", async () => {
    const { fetch, calls } = fakeFetch((call) =>
      call.method === "GET"
        ? json(200, draft, { ETag: '"3"' })
        : json(200, { ...draft, revision: 4 }, { ETag: '"4"' }),
    )
    const api = createBuilderApi(createHttp("/v1/builder", fetch))
    const loaded = await unwrap(api.getDraft("g"))

    expect(loaded.etag).toBe('"3"')
    const saved = await unwrap(
      api.saveDraft({
        graphId: "g",
        etag: loaded.etag,
        body: { spec: { nodes: {} }, layout: null, scenarios: [] },
      }),
    )

    expect(saved).toMatchObject({ etag: '"4"', draft: { revision: 4 } })
    expect(calls[1]).toMatchObject({ method: "PUT", url: "/v1/builder/drafts/g" })
    expect(defined(calls[1], "second call").headers["If-Match"]).toBe('"3"')
  })

  it("falls back to the revision when a draft answer has no ETag", async () => {
    const { fetch } = fakeFetch(() => json(201, draft))
    const created = await unwrap(
      createBuilderApi(createHttp("/v1/builder", fetch)).createDraft({
        graphId: "g",
        kind: "ROOT",
        fromVersion: 1,
      }),
    )

    expect(created.etag).toBe('"3"')
  })

  it("sends the documented bodies", async () => {
    const { fetch, calls } = fakeFetch(() => json(200, []))
    const api = createBuilderApi(createHttp("/v1/builder", fetch))

    await api.createDraft({ graphId: "g", kind: "SUBGRAPH", fromVersion: null })
    await api.retire("g", 2)
    await api.requestCheck("g")
    await api.publish("g", { revision: 5, activate: true })
    await api.deleteDraft({ graphId: "g", etag: '"5"' })
    await api.validateDraft("g", "uat")
    expect(calls.map((c) => `${c.method} ${c.url} ${c.body ?? ""}`)).toEqual([
      'POST /v1/builder/drafts {"graph_id":"g","kind":"SUBGRAPH","from_version":null}',
      'POST /v1/builder/graphs/g/versions/2/retire {"confirm":true}',
      "POST /v1/builder/drafts/g/checks {}",
      'POST /v1/builder/drafts/g/publish {"revision":5,"activate":true}',
      "DELETE /v1/builder/drafts/g ",
      "POST /v1/builder/drafts/g/validate?env=uat {}",
    ])
    expect(defined(calls[4], "fifth call").headers["If-Match"]).toBe('"5"')
  })

  it("passes optional gate scenario subsets through unchanged", async () => {
    const { fetch, calls } = fakeFetch(() => json(202, {}))
    const api = createBuilderApi(createHttp("/v1/builder", fetch))

    await api.requestCheck("g", { kind: "GATE", scenario_ids: ["restart", "cancel"] })
    expect(defined(calls[0], "first call").body).toBe(
      '{"kind":"GATE","scenario_ids":["restart","cancel"]}',
    )
  })

  it("encodes path segments and reads the YAML export as text", async () => {
    const { fetch, calls } = fakeFetch(() => new Response("graph:\n  id: a b\n", { status: 200 }))
    const text = await unwrap(
      createBuilderApi(createHttp("/v1/builder", fetch)).exportVersion({
        graphId: "a b",
        version: 1,
        file: "tests",
      }),
    )

    expect(text).toBe("graph:\n  id: a b\n")
    expect(defined(calls[0], "first call").url).toBe(
      "/v1/builder/graphs/a%20b/versions/1/export?file=tests",
    )
  })
})
