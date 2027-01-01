/**
 * An AGENT step's `tools`: each entry is a tool's name, or `{tool, bind}` when the workflow fixes
 * some of its arguments (`bind`: argument → expression). The model never sees a bound argument.
 * Edits keep every entry they do not touch exactly as it is stored. Pure.
 */
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

export interface AgentTool {
  /** Its place in the stored list (`tools[index]`). */
  index: number
  name: string
  bind: JsonObject
}

/** The entry's tool name, or null when it is neither of the two forms. */
function nameOf(entry: JsonValue): string | null {
  const name = typeof entry === "string" ? entry : asObject(entry).tool

  return typeof name === "string" ? name : null
}

/** The tools of a stored `tools` list, in order; entries of another shape are left out. */
export function agentTools(value: JsonValue | undefined): AgentTool[] {
  if (!Array.isArray(value)) return []

  return value.flatMap((entry, index) => {
    const name = nameOf(entry)

    return name === null ? [] : [{ index, name, bind: asObject(asObject(entry).bind) }]
  })
}

interface WithBindInput {
  value: JsonValue | undefined
  index: number
  bind: JsonObject
}

/**
 * `value` with the bound arguments of entry `index` replaced. A plain name becomes a mapping with
 * its first argument, and a mapping that has nothing but its tool left becomes the plain name.
 */
export function withBind({ value, index, bind }: WithBindInput): JsonValue[] {
  const entries = Array.isArray(value) ? value : []
  const entry = entries[index]
  const name = entry === undefined ? null : nameOf(entry)

  return name === null || entry === undefined
    ? [...entries]
    : entries.with(index, boundEntry({ entry, name, bind }))
}

interface BoundEntryInput {
  entry: JsonValue
  name: string
  bind: JsonObject
}

function boundEntry({ entry, name, bind }: BoundEntryInput): JsonValue {
  const { bind: _before, ...rest } = typeof entry === "string" ? { tool: name } : asObject(entry)

  if (Object.keys(bind).length > 0) return { ...rest, bind }

  return Object.keys(rest).length === 1 ? name : rest
}
