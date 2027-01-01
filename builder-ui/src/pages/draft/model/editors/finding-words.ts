/**
 * The words a validation finding may name: a node field by
 * the label its panel shows (a tool input by its catalog title, "Account ID"), a message
 * by its text, an action by its title. Built from the working spec and the editor catalog. Pure
 * (`useFindingWords` adds the editor registry's field labels; it lives apart so the panel's
 * form can use this without importing the registry back).
 */

import type { FindingWords } from "@/entities/flow"
import { agentTools, responseText, specNode, specParams, specResponses } from "@/entities/flow"
import type { ToolOut } from "@/shared/api/builder/dto"
import { asObject, type JsonObject } from "@/shared/lib/json"

import type { FieldDef } from "./types"

/** A node type's panel fields (the editor registry's), for labels; none when unknown. */
export type FieldsOf = (type: string) => readonly FieldDef[]

interface FieldLabelOfInput {
  spec: JsonObject
  tools: readonly ToolOut[]
  nodeId: string
  path: readonly (string | number)[]
  fieldsOf?: FieldsOf
}

interface InputOfInput {
  tool: unknown
  name: unknown
}

/** The label of the field at `path` inside node `nodeId` of `spec`, or null when unknown. */
export function fieldLabelOf({
  spec,
  tools,
  nodeId,
  path,
  fieldsOf = () => [],
}: FieldLabelOfInput): string | null {
  const node = specNode(spec, nodeId)?.stored ?? {}
  const inputOf = ({ tool, name }: InputOfInput): string | null => {
    if (typeof tool !== "string" || typeof name !== "string") return null

    const input = tools.find((t) => t.name === tool)?.inputs.find((i) => i.name === name)

    return input?.title?.trim() || null
  }

  if (path[0] === "input" && path.length >= 2) return inputOf({ tool: node.tool, name: path[1] })

  if (path[0] === "calls" && path[2] === "input" && path.length >= 4) {
    return inputOf({ tool: asObject(asObject(node.calls)[String(path[1])]).tool, name: path[3] })
  }

  if (path[0] === "tools" && path[2] === "bind" && path.length >= 4) {
    const entry = agentTools(node.tools).find((t) => t.index === path[1])

    return inputOf({ tool: entry?.name, name: path[3] })
  }

  let best: { label: string; length: number } | null = null

  for (const field of typeof node.type === "string" ? fieldsOf(node.type) : []) {
    const prefix = field.path.every((part, i) => path[i] === part)

    if (prefix && field.path.length > 0 && (!best || field.path.length > best.length)) {
      best = { label: field.label, length: field.path.length }
    }
  }

  return best?.label ?? null
}

interface FindingWordsForInput {
  spec: JsonObject
  tools: readonly ToolOut[]
  fieldsOf?: FieldsOf
}

/** The words findings use for this document's fields, messages and tools. */
export function findingWordsFor({ spec, tools, fieldsOf }: FindingWordsForInput): FindingWords {
  const doc = {
    responses: specResponses(spec),
    params: specParams(spec),
    scope: [],
    fields: [],
    language: "en",
  }

  return {
    fieldLabel: (nodeId, path) => fieldLabelOf({ spec, tools, nodeId, path, fieldsOf }),
    messageText: (id) => responseText(doc, id),
    toolTitle: (tool) => tools.find((t) => t.name === tool)?.title?.trim() || null,
  }
}
