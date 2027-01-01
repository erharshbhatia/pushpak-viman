/**
 * What the side panel shows for a node on the flow canvas. The flow canvas keeps no
 * graph state: the panel's editors read the node from the working document and every change is
 * written back to it at once. Writing decodes the fields as a save does (`withNodeProperties`),
 * which trims the name and drops a field that does not decode yet, so the panel cannot simply
 * show the document again: "Explain " would lose its space while typed, and a half-typed value
 * would vanish.
 *
 * So the panel's last properties for a node are held, with the stored settings they wrote (`key`,
 * `flow-edits.ts settingsKey`). While the document still holds exactly those settings the held copy is
 * shown; once anything else changes them (undo, another tab, a rename) the document wins again.
 * Fields that do not decode are reported as the session's problems, so nothing is saved while any
 * exist, as the old canvas did. Pure.
 */
import type { NodeProperties } from "@/entities/flow"
import { settingsKey } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"

/** The panel's last properties for one node, with the settings they wrote. */
export interface Held {
  properties: NodeProperties
  /** The node's stored settings when these properties were written (`settingsKey`). */
  key: string
  /** Fields that did not decode (`<node>.<field>: <reason>`). */
  problems: readonly string[]
}

/** The held copies, by node id. */
export type HeldProperties = ReadonlyMap<string, Held>

/** The held copies the document still matches. */
export function liveHeld(held: HeldProperties, spec: JsonObject): HeldProperties {
  let out: Map<string, Held> | null = null

  for (const [id, entry] of held) {
    if (settingsKey(spec, id) === entry.key) continue

    out ??= new Map(held)
    out.delete(id)
  }

  return out ?? held
}

interface ShownPropertiesInput {
  held: HeldProperties
  nodeId: string
  spec: JsonObject
  fromDocument: NodeProperties
}

/** What the panel shows for `nodeId`: the held copy while it is live, else the document's. */
export function shownProperties({
  held,
  nodeId,
  spec,
  fromDocument,
}: ShownPropertiesInput): NodeProperties {
  const entry = held.get(nodeId)

  return entry && settingsKey(spec, nodeId) === entry.key ? entry.properties : fromDocument
}

/** Every field that does not decode, of the held copies that are live. */
export function heldProblems(held: HeldProperties, spec: JsonObject): string[] {
  return [...liveHeld(held, spec).values()].flatMap((entry) => entry.problems)
}
