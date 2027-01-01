/**
 * Copy, paste and duplicate a node on the canvas: the copy keeps the node's
 * type and settings, is named "<name> (copy)" through its `title`, gets an id
 * generated from that name, no edges, and lands next to the original without covering another
 * node. Pure.
 */

import type { CanvasNode, NodeProperties, Point } from "@/entities/flow/model/canvas-node"
import { friendlyOf } from "@/entities/flow/model/catalog-friendly"
import { humanize, nodeIdFromName } from "@/entities/flow/model/ids"
import { isGeneratedId, isPlaceholderName } from "@/entities/flow/model/name-words"
import { TITLE_PROPERTY } from "@/entities/flow/model/node-title"

/** A node on the clipboard: what a paste needs to make a copy of it. */
export interface CopiedNode {
  type: string
  properties: NodeProperties
  position: Point
  /** The name the node went by on the canvas (its card title), when it had no title of its own. */
  name?: string
}

const COPY_SUFFIX = / \(copy(?: \d+)?\)$/

/**
 * The clipboard's copy of `node`; `name` is the name its card showed, kept when it has no title.
 */
export function copyNode(
  node: Pick<CanvasNode, "type" | "position" | "data">,
  name?: string,
): CopiedNode {
  const copied: CopiedNode = {
    type: node.data.type,
    properties: structuredClone(node.data.properties),
    position: { ...node.position },
  }

  if (name) copied.name = name

  return copied
}

/**
 * The name a node goes by: its `title`, else the name its card showed, else its id in
 * words when the id means something, else its kind ("Reply to the customer").
 */
export function nameOfCopied(copy: CopiedNode): string {
  const title = copy.properties[TITLE_PROPERTY]

  if (typeof title === "string" && title.trim() !== "" && !isPlaceholderName(title))
    return title.trim()

  if (copy.name?.trim()) return copy.name.trim()

  const label = typeof copy.properties.label === "string" ? copy.properties.label : ""

  return label && !isGeneratedId(label) ? humanize(label) : friendlyOf(copy.type).title
}

/**
 * "<name> (copy)", else "<name> (copy 2)", ... — the first not in `takenNames` (an earlier copy's
 * suffix is dropped).
 */
export function copyName(name: string, takenNames: ReadonlySet<string>): string {
  const base = name.replace(COPY_SUFFIX, "")
  let candidate = `${base} (copy)`

  for (let n = 2; takenNames.has(candidate); n++) candidate = `${base} (copy ${n})`

  return candidate
}

interface PasteNodeInput {
  copy: CopiedNode
  taken: ReadonlySet<string>
  position: Point
  takenNames?: ReadonlySet<string>
}

/**
 * The pasted node, at `position`: named "<name> (copy)" (unique among `takenNames`), with an id
 * from that name, unique among `taken` (also its label, which the save keeps as the node id).
 */
export function pasteNode({
  copy,
  taken,
  position,
  takenNames = new Set(),
}: PasteNodeInput): CanvasNode {
  const title = copyName(nameOfCopied(copy), takenNames)
  const id = nodeIdFromName({ name: title, taken, fallback: copy.type.toLowerCase() })

  return {
    id,
    type: copy.type,
    position,
    data: {
      type: copy.type,
      properties: { ...structuredClone(copy.properties), [TITLE_PROPERTY]: title, label: id },
    },
  }
}
