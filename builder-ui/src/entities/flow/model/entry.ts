/**
 * The start of a graph is automatic: the first node placed is the
 * entry until the author picks another with "Make this the start" on a node. Nobody types or
 * picks a node id for it. Pure.
 */
import type { JsonObject } from "@/shared/lib/json"

import { hasNode, nodeIds } from "./spec"

/** The node a graph starts at (`entry`), when the document names one. */
export function entryOf(spec: JsonObject): string | null {
  return typeof spec.entry === "string" ? spec.entry : null
}

/**
 * "Make this the start": the document with `nodeId` as its entry. Unchanged when the node does
 * not exist.
 */
export function makeStart(spec: JsonObject, nodeId: string): JsonObject {
  if (!hasNode(spec, nodeId) || spec.entry === nodeId) return spec

  return { ...spec, entry: nodeId }
}

/**
 * The document with an entry that exists: kept when it names a node; otherwise the first node
 * (in `order`, by default the document's node order, which is the order they were placed);
 * removed when the graph has no nodes yet.
 */
export function withAutomaticEntry(spec: JsonObject, order?: readonly string[]): JsonObject {
  const current = entryOf(spec)

  if (current !== null && hasNode(spec, current)) return spec

  const first = (order ?? nodeIds(spec)).find((id) => hasNode(spec, id))

  if (first === undefined) {
    if (!("entry" in spec)) return spec

    const { entry: _gone, ...rest } = spec

    return rest
  }

  return { ...spec, entry: first }
}
