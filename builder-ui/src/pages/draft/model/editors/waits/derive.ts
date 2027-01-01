/**
 * Status updates wired by the system. The connector says which updates an action starts
 * (`ToolOut.callbacks`); the engine
 * links them when the action has no `correlate` and answers a wait with no key. So the panels
 * write no key:
 *
 * - an action whose tool declares updates shows "… are linked automatically"; an explicit
 *   `correlate` (Advanced) still wins;
 * - a wait picks its source from the action before it that links one, and has no key field;
 * - the update's type is the source's `payload_type`, else found in the type catalog
 *   by the payload's class name.
 *
 * Which action links what is read in `entities/flow/model/status-updates.ts`. Generic. Pure.
 */
import { linkForWait, linkOfSource, type UpdateLink } from "@/entities/flow"
import type { EventSourceOut, ToolOut } from "@/shared/api/builder/dto"
import { defined } from "@/shared/lib/defined"
import type { JsonObject } from "@/shared/lib/json"

/** The action a wait follows and the source of the updates it waits for. */
export interface WaitLink {
  /** The event source the wait listens to. */
  source: string
  /** The action that starts the updates. */
  act: string
  /** The source's plain name, when the catalog has one. */
  title: string | null
}

/** The authoritative event source a correlation source's updates arrive on. */
function eventSourceOf(
  sources: readonly EventSourceOut[],
  correlation: string,
): EventSourceOut | undefined {
  const authoritative = sources.filter((s) => s.kind === "AUTHORITATIVE")

  return (
    authoritative.find((s) => s.name === correlation) ??
    authoritative.find((s) => s.correlation_source === correlation)
  )
}

function asWait(link: UpdateLink | null, sources: readonly EventSourceOut[]): WaitLink | null {
  if (!link) return null

  const source = eventSourceOf(sources, link.source)

  if (!source) return null

  return { source: source.name, act: link.nodeId, title: source.title ?? link.title ?? null }
}

interface DeriveWaitInput {
  spec: JsonObject
  tools: readonly ToolOut[]
  sources: readonly EventSourceOut[]
  nodeId: string | null
  source?: string | null
}

/**
 * What a wait on `nodeId` waits for: with `source` set, the action before it that links that
 * source (null when none does); without, the one source the actions before it link.
 */
export function deriveWait({
  spec,
  tools,
  sources,
  nodeId,
  source = null,
}: DeriveWaitInput): WaitLink | null {
  if (!source) return asWait(linkForWait({ spec, tools, nodeId }), sources)

  const chosen = sources.find((s) => s.name === source)
  const correlation = chosen?.correlation_source ?? source

  return asWait(linkOfSource({ spec, tools, source: correlation, nodeId }), sources)
}

/** The plain name of a correlation source (the catalog's title, else null). */
export function sourceTitle(
  sources: readonly EventSourceOut[],
  correlation: string,
): string | null {
  return eventSourceOf(sources, correlation)?.title ?? null
}

/** The named type of an event source's payload: the catalog's `payload_type`, else by class name. */
export function payloadType(
  source: EventSourceOut | undefined,
  types: readonly { name: string }[],
): string | null {
  if (!source) return null

  if (source.payload_type) return source.payload_type

  const cls = source.payload_model?.split(":").pop()?.split(".").pop()

  if (!cls) return null

  const matches = types.filter((t) => t.name === cls || t.name.endsWith(`.${cls}`))

  return matches.length === 1 ? defined(matches[0], "matches[0]").name : null
}

/** Early-signal sources that belong with `source` (same correlation), for the hint picker. */
export function hintsFor(sources: readonly EventSourceOut[], source: string): string[] {
  const chosen = sources.find((s) => s.name === source)

  if (!chosen) return []

  return sources.flatMap((s) =>
    s.kind === "HINT" && s.correlation_source === chosen.correlation_source ? [s.name] : [],
  )
}
