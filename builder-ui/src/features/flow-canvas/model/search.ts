/**
 * Step search on a canvas: the steps
 * whose name, message, buttons or story lines hold the words typed, in the document's order.
 * Matching ignores case and surrounding spaces. Pure; engine-generic.
 */

import { nodesOf, storyOfNode, storyDoc, type StoryVocabulary } from "@/entities/flow"
import type { JsonObject } from "@/shared/lib/json"

interface FindStepsInput {
  spec: JsonObject
  vocabulary: StoryVocabulary
  query: string
  names?: ReadonlyMap<string, string>
}

/** The ids of the steps `query` finds (none for a blank query). `names` adds the names drawn. */
export function findSteps({
  spec,
  vocabulary,
  query,
  names = new Map(),
}: FindStepsInput): string[] {
  const q = query.trim().toLowerCase()

  if (!q) return []

  const doc = storyDoc(spec, vocabulary)
  const out: string[] = []

  for (const [id, node] of nodesOf(spec)) {
    const words = `${storyOfNode({ node, doc, vocabulary }).searchText} \n ${(names.get(id) ?? "").toLowerCase()}`

    if (words.includes(q)) out.push(id)
  }

  return out
}

/** Where stepping starts: the current match, else just before the first (or at it, going back). */
function searchStart(current: number, step: 1 | -1): number {
  if (current >= 0) return current

  return step === 1 ? -1 : 0
}

interface StepMatchInput {
  count: number
  current: number
  step: 1 | -1
}

/** The match `step` places from `current` (wrapping both ways), or -1 when there is none. */
export function stepMatch({ count, current, step }: StepMatchInput): number {
  if (count === 0) return -1

  const from = searchStart(current, step)

  return (((from + step) % count) + count) % count
}

interface SearchCountInput {
  count: number
  current: number
}

/** What the search box says: "none", "3 found", "2 of 3". */
export function searchCount({ count, current }: SearchCountInput): string {
  if (count === 0) return "none"

  return current < 0 ? `${count} found` : `${current + 1} of ${count}`
}
