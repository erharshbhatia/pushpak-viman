/**
 * The jsdom harness the UI tests share: the real providers (builder API, react-query, router) around what a test renders, a fake `fetch` that answers per call and records each one,
 * response builders, and the jsdom gaps (`matchMedia`, `scrollTo`) stubbed.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { render, type RenderOptions, type RenderResult } from "@testing-library/react"
import type { ReactElement, ReactNode } from "react"
import {
  createMemoryRouter,
  MemoryRouter,
  RouterProvider,
  type RouteObject,
} from "react-router-dom"
import { vi } from "vitest"

import { ApiProvider } from "@/shared/api/builder/api-context"
import { createBuilderApi, type BuilderApi } from "@/shared/api/builder/client"
import type { Diagnostic } from "@/shared/api/builder/dto"
import { createHttp, type FetchLike } from "@/shared/api/builder/http"

/** jsdom has no `matchMedia`; the sidebar asks whether the screen is phone-sized. Undo with `vi.unstubAllGlobals()`. */
export function stubMatchMedia(): void {
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: false,
    media: query,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
  }))
}

/** jsdom has no scrolling; pages that land on a deep link scroll the window. Undo with `vi.unstubAllGlobals()`. */
export function stubScrollTo(): void {
  vi.stubGlobal("scrollTo", () => undefined)
}

/** What `json` answers with: anything `JSON.stringify` takes (typed API records included). */
type JsonBody = Parameters<typeof JSON.stringify>[0]

/** A 200 JSON answer (or `status`), with an `ETag` when given. */
export function json(body: JsonBody, init: { status?: number; etag?: string } = {}): Response {
  const headers: Record<string, string> = { "Content-Type": "application/json" }

  if (init.etag !== undefined) headers.ETag = init.etag

  return new Response(JSON.stringify(body), { status: init.status ?? 200, headers })
}

/** An error answer as the builder API sends it (`application/problem+json`). */
export function problem(
  status: number,
  code: string,
  detail: string,
  diagnostics: readonly Diagnostic[] = [],
): Response {
  return new Response(JSON.stringify({ status, title: code, code, detail, diagnostics }), {
    status,
    headers: { "Content-Type": "application/problem+json" },
  })
}

/** One request the fake `fetch` received. `path` drops the builder API's `/v1/builder` prefix. */
export interface FetchCall {
  method: string
  url: string
  path: string
  headers: Headers
  body: string | null
}

/** How the fake `fetch` answers a call; null leaves it unanswered (the query stays loading). */
export type Answer = (call: FetchCall) => Response | null

/** A fake `fetch` and the calls it has received, oldest first. */
export interface FakeFetch {
  fetch: FetchLike
  calls: FetchCall[]
}

/** A `fetch` that answers through `answer` and records every call; by default nothing answers. */
export function fakeFetch(answer: Answer = () => null): FakeFetch {
  const calls: FetchCall[] = []
  const fetch: FetchLike = (url, init) => {
    const call: FetchCall = {
      method: init.method ?? "GET",
      url,
      path: new URL(url, "http://test").pathname.replace(/^\/v1\/builder/, ""),
      headers: new Headers(init.headers),
      body: typeof init.body === "string" ? init.body : null,
    }

    calls.push(call)

    const response = answer(call)

    return response ? Promise.resolve(response) : new Promise<Response>(() => undefined)
  }

  return { fetch, calls }
}

/** A query client that neither retries a failed query nor a failed mutation. */
export function testQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
}

/** What the providers hold; each part left out gets a test default. */
export interface ProviderOptions {
  /** The builder API's `fetch` (default: never answers). Ignored when `api` is given. */
  fetch?: FetchLike
  api?: BuilderApi
  client?: QueryClient
}

/** The builder API and react-query providers, ready to wrap a tree or a `renderHook`. */
export function providers(options: ProviderOptions = {}) {
  const api = options.api ?? createBuilderApi(createHttp("/v1/builder", options.fetch))
  const client = options.client ?? testQueryClient()

  function Providers({ children }: { children: ReactNode }) {
    return (
      <ApiProvider api={api}>
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      </ApiProvider>
    )
  }

  return { Providers, api, client }
}

/** Renders `ui` at `path` in a memory router inside the providers; `rerender` keeps them. */
export function renderWithApi(
  ui: ReactElement,
  options: ProviderOptions & { path?: string } = {},
): RenderResult & { client: QueryClient } {
  const { Providers, client } = providers(options)
  const path = options.path ?? "/"

  function Wrapper({ children }: { children: ReactNode }) {
    return (
      <Providers>
        <MemoryRouter initialEntries={[path]}>{children}</MemoryRouter>
      </Providers>
    )
  }

  const renderOptions: Omit<RenderOptions, "queries"> = { wrapper: Wrapper }

  return { ...render(ui, renderOptions), client }
}

/** Renders a route tree at `path` inside the providers; the router shows where it navigated. */
export function renderRoutes(
  routes: RouteObject[],
  path: string,
  options: ProviderOptions = {},
): RenderResult & { client: QueryClient; router: ReturnType<typeof createMemoryRouter> } {
  const { Providers, client } = providers(options)
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  const result = render(
    <Providers>
      <RouterProvider router={router} />
    </Providers>,
  )

  return { ...result, client, router }
}
