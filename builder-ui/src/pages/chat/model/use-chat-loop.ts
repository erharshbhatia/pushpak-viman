/**
 * The test chat's loop: one hook that reads the newest traversal and any failure
 * (`chat-status.ts`), records the run for the canvas, and names the places it reports.
 */
import { useEffect } from "react"

import {
  useToolsByName,
  recordReport,
  graphTitleFor as graphTitle,
  nodeName,
  storyNodeNameIn as nodeNameIn,
  useNodeVocabulary,
  specNode,
} from "@/entities/flow"
import type { GraphOverview, PreviewSession, PreviewTraversal } from "@/shared/api/builder/dto"
import type { JsonObject } from "@/shared/lib/json"

import type { ChatMessage } from "../api/chat"
import { useChatTraversal } from "../api/preview-queries"
import { refusalOf, type Refusal } from "./business-refusal"
import { chatState, failureOf, latestTraversalId, namedReason, type ChatState } from "./chat-status"
import { canvasPath, worldRefLink } from "./graph-links"

/** What a test chat is doing now, with the run it read and how to name and link its steps. */
export interface ChatLoop {
  state: ChatState
  report: PreviewTraversal | null
  /** The business refusal that decided how it ended, or null. */
  refusal: Refusal | null
  /** A node's name and, for a node inside a subgraph, that subgraph's title. */
  where: (graph: string | null, nodeId: string) => { name: string; inside: string | null }
  /** The canvas page of a node (focused), or null when its graph has no page. */
  linkOf: (graph: string | null, nodeId: string) => string | null
}

interface UseChatLoopInput {
  previewId: string
  session: PreviewSession | null
  messages: readonly ChatMessage[]
  spec: JsonObject | null
  graphs: readonly GraphOverview[]
}

interface SourceOfInput {
  graph: string
  nodeId: string
}

/** Reads a test chat's loop from its newest traversal; mount it once per chat (`ChatLoopProvider`). */
export function useChatLoop({
  previewId,
  session,
  messages,
  spec,
  graphs,
}: UseChatLoopInput): ChatLoop {
  const vocabulary = useNodeVocabulary()
  const traversalId = latestTraversalId(messages)
  const report = useChatTraversal({ previewId, traversalId, seen: messages.length }).data ?? null

  // The canvas's "Show a path → The last test chat" reads the run's visits.
  useEffect(() => {
    if (session && report)
      recordReport({ target: session.target, installedAs: session.target.installed_as, report })
  }, [session, report])
  const tools = useToolsByName()

  const root = session?.installed_as ?? null
  const isRoot = (graph: string | null) =>
    graph === null || graph === root || graph === session?.world.harness
  const sourceOf = ({ graph, nodeId }: SourceOfInput) => {
    if (!isRoot(graph) || !spec) return null

    return specNode(spec, nodeId)?.source ?? null
  }
  const found = chatState({ report, failure: failureOf(session, report), sourceOf })
  // Details by their names and "step", never a slot or "node".
  const state =
    found.kind === "failed" && found.reason
      ? { ...found, reason: namedReason(found.reason, spec) }
      : found

  return {
    state,
    report,
    refusal: refusalOf(report, tools),
    where: (graph, nodeId) =>
      isRoot(graph) || graph === null
        ? { name: nodeNameIn({ spec, id: nodeId, vocabulary }), inside: null }
        : { name: nodeName(nodeId), inside: graphTitle(graphs, graph) },
    linkOf: (graph, nodeId) => {
      const link = worldRefLink(graph ?? root ?? "", session)

      return link ? canvasPath(link, nodeId) : null
    },
  }
}
