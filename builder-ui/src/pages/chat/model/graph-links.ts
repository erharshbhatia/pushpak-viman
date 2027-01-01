/**
 * The graphs around a preview: the callers that pin a subgraph version (the "via caller" choices),
 * and the canvas link of a `target_ref` (`id@3`, `id@draft:7`) and a node.
 */
import { parseTargetRef, type GraphRefLink, subgraphUses, hasNode } from "@/entities/flow"
import type { PreviewSession } from "@/shared/api/builder/dto"
import { routes } from "@/shared/config/routes"
import type { JsonObject } from "@/shared/lib/json"

/** A stored graph version and its spec. */
export interface StoredVersion {
  graphId: string
  version: number
  spec: JsonObject
}

/** `id@v` of every stored root version whose SUBGRAPH nodes pin `ref` (`sub@2`), sorted. */
export function callersPinning(roots: readonly StoredVersion[], ref: string): string[] {
  return roots
    .flatMap((root) =>
      subgraphUses(root.spec).some((use) => use.ref === ref)
        ? [`${root.graphId}@${root.version}`]
        : [],
    )
    .toSorted()
}

/** The canvas page of a graph ref, focused on `nodeId` when given (`?focus=`). */
export function canvasPath(link: GraphRefLink, nodeId?: string | null): string {
  const base =
    link.kind === "version"
      ? routes.version(link.graphId, link.version)
      : routes.draft(link.graphId)

  return nodeId ? `${base}?focus=${encodeURIComponent(nodeId)}` : base
}

/**
 * The stored graph a world graph ref stands for. A draft target is installed in the world under
 * another version (`installed_as`), which is not a stored row: it links to the draft. The
 * harness root (`preview_harness@1`) is world-only and has no page.
 */
export function worldRefLink(ref: string, session: PreviewSession | null): GraphRefLink | null {
  if (session && session.target.kind === "draft" && ref === session.installed_as)
    return {
      kind: "draft",
      graphId: session.target.graph_id,
      revision: session.target.revision ?? 0,
    }

  if (session?.world.harness && ref === session.world.harness) return null

  return parseTargetRef(ref)
}

interface NodeHomeInput {
  home: GraphRefLink
  homeSpec: JsonObject
  nodeId: string
  pinned: readonly StoredVersion[]
}

/**
 * The graph that holds `nodeId`: `home` when its spec has the node, else the first subgraph it
 * pins (from `pinned`, the loaded subgraph versions) that does. A preview reply's `target_ref`
 * names the root graph, while its `node_id` may ask from inside a subgraph frame.
 */
export function nodeHome({ home, homeSpec, nodeId, pinned }: NodeHomeInput): GraphRefLink {
  if (hasNode(homeSpec, nodeId)) return home

  const found = pinned.find((v) => hasNode(v.spec, nodeId))

  return found ? { kind: "version", graphId: found.graphId, version: found.version } : home
}
