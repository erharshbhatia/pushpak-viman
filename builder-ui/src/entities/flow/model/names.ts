/**
 * Plain names for what the "try → test → go live" screens show (phase doc theme 7):
 * authors see step names, ending labels, workflow titles and status labels, never node ids,
 * outcome codes, `id@version` refs or enum values. Ids stay the stored value; these functions
 * only decide what is shown. Pure and engine-generic: no tenant or workflow words.
 */
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

import { specNode } from "./spec"

/** `TICKET_OPENED` → "Ticket opened"; `tell_ticket` → "Tell ticket"; `crm.check_x` → "Check x". */
export function humanize(code: string): string {
  const last = code.includes(".") ? code.slice(code.lastIndexOf(".") + 1) : code
  const words = last
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/[_\-\s]+/g, " ")
    .trim()
    .toLowerCase()

  return words ? words.charAt(0).toUpperCase() + words.slice(1) : code
}

/** The graph id of a ref (`restart_instance@3`, `restart_instance@draft:7` → `restart_instance`). */
export function refGraphId(ref: string): string {
  const at = ref.indexOf("@")

  return at < 0 ? ref : ref.slice(0, at)
}

/**
 * The name of a node as the author sees it: the node's own `title` when the graph keeps one,
 * else its id in words. The id of a frame path (`sub/node`) is its last part.
 */
export function nodeName(nodeId: string, node?: JsonValue): string {
  const title = asObject(node).title

  if (typeof title === "string" && title.trim()) return title.trim()

  const bare = nodeId.includes("/") ? nodeId.slice(nodeId.lastIndexOf("/") + 1) : nodeId

  return humanize(bare)
}

/** The name of `nodeId` in `spec` (its node's title when it has one). */
export function nodeNameIn(spec: JsonObject | null | undefined, nodeId: string): string {
  const bare = nodeId.includes("/") ? nodeId.slice(nodeId.lastIndexOf("/") + 1) : nodeId

  return nodeName(nodeId, spec ? specNode(spec, bare)?.stored : undefined)
}

/** How a workflow ended, in words: `TICKET_OPENED` → "Ticket opened". */
export function outcomeLabel(code: string | null | undefined): string {
  return code ? humanize(code) : "no outcome"
}

/** What the builder knows about a graph by id: its title (the graph list carries it). */
interface TitledGraph {
  graph_id: string
  title: string
}

/** A workflow's title for an id or a ref; its id in words when the list does not have it. */
export function graphTitle(graphs: readonly TitledGraph[], idOrRef: string): string {
  const id = refGraphId(idOrRef)
  const found = graphs.find((g) => g.graph_id === id)?.title.trim()

  return found || humanize(id)
}

/** A choice the API offers either as a bare value or as `{value, label}`. */
type Labelled = string | { value?: string; name?: string; code?: string; label?: string | null }

/** The stored value of a labelled choice. */
function valueOf(item: Labelled): string {
  return typeof item === "string" ? item : (item.value ?? item.name ?? item.code ?? "")
}

/** The label of a labelled choice (the value in words when the API gives no label). */
export function labelOf(item: Labelled): string {
  if (typeof item === "string") return humanize(item)

  return item.label?.trim() || humanize(valueOf(item))
}

/** A person's name for an actor; null for machine actors and the local default (`local`, `worker:…`). */
export function personName(actor: string | null | undefined): string | null {
  if (!actor) return null

  const a = actor.trim()

  if (!a || a === "local" || a === "unknown" || /^(worker|import|system|builder-ui)\b/.test(a))
    return null

  return a
}

/** `4 Oct, 21:22` in the viewer's locale. */
export function shortDate(iso: string): string {
  const date = new Date(iso)

  if (Number.isNaN(date.getTime())) return iso

  return date.toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  })
}
