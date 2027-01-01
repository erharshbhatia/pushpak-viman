/**
 * Pure helpers of the Connections page, in plain words:
 * labels for a connector's environment, credentials and probe result, operations grouped into
 * "looks up" and "changes", and the "used by" links by workflow. No React, no tenant words:
 * everything shown comes from `GET /connections` (and the tool catalog's titles).
 */

import type { Connection, ConnectionOperation, ConnectionProbe } from "@/shared/api/builder/dto"
import { routes } from "@/shared/config/routes"
import { lookup } from "@/shared/lib/guards"
import { unreachable } from "@/shared/lib/unreachable"

export interface OperationGroups {
  reads: ConnectionOperation[]
  writes: ConnectionOperation[]
}

/** READ operations (for `FETCH`) and every write class (for `ACT`), each by name. */
export function groupOperations(operations: readonly ConnectionOperation[]): OperationGroups {
  const groups: OperationGroups = { reads: [], writes: [] }

  for (const op of operations.toSorted((a, b) => a.name.localeCompare(b.name)))
    (op.op_class === "READ" ? groups.reads : groups.writes).push(op)

  return groups
}

/** True for the engine's own tools: no endpoint and no credentials to report. */
export function isInEngine(connection: Connection): boolean {
  return connection.endpoint === null && connection.credentials_configured === null
}

/** Environments in words. */
const ENVIRONMENT_WORDS = {
  mock: "Test copy",
  local: "Test copy",
  uat: "Testing system",
  prod: "Real system",
} satisfies Record<string, string>

/** The environment badge: what the connector reports, in words, else a plain fallback. */
export function environmentLabel(connection: Connection): string {
  if (connection.environment)
    return lookup(ENVIRONMENT_WORDS, connection.environment.toLowerCase()) ?? connection.environment

  return isInEngine(connection) ? "Built in" : "Not reported"
}

/** Whether sign-in details are set, never their value. */
export function credentialsLabel(connection: Connection): string {
  if (connection.credentials_configured === null) return "None needed"

  return connection.credentials_configured ? "Set ✓" : "Missing ✗"
}

/**
 * How a change behaves if it is sent again, in words (never the op class code); null for a
 * look-up, which changes nothing.
 */
export function repeatText(operation: ConnectionOperation): string | null {
  if (operation.op_class === "READ") return null

  return operation.op_class === "WRITE_IDEMPOTENT"
    ? "Safe to repeat"
    : "Sent once, checked if unsure"
}

const ERROR_CLASSES = {
  TIMEOUT: "no answer within the time limit",
  TRANSIENT: "could not connect, or the server failed",
  AUTH: "the server refused the credentials",
  RATE_LIMITED: "the server is limiting requests",
  ERROR: "the health check itself failed",
} satisfies Record<string, string>

/** A probe's error class in words: "unknown reason" when there is none, the code when unknown. */
export function errorClassText(errorClass: string | null): string {
  if (!errorClass) return "unknown reason"

  return lookup(ERROR_CLASSES, errorClass) ?? errorClass
}

export function probeSummary(probe: ConnectionProbe): string {
  switch (probe.status) {
    case "reachable":
      return `Reachable · ${probe.latency_ms ?? 0} ms`
    case "unreachable":
      return `Unreachable · ${errorClassText(probe.error_class)} (${probe.error_class ?? "?"})`
    case "not_supported":
      return "Not supported: this connector declares no health check, so nothing is called."
    default:
      return unreachable(probe.status)
  }
}

/** A field as `name*: type` (required marked with `*`). */
export function fieldText(field: { name: string; type: string; required: boolean }): string {
  return `${field.name}${field.required ? "*" : ""}: ${field.type}`
}

/** The readiness line: `local READY · uat ASSUMED · prod READY`. */
export function readinessText(operation: ConnectionOperation): string {
  return Object.entries(operation.readiness)
    .map(([env, readiness]) => `${env} ${readiness}`)
    .join(" · ")
}

/** One stored version or draft that uses a connector, as its card links to it. */
export interface UseLink {
  key: string
  /** `graph@3` or `graph (draft r2)` (developers). */
  label: string
  graphId: string
  /** `version 3` or `changes not live yet`, beside the workflow's name. */
  which: string
  href: string
  /** Where the graph lists the connector in `graph.connectors`. */
  declared: boolean
  status: string | null
  active: boolean
  nodes: { id: string; href: string }[]
}

interface WithFocusInput {
  base: string
  nodeId: string
}

function withFocus({ base, nodeId }: WithFocusInput): string {
  return `${base}?focus=${encodeURIComponent(nodeId)}`
}

/** Every stored version and draft that uses the connector, linked to its canvas and nodes. */
export function usedBy(connection: Connection): UseLink[] {
  const versions = connection.versions.map((use): UseLink => {
    const href = routes.version(use.graph_id, use.version)

    return {
      key: `v:${use.ref}`,
      label: use.ref,
      graphId: use.graph_id,
      which: `version ${use.version}`,
      href,
      declared: use.declared,
      status: use.status,
      active: use.is_active,
      nodes: use.nodes.map((id) => ({ id, href: withFocus({ base: href, nodeId: id }) })),
    }
  })
  const drafts = connection.drafts.map((use): UseLink => {
    const href = routes.draft(use.graph_id)

    return {
      key: `d:${use.graph_id}`,
      label: `${use.graph_id} (draft r${use.revision})`,
      graphId: use.graph_id,
      which: "changes not live yet",
      href,
      declared: use.declared,
      status: null,
      active: false,
      nodes: use.nodes.map((id) => ({ id, href: withFocus({ base: href, nodeId: id }) })),
    }
  })

  return [...versions, ...drafts]
}
