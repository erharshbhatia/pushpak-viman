/**
 * Status updates wired by the system. A connector write declares the updates
 * it starts (`ToolOut.callbacks`: `{source, reference, title}`); an ACT without `correlate`
 * registers them by itself after it succeeds, and a WAIT_EVENT needs no key (the engine answers
 * it with the update whose key the action registered). An explicit `correlate` still wins.
 *
 * This module only reads the document and the catalog: which action links which source, what a
 * wait on a node should wait for (the source linked by an action before it), and, for a test
 * script, the `$<saved>.<reference>` value that names the record an update is about. Pure.
 */
import type { CallbackOut, ToolOut } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import { asObject, type JsonObject } from "@/shared/lib/json"

import { specNodes, targetsOf } from "./spec"

/** What one action links: a source whose updates reach this flow. */
export interface UpdateLink {
  /** The ACT node. */
  nodeId: string
  /** The event (correlation) source. */
  source: string
  /** The result field the updates carry (`ticket_id`), or null when an explicit key is another expression. */
  reference: string | null
  /** The slot the action saves its result into (`ctx.<slot>`), or null. */
  slot: string | null
  /** The source's plain name from the catalog, when declared. */
  title: string | null
  /** True when the graph says it (`correlate`), false when the tool declares it. */
  explicit: boolean
}

const FIELD_PATH = /^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$/

/** The status updates a tool declares (none for a read or an unknown tool). */
export function callbacksOf(tool: ToolOut | undefined | null): CallbackOut[] {
  return tool?.callbacks ?? []
}

/**
 * What a wait on this link's updates names as its key by default (V037): the
 * reference the action returned, `ctx.<saved name>.<reference>`; null when none can be derived.
 */
export function keyOfLink(link: UpdateLink): string | null {
  return link.slot && link.reference ? `ctx.${link.slot}.${link.reference}` : null
}

function slotOf(path: unknown): string | null {
  return typeof path === "string"
    ? (/^ctx\.([a-z_][a-zA-Z0-9_]*)$/.exec(path.trim())?.[1] ?? null)
    : null
}

interface LinksOfActInput {
  nodeId: string
  node: JsonObject
  tools: readonly ToolOut[]
}

/** The sources one ACT links: its explicit `correlate`, else its tool's declared updates. */
export function linksOfAct({ nodeId, node, tools }: LinksOfActInput): UpdateLink[] {
  if (node.type !== "ACT") return []

  const slot = slotOf(node.save_as)

  // Any `correlate` object is explicit to the engine, even one whose source is still empty.
  if (
    node.correlate !== null &&
    typeof node.correlate === "object" &&
    !Array.isArray(node.correlate)
  ) {
    const correlate = asObject(node.correlate)

    if (typeof correlate.source !== "string" || correlate.source === "") return []

    const key = typeof correlate.key === "string" ? correlate.key.trim() : ""
    const field = key.startsWith("result.") ? key.slice("result.".length) : ""
    const reference = FIELD_PATH.test(field) ? field : null

    return [{ nodeId, source: correlate.source, reference, slot, title: null, explicit: true }]
  }

  const tool = tools.find((t) => t.name === node.tool)

  return callbacksOf(tool).map((c) => ({
    nodeId,
    source: c.source,
    reference: c.reference,
    slot,
    title: c.title ?? null,
    explicit: false,
  }))
}

/** Every link in the document, in node order. */
export function updateLinks(spec: JsonObject, tools: readonly ToolOut[]): UpdateLink[] {
  return specNodes(spec).flatMap(({ id, stored }) =>
    linksOfAct({ nodeId: id, node: stored, tools }),
  )
}

/** The nodes with a path to `nodeId` (not `nodeId` itself unless it is on a loop). */
export function upstreamOf(spec: JsonObject, nodeId: string): Set<string> {
  const incoming = new Map<string, string[]>()

  for (const { id, exits } of specNodes(spec))
    for (const { target } of exits)
      for (const to of targetsOf(target)) incoming.set(to, [...(incoming.get(to) ?? []), id])

  const seen = new Set<string>()
  const queue = [...(incoming.get(nodeId) ?? [])]

  while (queue.length > 0) {
    const id = defined(queue.shift(), "queue.shift()")

    if (seen.has(id)) continue

    seen.add(id)
    queue.push(...(incoming.get(id) ?? []))
  }

  return seen
}

interface LinkForWaitInput {
  spec: JsonObject
  tools: readonly ToolOut[]
  nodeId: string | null
}

/**
 * The link a wait on `nodeId` waits for: the one source linked by the actions before it, else
 * (a wait nothing leads to yet) the one source linked anywhere in the document. Null when none,
 * or when several sources fit (the author picks).
 */
export function linkForWait({ spec, tools, nodeId }: LinkForWaitInput): UpdateLink | null {
  const all = updateLinks(spec, tools)
  const before = nodeId ? upstreamOf(spec, nodeId) : new Set<string>()
  const pool = before.size === 0 ? all : all.filter((l) => before.has(l.nodeId))
  const sources = new Set(pool.map((l) => l.source))

  return sources.size === 1 ? defined(pool[0], "pool[0]") : null
}

interface LinkOfSourceInput {
  spec: JsonObject
  tools: readonly ToolOut[]
  source: string
  nodeId?: string | null
}

/** The link of `source`: the action before `nodeId` (any, while nothing leads to it), or null. */
export function linkOfSource({
  spec,
  tools,
  source,
  nodeId = null,
}: LinkOfSourceInput): UpdateLink | null {
  const all = updateLinks(spec, tools).filter((l) => l.source === source)
  const before = nodeId ? upstreamOf(spec, nodeId) : new Set<string>()

  // A node nothing leads to yet (just added) takes any; otherwise only an action before it.
  if (before.size === 0) return all[0] ?? null

  return all.find((l) => before.has(l.nodeId)) ?? null
}

interface EventKeyRefInput {
  spec: JsonObject
  tools: readonly ToolOut[]
  source: string
}

/**
 * The `$<slot>.<reference>` a test script's update names its record by (`$ticket.ticket_id`):
 * from a wait's explicit `key` (`ctx.<path>`) when it has one, else from the action that links
 * `source`. Null when neither says.
 */
export function eventKeyRef({ spec, tools, source }: EventKeyRefInput): string | null {
  for (const node of specNodes(spec)) {
    const key = node.stored.key

    if (node.type !== "WAIT_EVENT" || node.source !== source || typeof key !== "string") continue

    const match = /^ctx\.([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)$/.exec(key.trim())

    if (match) return `$${match[1]}`
  }

  const link = updateLinks(spec, tools).find((l) => l.source === source && l.slot && l.reference)

  return link
    ? `$${defined(link.slot, "link.slot")}.${defined(link.reference, "link.reference")}`
    : null
}
