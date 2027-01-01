/**
 * The coverage path a suggested test walks: the matching computed path, or one read from its
 * generated edges.
 */
import type { CoveragePath, PathStep, Suggestion } from "@/shared/api/builder/dto"
import { asObject } from "@/shared/lib/json"

import { edgeRefFromId } from "./coverage"

/** The path `suggestion` walks: the computed one it names, else one built from its edges. */
export function suggestionPath(
  suggestion: Suggestion,
  paths: readonly CoveragePath[] = [],
): CoveragePath {
  const found = paths.find(
    (path) => path.id === suggestion.path_id && path.criterion === suggestion.criterion,
  )

  if (found) return found

  const edges = asObject(asObject(suggestion.scenario).generated).edges
  const steps: PathStep[] = (Array.isArray(edges) ? edges : []).flatMap((id) => {
    const edge = typeof id === "string" ? edgeRefFromId(id) : null

    return edge
      ? [
          {
            edge,
            driver: "GUARD",
            constraints: [],
            button: null,
            source: null,
            duration: null,
            tool: null,
          },
        ]
      : []
  })

  return {
    id: suggestion.path_id,
    criterion: suggestion.criterion,
    steps,
    nodes: [...new Set(steps.flatMap((step) => [step.edge.source, step.edge.target]))],
    intent: null,
    outcome: null,
  }
}
