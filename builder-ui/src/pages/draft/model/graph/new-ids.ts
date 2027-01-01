/**
 * The save rule for a new node's id on the flow canvas: a node
 * the saved draft does not have yet, whose id the builder made up when it was added (`extract_1`,
 * `branch_1`), takes its id from the name typed since, as the old canvas's save gave it
 * (`entities/flow/model/document.ts assignIds`). Known nodes and ids an author chose keep theirs. Every reference
 * follows (`rename.renameNode`: edges, the start, scenarios, layout and saved stages). Pure.
 */

import {
  nodeIdFromName,
  isGeneratedId,
  isPlaceholderName,
  hasNode,
  specNodes,
} from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"

import { renameNode } from "./rename"
import type { WorkingCopy } from "./session"

/**
 * The copy with each new, made-up node id (one `savedSpec`, the saved draft, does not have)
 * replaced by one from its typed name, and what was renamed.
 */
export function idsFromNames(
  copy: WorkingCopy,
  savedSpec: JsonObject,
): { copy: WorkingCopy; renamed: ReadonlyMap<string, string> } {
  const nodes = specNodes(copy.spec)
  const taken = new Set(nodes.map((node) => node.id))
  const renamed = new Map<string, string>()
  let next = copy

  for (const { id, title: stored, stored: node } of nodes) {
    if (hasNode(savedSpec, id) || !isGeneratedId(id)) continue

    const title = stored?.trim() ?? ""

    if (!title || isPlaceholderName(title)) continue

    taken.delete(id)
    const to = nodeIdFromName({
      name: title,
      taken,
      fallback: typeof node.type === "string" ? node.type.toLowerCase() : "step",
    })

    taken.add(to)

    if (to === id) continue

    next = renameNode({ copy: next, from: id, to })
    renamed.set(id, to)
  }

  return { copy: next, renamed }
}
