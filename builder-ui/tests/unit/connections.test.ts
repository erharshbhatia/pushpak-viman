/** The Connections page's pure helpers: labels, grouping, probe text, used-by links. */
import { describe, expect, it } from "vitest"

import {
  credentialsLabel,
  environmentLabel,
  fieldText,
  groupOperations,
  probeSummary,
  readinessText,
  repeatText,
  usedBy,
} from "@/pages/connections/model/connections"
import type { Connection, ConnectionOperation, ConnectionProbe } from "@/shared/api/builder/dto"
import { connectorAnchor, routes } from "@/shared/config/routes"

function op(name: string, opClass: ConnectionOperation["op_class"]): ConnectionOperation {
  return {
    name,
    op_class: opClass,
    inputs: [{ name: "id", type: "string", required: true }],
    output: "acme.Item",
    readiness: { local: "READY", uat: "ASSUMED", prod: "UNAVAILABLE" },
    ready_here: true,
    freshness: "NONE",
    timeout_s: 10,
    error_codes: [],
  }
}

function connection(overrides: Partial<Connection> = {}): Connection {
  return {
    id: "acme",
    title: "Acme API",
    module: "acme_connector.connector.AcmeConnector",
    environment: "uat",
    endpoint: "https://api.acme.test:8443",
    credentials_configured: true,
    health_check: "acme.ping",
    operations: [
      op("items.update", "WRITE_IDEMPOTENT"),
      op("items.get", "READ"),
      op("items.list", "READ"),
    ],
    types: ["acme.Item"],
    extension_hooks: ["acme_connector.extension:install"],
    versions: [
      {
        ref: "orders@2",
        graph_id: "orders",
        version: 2,
        status: "PUBLISHED",
        is_active: true,
        declared: true,
        nodes: ["load", "save"],
      },
    ],
    drafts: [{ graph_id: "orders", revision: 5, declared: false, nodes: ["load"] }],
    ...overrides,
  }
}

describe("connections model", () => {
  it("groups operations into reads and writes, by name", () => {
    const { reads, writes } = groupOperations(connection().operations)

    expect(reads.map((o) => o.name)).toEqual(["items.get", "items.list"])
    expect(writes.map((o) => o.name)).toEqual(["items.update"])
  })

  it("labels environment and credentials in plain words", () => {
    expect(environmentLabel(connection())).toBe("Testing system")
    expect(environmentLabel(connection({ environment: "mock" }))).toBe("Test copy")
    expect(environmentLabel(connection({ environment: "prod" }))).toBe("Real system")
    expect(environmentLabel(connection({ environment: "staging" }))).toBe("staging")
    expect(environmentLabel(connection({ environment: null }))).toBe("Not reported")
    const engine = connection({ environment: null, endpoint: null, credentials_configured: null })

    expect(environmentLabel(engine)).toBe("Built in")
    expect(credentialsLabel(engine)).toBe("None needed")
    expect(credentialsLabel(connection())).toBe("Set ✓")
    expect(credentialsLabel(connection({ credentials_configured: false }))).toBe("Missing ✗")
  })

  it("says what an operation does to the system, never its class code", () => {
    expect(repeatText(op("a", "READ"))).toBeNull()
    expect(repeatText(op("a", "WRITE_IDEMPOTENT"))).toBe("Safe to repeat")
    expect(repeatText(op("a", "WRITE_RECONCILABLE"))).toBe("Sent once, checked if unsure")
  })

  it("summarises a probe", () => {
    const base: ConnectionProbe = {
      id: "acme",
      status: "reachable",
      reachable: true,
      latency_ms: 12,
      error_class: null,
      check: "acme.ping",
      checked_at: "2026-10-04T00:00:00Z",
    }

    expect(probeSummary(base)).toBe("Reachable · 12 ms")
    expect(
      probeSummary({ ...base, status: "unreachable", reachable: false, error_class: "TIMEOUT" }),
    ).toBe("Unreachable · no answer within the time limit (TIMEOUT)")
    expect(
      probeSummary({ ...base, status: "not_supported", reachable: null, latency_ms: null }),
    ).toMatch(/^Not supported/)
  })

  it("formats fields and readiness", () => {
    expect(fieldText({ name: "id", type: "string", required: true })).toBe("id*: string")
    expect(readinessText(op("x", "READ"))).toBe("local READY · uat ASSUMED · prod UNAVAILABLE")
  })

  it("links every version and draft that uses it, focused on its nodes", () => {
    const [version, draft] = usedBy(connection())

    expect(version).toMatchObject({
      label: "orders@2",
      graphId: "orders",
      which: "version 2",
      href: "/graphs/orders/v/2",
      active: true,
      declared: true,
    })
    expect(version?.nodes).toEqual([
      { id: "load", href: "/graphs/orders/v/2?focus=load" },
      { id: "save", href: "/graphs/orders/v/2?focus=save" },
    ])
    expect(draft).toMatchObject({
      label: "orders (draft r5)",
      which: "changes not live yet",
      href: "/graphs/orders/draft",
      declared: false,
    })
    expect(draft?.nodes).toEqual([{ id: "load", href: "/graphs/orders/draft?focus=load" }])
  })

  it("builds the card anchor the tool picker links to", () => {
    expect(routes.connections()).toBe("/connections")
    expect(routes.connections("acme")).toBe("/connections#connector-acme")
    expect(connectorAnchor("a.b c")).toBe("connector-a_b_c")
  })
})
