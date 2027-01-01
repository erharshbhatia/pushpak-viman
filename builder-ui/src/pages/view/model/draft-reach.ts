/**
 * Where "Add a test" and "Edit this test" lead from a published version: the workflow's draft,
 * which may not exist yet, may have started from another version, and may not hold the test.
 * Pure.
 */
import { scenarioId } from "@/entities/scenario"
import type { DraftWithEtag } from "@/shared/api/builder/dto"

/** The workflow's draft as the version's Tests page needs it. */
export interface DraftReach {
  /** The version the draft started from, or null for a new workflow's draft. */
  baseVersion: number | null
  /** The ids of the draft's tests. */
  testIds: ReadonlySet<string>
}

export function draftReach(draft: DraftWithEtag | null): DraftReach | null {
  if (!draft) return null

  const { base_version: baseVersion, scenarios } = draft.draft

  return {
    baseVersion: baseVersion ?? null,
    testIds: new Set(scenarios.map((scenario, index) => scenarioId(scenario, index))),
  }
}

interface ReachWordsInput {
  reach: DraftReach | null
  version: number
  retired: boolean
}

/** What opening the draft does, in one sentence, for the Add a test button and the page note. */
export function reachWords({ reach, version, retired }: ReachWordsInput): string {
  if (!reach)
    return `There are no changes in progress: this starts them from ${retired ? "retired " : ""}version ${version} and opens their Tests tab.`

  return reach.baseVersion === null || reach.baseVersion === version
    ? "Opens the Tests tab of your changes in progress."
    : `Opens the Tests tab of your changes in progress, which started from version ${reach.baseVersion}.`
}
