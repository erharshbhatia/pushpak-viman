/**
 * One test of a published version, read-only: its result in the last run and, when it did not
 * pass, why (the run's own row: what was expected and the conversation with the failing step
 * highlighted); its script in plain words, its final checks and the whole test as JSON. "Edit
 * this test" opens it in the draft, or says when the draft does not hold it.
 */
import { PencilSimpleIcon } from "@phosphor-icons/react"

import { OneTestResult, type ReportContext, type ScenarioResult } from "@/features/check-run"
import { textKeys } from "@/shared/lib/text-keys"
import { Badge } from "@/shared/ui/badge"
import { Button } from "@/shared/ui/button"

import type { DraftReach } from "../../model/draft-reach"
import { outcomeOf } from "../../model/outcome"
import type { ReadTest } from "../../model/read-test"
import { OUTCOME_LOOK } from "./outcome-look"

const card = "flex flex-col gap-2 rounded-lg border border-border bg-surface p-4"
const cardTitle = "m-0 text-sm leading-sm font-semibold text-text"

interface TestViewProps {
  id: string
  /** Where this test sits in the version's list: "Test 3 of 10". */
  position: { n: number; of: number }
  test: ReadTest
  result: ScenarioResult | undefined
  /** The version's tests and how the report names and links steps. */
  context: ReportContext
  /** The draft, null when there is none; undefined while it loads or when it could not be read. */
  reach: DraftReach | null | undefined
  version: number
  opening: boolean
  onEdit: () => void
}

export function TestView({
  id,
  position,
  test,
  result,
  context,
  reach,
  version,
  opening,
  onEdit,
}: TestViewProps) {
  const look = OUTCOME_LOOK[outcomeOf(result?.status)]
  const notInDraft = reach ? !reach.testIds.has(id) : false
  const otherBase = reach && reach.baseVersion !== null && reach.baseVersion !== version

  return (
    <article className="flex flex-col gap-4" data-testid="version-test-detail" data-detail-id={id}>
      <header className="flex items-start gap-4">
        <div className="flex min-w-0 flex-1 flex-col gap-1.5">
          <p
            className="m-0 text-xs leading-xs font-medium text-text-tertiary"
            data-testid="version-test-position"
          >
            Test {position.n} of {position.of}
          </p>
          <h2
            className="m-0 line-clamp-2 text-lg leading-lg font-semibold text-text"
            title={test.title || id}
          >
            {test.title || id}
          </h2>
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={look.tone}>{look.label}</Badge>
            <Badge variant="outline">Simulated systems</Badge>
          </div>
        </div>
        <Button
          variant="outline"
          className="shrink-0"
          data-testid="version-edit-test"
          disabled={reach === undefined || opening}
          onClick={onEdit}
        >
          <PencilSimpleIcon aria-hidden="true" />
          {notInDraft ? "Open your changes" : "Edit this test"}
        </Button>
      </header>

      {notInDraft ? (
        <p
          className="m-0 text-sm leading-sm text-text-secondary"
          data-testid="version-test-not-in-draft"
        >
          This test is not in your changes
          {otherBase ? `, which started from version ${reach.baseVersion}` : ""}. Add it there
          again; its JSON is below to copy.
        </p>
      ) : null}
      {!notInDraft && otherBase ? (
        <p
          className="m-0 text-sm leading-sm text-text-secondary"
          data-testid="version-test-other-base"
        >
          Your changes started from version {reach.baseVersion}, so this test may differ there.
        </p>
      ) : null}

      {result && result.status !== "PASSED" ? (
        <section className="flex flex-col gap-2" data-testid="version-test-why">
          <h3 className={cardTitle}>Why it did not pass</h3>
          <OneTestResult result={result} context={context} />
        </section>
      ) : null}

      <section className={card}>
        <h3 className={cardTitle}>
          Steps <span className="font-normal text-text-tertiary">({test.lines.length})</span>
        </h3>
        {test.lines.length === 0 ? (
          <p className="m-0 text-sm leading-sm text-text-tertiary">No steps.</p>
        ) : (
          <ol className="m-0 flex list-none flex-col gap-1.5 p-0" data-testid="version-test-script">
            {test.lines.map((line) => (
              <li
                key={line.n}
                className="grid grid-cols-[28px_140px_minmax(0,1fr)] gap-2 text-sm leading-sm"
              >
                <span className="text-text-tertiary">{line.n}</span>
                <span className="font-medium text-text-secondary">{line.label}</span>
                <span className="text-text">{line.words}</span>
              </li>
            ))}
          </ol>
        )}
      </section>

      <section className={card}>
        <h3 className={cardTitle}>Final checks</h3>
        {test.checks.length === 0 ? (
          <p className="m-0 text-sm leading-sm text-text-tertiary">No final checks.</p>
        ) : (
          <ul className="m-0 flex flex-col gap-1 pl-5 text-sm leading-sm text-text">
            {textKeys(test.checks, (c) => c).map(([key, words]) => (
              <li key={key}>{words}</li>
            ))}
          </ul>
        )}
      </section>

      <details className={card}>
        <summary className="cursor-pointer text-sm leading-sm font-semibold text-text">
          As JSON
        </summary>
        <pre className="mt-3 max-h-[420px] overflow-auto rounded-md bg-gray-25 p-3 font-mono text-xs leading-[18px] text-text">
          {test.json}
        </pre>
      </details>
    </article>
  )
}
