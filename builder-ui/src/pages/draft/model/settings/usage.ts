import { specNodes } from "@/entities/flow"
/**
 * Which nodes use a graph-level name, so the Advanced summaries can say where something comes
 * from and link to it on the canvas: the nodes that save a context slot, and the nodes
 * that name a policy or a prompt. Pure.
 */
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"

const startsSlot = (path: JsonValue | undefined, slot: string) =>
  typeof path === "string" && (path === `ctx.${slot}` || path.startsWith(`ctx.${slot}.`))

/** Nodes that write `ctx.<slot>`: a `save_as` (also inside FETCH calls) or a SET target. */
export function nodesSaving(spec: JsonObject, slot: string): string[] {
  const out: string[] = []

  for (const { id, stored: node } of specNodes(spec)) {
    const calls = Object.values(asObject(node.calls)).map((c) => asObject(c).save_as)
    const targets = Object.keys(asObject(node.set))

    if ([node.save_as, ...calls, ...targets].some((p) => startsSlot(p, slot))) out.push(id)
  }

  return out
}

/** DECIDE nodes using policy `name`. */
export function nodesUsingPolicy(spec: JsonObject, name: string): string[] {
  return specNodes(spec).flatMap(({ id, type, stored }) =>
    type === "DECIDE" && stored.policy === name ? [id] : [],
  )
}

/** EXTRACT and AGENT nodes using prompt `name`. */
export function nodesUsingPrompt(spec: JsonObject, name: string): string[] {
  return specNodes(spec).flatMap(({ id, type, stored: node }) => {
    const uses =
      (type === "EXTRACT" && node.prompt === name) || (type === "AGENT" && node.goal === name)

    return uses ? [id] : []
  })
}
