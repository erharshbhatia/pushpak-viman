// @vitest-environment jsdom
/**
 * The Connections page (pages/connections) in the console frame: a card per connector with
 * its facts, look-ups and changes ("Show all" past 8), an operation opening to what it needs,
 * the probe, "used by" links to the card that calls it, and a deep link marking a card. The
 * real engine is covered by tests/e2e/connections.spec.ts.
 */
import { cleanup, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest"

import { ShellRoute } from "@/app/layouts/console-shell/ShellRoute"
import { ConnectionsPage } from "@/pages/connections"
import type { Connection, ConnectionOperation, Connections } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"

import { fakeFetch, json, renderRoutes, stubMatchMedia } from "./support/render"

const scrollIntoView = vi.fn()

beforeAll(() => {
  stubMatchMedia()
  Element.prototype.scrollIntoView = scrollIntoView
})

afterAll(() => {
  vi.unstubAllGlobals()
})

afterEach(() => {
  cleanup()
})

function op(name: string, opClass: ConnectionOperation["op_class"]): ConnectionOperation {
  return {
    name,
    op_class: opClass,
    inputs: [{ name: "id", type: "string", required: true }],
    output: "acme.Item",
    readiness: { local: "READY" },
    ready_here: true,
    freshness: "NONE",
    timeout_s: 10,
    error_codes: [],
  }
}

const reads = Array.from({ length: 10 }, (_, n) =>
  op(`items.read_${String(n).padStart(2, "0")}`, "READ"),
)

const ACME: Connection = {
  id: "acme",
  title: "Acme API",
  module: "acme_connector.connector.AcmeConnector",
  environment: "mock",
  endpoint: "https://api.acme.test",
  credentials_configured: true,
  health_check: "acme.ping",
  operations: [op("items.update", "WRITE_IDEMPOTENT"), ...reads],
  types: ["acme.Item"],
  extension_hooks: [],
  versions: [
    {
      ref: "orders@2",
      graph_id: "orders",
      version: 2,
      status: "PUBLISHED",
      is_active: true,
      declared: true,
      nodes: ["load_order"],
    },
  ],
  drafts: [],
}

const BUILT_IN: Connection = {
  ...ACME,
  id: "engine",
  title: "engine",
  environment: null,
  endpoint: null,
  credentials_configured: null,
  health_check: null,
  operations: [op("engine.counter", "WRITE_RECONCILABLE")],
  versions: [],
}

const DATA: Connections = { target: "local", extension_hooks: [], connectors: [ACME, BUILT_IN] }

function renderConnections(path: string, listed: () => Response = () => json(DATA)) {
  const { fetch } = fakeFetch(({ url }) => {
    if (url.endsWith("/connections")) return listed()

    if (url.endsWith("/connections/acme/probe"))
      return json({
        id: "acme",
        status: "reachable",
        reachable: true,
        latency_ms: 12,
        error_class: null,
        check: null,
        checked_at: "2026-12-01T10:00:00Z",
      })

    if (url.endsWith("/catalog/tools") || url.endsWith("/graphs")) return json([])

    return null
  })
  const { router } = renderRoutes(
    [
      {
        element: <ShellRoute />,
        children: [{ path: "connections", element: <ConnectionsPage /> }],
      },
    ],
    path,
    { fetch },
  )

  return router
}

describe("Connections", () => {
  it("draws a card per connector with its facts, in plain words", async () => {
    renderConnections("/connections")

    const acme = await screen.findByTestId("connection-acme")

    expect(screen.getByTestId("connection-acme-env").textContent).toBe("Test copy")
    expect(screen.getByTestId("connection-acme-credentials").textContent).toBe("Set ✓")
    expect(screen.getByTestId("connection-engine-env").textContent).toBe("Built in")
    expect(screen.getByTestId("connection-engine-credentials").textContent).toBe("None needed")
    expect(screen.getByTestId("connection-engine-endpoint").textContent).toBe("Part of this system")
    expect(within(acme).getByRole("heading", { name: /Looks up/ })).toBeTruthy()
    expect(within(acme).getByRole("heading", { name: /Changes/ })).toBeTruthy()
    expect(screen.getByRole("link", { name: "Connections" }).getAttribute("aria-current")).toBe(
      "page",
    )
  })

  it("shows the first 8 look-ups, then all of them", async () => {
    renderConnections("/connections")

    const acme = await screen.findByTestId("connection-acme")

    expect(within(acme).getAllByTestId(/^op-acme-items\.read_/)).toHaveLength(8)
    await userEvent.click(within(acme).getByRole("button", { name: "Show all 10" }))
    expect(within(acme).getAllByTestId(/^op-acme-items\.read_/)).toHaveLength(10)
  })

  it("opens an operation to what it needs and gives back", async () => {
    renderConnections("/connections")

    const operation = await screen.findByTestId("op-acme-items.update")

    await userEvent.click(defined(operation.querySelector("summary"), "operation summary"))
    expect(operation.hasAttribute("open")).toBe(true)
    expect(operation.textContent).toContain("Needs")
    expect(operation.textContent).toContain("Gives back")
    expect(operation.textContent).toContain("Safe to repeat")
  })

  it("checks that a system answers", async () => {
    renderConnections("/connections")

    await userEvent.click(await screen.findByTestId("probe-acme"))
    expect((await screen.findByTestId("probe-acme-result")).textContent).toBe("Reachable · 12 ms")
  })

  it("links a workflow version and the card in it that uses the connector", async () => {
    renderConnections("/connections")

    const node = await screen.findByTestId("used-acme-v:orders@2-node-load_order")

    expect(node.getAttribute("href")).toBe("/graphs/orders/v/2?focus=load_order")
    expect(screen.getByTestId("connection-acme-used").textContent).toContain("Live")
  })

  it("marks and scrolls to the card a link names", async () => {
    renderConnections("/connections#connector-engine")

    const engine = await screen.findByTestId("connection-engine")

    expect(engine.className).toContain("selected")
    expect(screen.getByTestId("connection-acme").className).not.toContain("selected")
    expect(scrollIntoView).toHaveBeenCalled()
  })

  it("says why the list failed: the detail, status, code and diagnostics", async () => {
    renderConnections(
      "/connections",
      () =>
        new Response(
          JSON.stringify({
            status: 503,
            title: "Service Unavailable",
            code: "UNAVAILABLE",
            detail: "The connector registry is not loaded.",
            diagnostics: [
              {
                severity: "error",
                code: "C001",
                yaml_path: "connectors.acme",
                message: "No module",
              },
            ],
          }),
          { status: 503, headers: { "Content-Type": "application/problem+json" } },
        ),
    )

    const alert = await screen.findByRole("alert")

    expect(alert.textContent).toContain("Couldn't list the connections")
    expect(alert.textContent).toContain("The connector registry is not loaded.")
    expect(alert.textContent).toContain("503 UNAVAILABLE")
    expect(alert.textContent).toContain("error C001 at connectors.acme: No module")
  })
})
