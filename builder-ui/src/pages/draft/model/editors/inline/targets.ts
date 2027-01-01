/**
 * Edge target options for the picker: each
 * node by its name (`entities/flow/model/node-names.ts`: the author's name, else what the node does, never its
 * id), with its description, or else the text of its first message (RESPOND/INFORM `message`, a
 * question's `prompt`, HANDOFF's `customer_message`). Pure.
 */

import type { NodeProperties } from "@/entities/flow"
import { friendlyOf, isConversationEnd, responseTemplate } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"

import type { EdgeTargetOption } from "../types"
import { readableText } from "./message"

const MESSAGE_FIELDS = ["message", "prompt", "customer_message"] as const

/** The node's description, else the text of its first message, for the target picker. */
export function nodeSummary(properties: NodeProperties, spec: JsonObject): string | undefined {
  if (typeof properties.description === "string" && properties.description.trim() !== "") {
    return properties.description.trim()
  }

  for (const field of MESSAGE_FIELDS) {
    const id = properties[field]

    if (typeof id !== "string" || id === "") continue

    const template = responseTemplate(spec, id)

    // Details read as their names, never as template code.
    if (template && template.text.trim() !== "")
      return `“${readableText(spec, template.text).trim()}”`
  }

  return undefined
}

interface TargetOptionsInput {
  nodes: readonly { id: string; type: string; properties: NodeProperties }[]
  spec: JsonObject
  nameOf?: (canvasId: string) => string | undefined
}

/**
 * The target options, named by `nameOf` (canvas id → name). A name that only repeats the
 * node's message is not followed by the message again.
 */
export function targetOptions({
  nodes,
  spec,
  nameOf = () => undefined,
}: TargetOptionsInput): EdgeTargetOption[] {
  return nodes
    .map((n) => {
      const nodeId = n.properties.label || n.id
      const label = nameOf(n.id) ?? nameOf(nodeId) ?? "Unnamed step"
      const summary = nodeSummary(n.properties, spec)
      const description = summary && !repeats({ name: label, summary }) ? summary : undefined

      const option: EdgeTargetOption = { id: n.id, label, type: n.type }

      if (nodeId !== n.id) option.nodeId = nodeId

      if (description) option.description = description

      return option
    })
    .toSorted((a, b) => a.label.localeCompare(b.label))
}

interface RepeatsInput {
  name: string
  summary: string
}

/** Whether a name made from a message ("Ask: Is this right?") already says the message. */
function repeats({ name, summary }: RepeatsInput): boolean {
  const words = name
    .replace(/^[A-Z][a-z]+: /, "")
    .replace(/…$/, "")
    .trim()
    .toLowerCase()

  return words.length > 0 && summary.toLowerCase().replace(/^“/, "").startsWith(words)
}

/** The shared ending among the targets, if there is one already. */
export function conversationEndTarget(
  targets: readonly EdgeTargetOption[],
): EdgeTargetOption | undefined {
  return targets.find((t) => isConversationEnd({ id: t.nodeId ?? t.id, type: t.type }))
}

interface GroupTargetsInput {
  targets: readonly EdgeTargetOption[]
  self: string
  value: string
}

/** Options by type, the edited node left out unless `value` is it (a loop). */
export function groupTargets({
  targets,
  self,
  value,
}: GroupTargetsInput): [string, EdgeTargetOption[]][] {
  const groups = new Map<string, EdgeTargetOption[]>()

  for (const t of targets) {
    const isSelf = t.id === self || t.nodeId === self

    if (isSelf && t.id !== value) continue

    const group = friendlyOf(t.type).title
    const list = groups.get(group) ?? []

    list.push(t)
    groups.set(group, list)
  }

  return [...groups.entries()].toSorted(([a], [b]) => a.localeCompare(b))
}
