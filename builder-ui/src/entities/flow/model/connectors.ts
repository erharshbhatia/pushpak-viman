/**
 * `graph.connectors` is derived, never typed: it is the set of
 * connector packages the graph uses, from
 *
 * - every tool a node calls (FETCH `calls.*.tool`, ACT `tool`, AGENT `tools`, and any other
 *   `tool` a node names), through the catalog's `package` of that tool; and
 * - every named type the graph declares (`<namespace>.<Name>` in context slots, interface
 *   fields, local type fields, policy outputs, and node `type` / `schema` fields), through the
 *   catalog's type `namespace`.
 *
 * The engine's own package (`engine`) and `local` types need no connector (V007, V005). A tool
 * the catalog does not know keeps whatever the graph declared, so nothing is dropped that the
 * author may still need; V007 reports the unknown tool. Pure.
 */
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { specContext, specHeader, specNodes } from "./spec"

/** What the derivation reads from the catalog (`/catalog/tools`, `/catalog/types`). */
export interface ConnectorCatalog {
  tools: readonly { name: string; package: string }[]
  types: readonly { name: string; namespace: string }[]
}

/** Packages that are not connectors: the engine's built-ins and the graph's own types. */
const NOT_CONNECTORS = new Set(["engine", "local"])

/** A named type inside a type expression: `gpucloud.Account`, `list<gpucloud.Instance>`, `map<string, x.Y>`. */
const NAMED_TYPE = /\b([a-z][a-z0-9_]*)\.[A-Z][A-Za-z0-9_]*/g

/** Keys whose values are not tools: ways out, and expressions for arguments of any name. */
const NO_TOOLS_UNDER = new Set(["edges", "input", "bind"])

export function toolsUsed(spec: JsonObject): string[] {
  const found = new Set<string>()
  const visit = (value: JsonValue | undefined, key: string | null) => {
    if (typeof value === "string") {
      if (key === "tool") found.add(value)

      return
    }

    if (Array.isArray(value)) {
      for (const item of value) {
        if (key === "tools" && typeof item === "string") found.add(item)
        else visit(item, null)
      }

      return
    }

    if (value !== null && typeof value === "object") {
      for (const [k, v] of Object.entries(value)) {
        if (!NO_TOOLS_UNDER.has(k)) visit(v, k)
      }
    }
  }

  for (const node of specNodes(spec)) visit(node.stored, null)

  return [...found]
}

/** Every type expression the document declares (where V005 resolves types). */
export function typeExpressions(spec: JsonObject): string[] {
  const out: string[] = []
  const push = (value: JsonValue | undefined) => {
    if (typeof value === "string") out.push(value)
  }
  const fieldTypes = (fields: JsonValue | undefined) => {
    for (const field of Object.values(asObject(fields))) push(asObject(field).type)
  }

  for (const slot of Object.values(specContext(spec))) push(asObject(slot).type)

  const iface = asObject(spec.interface)

  fieldTypes(iface.inputs)
  fieldTypes(iface.outputs)

  for (const decl of Object.values(asObject(spec.types))) fieldTypes(asObject(decl).fields)

  for (const policy of Object.values(asObject(spec.policies))) fieldTypes(asObject(policy).output)

  for (const { stored } of specNodes(spec)) {
    push(asObject(stored.slot).type)
    push(stored.schema)
    fieldTypes(stored.output)
  }

  return out
}

/** The namespaces of the named types in `expression`. */
function typeNamespaces(expression: string): string[] {
  return [...expression.matchAll(NAMED_TYPE)].flatMap((m) => (m[1] ? [m[1]] : []))
}

/** The connector packages `spec` uses (sorted), and whether it calls a tool the catalog does not know. */
export function connectorsUsed(
  spec: JsonObject,
  catalog: ConnectorCatalog,
): { packages: string[]; unknownTool: boolean } {
  const packageOf = new Map(catalog.tools.map((t) => [t.name, t.package]))
  const namespaces = new Set(catalog.types.map((t) => t.namespace))
  const used = new Set<string>()
  let unknownTool = false

  for (const tool of toolsUsed(spec)) {
    const pkg = packageOf.get(tool)

    if (pkg === undefined) unknownTool = true
    else used.add(pkg)
  }

  for (const expression of typeExpressions(spec)) {
    for (const ns of typeNamespaces(expression)) if (namespaces.has(ns)) used.add(ns)
  }

  for (const pkg of NOT_CONNECTORS) used.delete(pkg)

  return { packages: [...used].toSorted(), unknownTool }
}

/** `graph.connectors` as the document declares it. */
export function declaredConnectors(spec: JsonObject): string[] {
  const value = specHeader(spec).stored.connectors

  return Array.isArray(value) ? value.filter((v): v is string => typeof v === "string") : []
}

/**
 * The document with `graph.connectors` set to the packages it uses (the same object when that
 * is already so). With a tool the catalog does not know, the declared packages are kept and the
 * used ones added.
 */
export function withDerivedConnectors(spec: JsonObject, catalog: ConnectorCatalog): JsonObject {
  if (spec.graph === undefined || spec.graph === null || typeof spec.graph !== "object") return spec

  const { packages, unknownTool } = connectorsUsed(spec, catalog)
  const current = declaredConnectors(spec)
  const next = unknownTool ? [...new Set([...current, ...packages])].toSorted() : packages

  if (next.length === current.length && next.every((p, i) => p === current[i])) return spec

  return { ...spec, graph: { ...asObject(spec.graph), connectors: next } }
}
