/**
 * The key a wait names (V037). A wait after an action that starts updates must say
 * which request it waits for, because a retry loop makes several. The builder fills it by
 * default from the action's declared reference (`ctx.<saved name>.<reference>`) and shows it
 * in plain words; the author can pick another reference an earlier action returned. This
 * module only reads the document and the catalog. Pure.
 */
import { keyOfLink, updateLinks, upstreamOf, specNode } from "@/entities/flow"
import type { ToolOut } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject } from "@/shared/lib/json"

/** One reference a wait could name: the formula it is stored as, and where it comes from. */
export interface KeyChoice {
  /** `ctx.<slot>.<reference>`. */
  key: string
  /** The action that returns it. */
  act: string
  /** The result field, e.g. `reference_id`. */
  reference: string
}

interface KeyChoicesInput {
  spec: JsonObject
  tools: readonly ToolOut[]
  source: string
  nodeId: string | null
}

/** The references of `source` the actions before `nodeId` return, for the wait's picker. */
export function keyChoices({ spec, tools, source, nodeId }: KeyChoicesInput): KeyChoice[] {
  const before = nodeId ? upstreamOf(spec, nodeId) : new Set<string>()
  const out: KeyChoice[] = []

  for (const link of updateLinks(spec, tools)) {
    if (link.source !== source || (before.size > 0 && !before.has(link.nodeId))) continue

    const key = keyOfLink(link)

    if (key && !out.some((c) => c.key === key))
      out.push({ key, act: link.nodeId, reference: defined(link.reference, "link.reference") })
  }

  return out
}

interface DefaultKeyInput {
  spec: JsonObject
  tools: readonly ToolOut[]
  source: string
  nodeId: string | null
}

/** The default key of a wait on `source`: the first choice, or null when none can be derived. */
export function defaultKey({ spec, tools, source, nodeId }: DefaultKeyInput): KeyChoice | null {
  return keyChoices({ spec, tools, source, nodeId })[0] ?? null
}

interface WaitKeyFixForInput {
  spec: JsonObject
  tools: readonly ToolOut[]
  d: { code: string; message: string }
}

/** A V037 finding's node and the key that fixes it, or null when none can be derived. */
export function waitKeyFixFor({
  spec,
  tools,
  d,
}: WaitKeyFixForInput): { node: string; choice: KeyChoice } | null {
  if (d.code !== "V037") return null

  const m = /^node '([^']+)' waits for '([^']+)' updates/.exec(d.message)

  if (!m) return null

  const choice = defaultKey({
    spec,
    tools,
    source: defined(m[2], "m[2]"),
    nodeId: defined(m[1], "m[1]"),
  })

  return choice ? { node: defined(m[1], "m[1]"), choice } : null
}

interface WithWaitKeyInput {
  spec: JsonObject
  node: string
  key: string
}

export function withWaitKey({ spec, node, key }: WithWaitKeyInput): JsonObject {
  const stored = specNode(spec, node)?.stored ?? {}

  return { ...spec, nodes: { ...asObject(spec.nodes), [node]: { ...stored, key } } }
}
