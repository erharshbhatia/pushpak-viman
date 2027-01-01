/** The tools a node calls, their refusal reasons, and the exits a node can still add. Pure. */
import { canTimeOut } from "@/entities/flow"
import type { ToolOut } from "@/shared/api/builder/dto"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { refusalReasons, type Reason } from "./reasons"

const SKIP = "skip"

interface ToolsOfInput {
  type: string
  config: JsonObject
  tools: readonly ToolOut[]
}

/** The tools a node calls: a lookup's calls, an action's tool. */
export function toolsOf({ type, config, tools }: ToolsOfInput): ToolOut[] {
  const out: ToolOut[] = []

  for (const n of toolNamesOf(type, config)) {
    if (typeof n !== "string" || n === "") continue

    const tool = tools.find((t) => t.name === n)

    if (tool !== undefined) out.push(tool)
  }

  return out
}

/** The tool names a node's config holds: each call's tool for a lookup, the tool for an action. */
function toolNamesOf(type: string, config: JsonObject): (JsonValue | undefined)[] {
  if (type === "FETCH") return Object.values(asObject(config.calls)).map((c) => asObject(c).tool)

  return type === "ACT" ? [config.tool] : []
}

/** The refusal reasons of several tools, each code once, in the order they are declared. */
export function reasonsOf(tools: readonly ToolOut[]): Reason[] {
  const seen = new Set<string>()
  const out: Reason[] = []

  for (const tool of tools) {
    for (const reason of refusalReasons(tool)) {
      if (seen.has(reason.code)) continue

      seen.add(reason.code)
      out.push(reason)
    }
  }

  return out
}

interface AddableLabelsInput {
  type: string
  common: ReadonlySet<string>
  used: ReadonlySet<string>
  main: readonly string[]
}

/** The exits "+ another way out" offers: the kind's common ones not in use, "time runs out" only where it can. */
export function addableLabels({ type, common, used, main }: AddableLabelsInput): string[] {
  return [...common].filter(
    (l) => l !== SKIP && !used.has(l) && !main.includes(l) && (l !== "timeout" || canTimeOut(type)),
  )
}
