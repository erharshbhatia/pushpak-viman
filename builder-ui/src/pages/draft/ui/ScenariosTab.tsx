/**
 * Draft editor, Tests tab: the tests first (header, actions, the list, the last run),
 * then what helps to write them, each in a section that opens on demand with what it holds in
 * its header: coverage, suggested tests, test customers.
 */
import type { ReactNode } from "react"
import { useSearchParams } from "react-router-dom"

import { coverageView } from "@/entities/flow"
import { useLatestCheckId } from "@/features/check-run"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import { useCoverage, useFixtures, useSuggestions } from "@/shared/api/builder/queries"

import { useDraftContext } from "../model/context"
import { useDraftPart } from "../model/settings/draft-save"
import { CoverageSummary } from "./tests/CoverageBar"
import { ScenariosEditor } from "./tests/ScenariosEditor"
import { Section } from "./tests/Section"
import { SuggestedTests } from "./tests/SuggestedTests"
import { TestCustomers } from "./tests/TestCustomers"

interface HasRunInput {
  found: boolean
  read: boolean
}

/** Whether these changes have a test run: yes, no, or not known yet (still reading). */
function hasRun({ found, read }: HasRunInput): boolean | undefined {
  if (found) return true

  return read ? false : undefined
}

/** The coverage section's header line: a bar and the share covered, or why there is none. */
function coverageMeta(
  view: Pick<ReturnType<typeof coverageView>, "label" | "percent"> | null,
  failed: boolean,
): ReactNode {
  if (view)
    return (
      <>
        <span
          aria-hidden="true"
          className="flex h-1.5 w-24 shrink-0 overflow-hidden rounded-full bg-subtle"
        >
          <span className="rounded-full bg-primary" style={{ width: `${view.percent}%` }} />
        </span>
        {view.label} ({view.percent}%)
      </>
    )

  return failed ? "could not be read" : "reading…"
}

/** The draft editor's Tests tab: the tests, then coverage, suggested tests and test customers. */
export default function ScenariosTab() {
  const { graphId, draft } = useDraftContext()
  const spec = useDraftPart({ graphId, draft, part: "spec" }).value
  const [params] = useSearchParams()
  const coverage = useCoverage(graphId, draft.draft.revision)
  const suggestions = useSuggestions({ graphId, status: undefined, revision: draft.draft.revision })
  const customers = useFixtures()
  const lastRun = useLatestCheckId({ graphId, draft })
  const ran = hasRun({ found: Boolean(lastRun.data), read: lastRun.isSuccess })
  const request = params.has("customerMode")
    ? {
        fixture:
          params.get("customerMode") === "edit" ? (params.get("customer") ?? undefined) : undefined,
        initial: {
          id: params.get("customerId") ?? "",
          base: params.get("customerBase") ?? null,
          covers: [params.get("customerCovers") ?? graphId],
        },
        note: params.get("customerNote") ?? undefined,
      }
    : undefined
  const view = coverage.data ? coverageView(coverage.data, ran) : null
  const suggested = suggestions.data?.length ?? 0
  const stored = customers.data?.length

  return (
    <div className="scenarios-tab legacy-kit absolute inset-0 overflow-auto font-sans text-sm leading-sm text-text [--wb-font-family:var(--font-sans)]">
      <div className="flex max-w-[1120px] flex-col gap-4 px-7 pt-5 pb-10">
        <ScenariosEditor graphId={graphId} draft={draft} />
        <Section
          id="tests-coverage"
          title="Coverage"
          help={
            <HelpLink
              to={helpRef.topic({ topic: TOPICS.scenarios, anchor: "coverage" })}
              label="coverage"
            />
          }
          meta={coverageMeta(view, coverage.isError)}
        >
          {coverage.isError && <p className="settings-error">Could not read coverage.</p>}
          {coverage.data && (
            <CoverageSummary
              coverage={coverage.data}
              graphId={graphId}
              spec={spec}
              ran={ran}
              embedded
            />
          )}
        </Section>
        <Section
          id="tests-suggested"
          title="Suggested tests"
          help={
            <HelpLink
              to={helpRef.topic({ topic: TOPICS.scenarios, anchor: "suggestions" })}
              label="suggested tests"
            />
          }
          meta={
            suggested
              ? `${suggested} to review`
              : "generate tests that cover the ways not covered yet"
          }
        >
          <SuggestedTests graphId={graphId} draft={draft} embedded />
        </Section>
        <div
          ref={(element) => {
            if (element && request) element.scrollIntoView({ block: "start" })
          }}
        >
          <Section
            id="tests-customers"
            title="Test customers"
            help={
              <HelpLink
                to={helpRef.topic({ topic: TOPICS.scenarios, anchor: "customers" })}
                label="test customers"
              />
            }
            meta={
              stored === undefined ? undefined : `${stored} of your own, plus the built-in ones`
            }
            defaultOpen={request !== undefined}
          >
            <TestCustomers
              key={request ? params.toString() : "customers"}
              request={request}
              embedded
            />
          </Section>
        </div>
      </div>
    </div>
  )
}
