/**
 * The actions an author can pick, in business words: each catalog tool shown by its `title` and
 * `description`, grouped by the system and
 * the business `group` it belongs to ("GPU Cloud · Operations" → "Open a support ticket"), searched by
 * those words. The operation code, write class and package never show. Pure; engine-generic
 * (the words are the catalog's).
 */
import { humanise } from "@/entities/flow"
import type { ToolOut } from "@/shared/api/builder/dto"
import type { JsonObject } from "@/shared/lib/json"

import type { InputSpec } from "../autofill/auto-inputs"

/** The parts of a catalog tool a tool choice reads. */
export interface ToolLike {
  name: string
  package: string
  op_class: string
  title?: string | null
  description?: string | null
  group?: string | null
}

/** A tool as the picker shows it: title, system, description and group. */
export interface ToolChoice {
  /** The tool's code (the stored value). */
  value: string
  title: string
  description: string
  /** "GPU Cloud · Operations". */
  group: string
  /** A built-in tool (listed after the connected systems' actions). */
  builtIn: boolean
}

/** The built-in tools' package. */
const BUILT_IN_PACKAGE = "engine"

/** A connector package as people name the system: `engine` → "Built-in", `acme` → "ACME". */
export function systemName(pkg: string): string {
  if (pkg === BUILT_IN_PACKAGE) return "Built-in"

  // A short one-word package is the system's acronym; a longer one reads as words.
  return /^[a-z]{2,5}$/.test(pkg) ? pkg.toUpperCase() : humanise(pkg)
}

/** A tool without a title, named from its operation: `crm.get_order_status` → "Get order status". */
function titleOf(tool: ToolLike): string {
  if (tool.title?.trim()) return tool.title.trim()

  const parts = tool.name.split(".")
  const op = parts.at(-1) ?? tool.name
  const subject = parts.length > 2 ? parts.at(-2) : undefined

  return humanise(subject && !op.includes("_") ? `${op}_${subject}` : op)
}

export function toolChoice(tool: ToolLike): ToolChoice {
  const area = tool.group?.trim()

  return {
    value: tool.name,
    title: titleOf(tool),
    description: tool.description?.trim() ?? "",
    group: area ? `${systemName(tool.package)} · ${area}` : systemName(tool.package),
    builtIn: tool.package === BUILT_IN_PACKAGE,
  }
}

/** The tools an access allows: reads for a lookup, writes for an action. */
export function toolsFor<T extends ToolLike>(access: "READ" | "WRITE", tools: readonly T[]): T[] {
  return tools.filter((t) => (access === "READ" ? t.op_class === "READ" : t.op_class !== "READ"))
}

interface BindableInputsInput {
  tool: Pick<ToolOut, "inputs" | "identity_inputs"> | undefined
  bind: JsonObject
}

/**
 * The arguments of an AGENT's tool that the workflow may fix. Only the identity inputs must be
 * fixed. A tool the catalog does not know shows what is already fixed, so nothing is hidden.
 */
export function bindableInputs({ tool, bind }: BindableInputsInput): InputSpec[] {
  if (!tool) return Object.keys(bind).map((name) => ({ name, type: "string", required: false }))

  const identity = new Set(tool.identity_inputs ?? [])

  return tool.inputs.map((input) => ({
    name: input.name,
    type: input.type,
    required: identity.has(input.name),
    title: input.title ?? null,
    description: input.description ?? null,
    enumLabels: input.enum_labels ?? null,
  }))
}

function words(text: string): string[] {
  return text
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean)
}

/**
 * The choices matching `query` (every word of it starts a word of the title, description or
 * group), grouped in order: the connected systems' groups by name, then the built-in ones; titles
 * alphabetically inside each.
 */
export function searchChoices(
  choices: readonly ToolChoice[],
  query: string,
): { group: string; choices: ToolChoice[] }[] {
  const wanted = words(query)
  const found = choices.filter((c) => {
    if (wanted.length === 0) return true

    const have = words(`${c.title} ${c.description} ${c.group}`)

    return wanted.every((w) => have.some((h) => h.startsWith(w)))
  })
  const groups = new Map<string, ToolChoice[]>()
  const sorted = found.toSorted(
    (a, b) =>
      Number(a.builtIn) - Number(b.builtIn) ||
      a.group.localeCompare(b.group) ||
      a.title.localeCompare(b.title),
  )

  for (const c of sorted) {
    const list = groups.get(c.group) ?? []

    if (!groups.has(c.group)) groups.set(c.group, list)

    list.push(c)
  }

  return [...groups.entries()].map(([group, list]) => ({ group, choices: list }))
}
