/**
 * The Scenarios tab body ("Tests"): edit the draft's tests with forms (inside
 * the draft editor, the session's working copy; saved through the draft save), validate
 * them (`POST /validate/scenarios`), run them on the draft as saved (`POST /drafts/{id}/checks`;
 * "Run tests" saves first), and follow the run (`GET /checks/{id}`) to its plain report, with a
 * hint and a Cancel when no worker picks it up. The forms pick from the scenario world
 * (world.ts). A test saved from a test chat (`?test=<id>`) opens highlighted, ready to run.
 */
import { MagnifyingGlassIcon, PlayIcon } from "@phosphor-icons/react"
import { useEffect, useMemo, useState } from "react"
import { useSearchParams } from "react-router-dom"

import { authorChannels, textOf, Diagnostics } from "@/entities/flow"
import {
  isGenerated,
  newScenario,
  removeAt,
  replaceAt,
  scenarioId,
  scenarioIndexOf,
} from "@/entities/scenario"
import {
  card,
  hint,
  isCurrent,
  isTerminal,
  note,
  useFollowedCheck,
  usePreviousCheck,
  useRequestCheck,
  useValidateScenarios,
} from "@/features/check-run"
import { CheckRunView } from "@/features/check-run"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import { scenarioSummary } from "@/features/test-reading"
import type { Diagnostic, DraftWithEtag, FieldCheck } from "@/shared/api/builder/dto"
import { isApiError } from "@/shared/api/builder/errors"
import { routes } from "@/shared/config/routes"
import { useRowKeys } from "@/shared/hooks/use-row-keys"
import { cn } from "@/shared/lib/cn"
import { defined } from "@/shared/lib/defined"
import { downloadText } from "@/shared/lib/download"
import { asObject, canonical } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { ErrorAlert } from "@/shared/ui/error-details"
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/shared/ui/input-group"
import { ToggleGroup, ToggleGroupItem } from "@/shared/ui/toggle-group"

import { useDraftPart, useDraftPatchSave, useReloadDraft } from "../../model/settings/draft-save"
import { jsonFallbacks } from "../../model/tests/forms"
import {
  duplicateAt,
  entryParam,
  filterTests,
  moveTest,
  resultCounts,
  resultsById,
  testsYaml,
  type TestFilter,
  type TestResult,
} from "../../model/tests/test-list"
import { useDiagnosisHost } from "../../model/tests/use-diagnosis-host"
import { ScenarioWorldProvider, useScenarioWorld } from "../../model/tests/world"
import { DiagnosisFeedback } from "./DiagnosisFeedback"
import { ImportTests } from "./ImportTests"
import { ScenarioEditor } from "./ScenarioEditor"
import { ScenarioSlot } from "./ScenarioSlot"
import { Section } from "./Section"

import "@/pages/draft/ui/words/plain.css"
import "@/shared/ui/scenarios.css"
import { Stat } from "./Stat"
import { SubgraphNote } from "./SubgraphNote"

/** The draft's tests: edit, check and run them, and read the last run. */
export function ScenariosEditor({ graphId, draft }: { graphId: string; draft: DraftWithEtag }) {
  // Kept above the form: a save starts a new form (keyed by revision), the note stays.
  const [deleted, setDeleted] = useState<string | null>(null)

  return (
    <ScenariosForm
      key={draft.draft.revision}
      graphId={graphId}
      draft={draft}
      deleted={deleted}
      setDeleted={setDeleted}
    />
  )
}

// One empty list for every test without diagnostics.
const NO_DIAGNOSTICS: readonly Diagnostic[] = []

function ScenariosForm({
  graphId,
  draft,
  deleted,
  setDeleted,
}: {
  graphId: string
  draft: DraftWithEtag
  /** The test just deleted (saved), for the note. */
  deleted: string | null
  setDeleted: (name: string | null) => void
}) {
  const loaded = draft.draft.scenarios
  const {
    value: scenarios,
    set: setScenarios,
    draftDirty,
  } = useDraftPart({ graphId, draft, part: "scenarios" })
  const [validation, setValidation] = useState<FieldCheck | null>(null)
  const dirty = canonical(scenarios) !== canonical(loaded)
  const save = useDraftPatchSave(graphId, draft)
  const reload = useReloadDraft(graphId)
  const validate = useValidateScenarios()
  const request = useRequestCheck(graphId, draft)
  // Cancel stops polling a check nobody picks up; a new request follows again.
  const [paused, setPaused] = useState(false)
  const followed = useFollowedCheck({ graphId, draft, paused })
  // The working copy: nodes added on the canvas and not saved yet can be picked too.
  const spec = useDraftPart({ graphId, draft, part: "spec" }).value
  const world = useScenarioWorld({ graphId, kind: draft.draft.kind, spec })
  // Stable card keys: a card's local state (JSON text, typed drafts) follows its scenario.
  const cards = useRowKeys(scenarios.length)
  // Deleting a test asks first and is saved at once.
  const [deleting, setDeleting] = useState<number | null>(null)
  // Each test's diagnostics, and those of no one test, grouped once per validation.
  const { byIndex, general } = useMemo(() => {
    const byTest = new Map<number, Diagnostic[]>()
    const untied: Diagnostic[] = []

    for (const d of validation?.diagnostics ?? []) {
      const index = scenarioIndexOf(d.yaml_path)

      if (index === null) {
        untied.push(d)
        continue
      }

      const list = byTest.get(index) ?? []

      list.push(d)
      byTest.set(index, list)
    }

    return { byIndex: byTest, general: untied }
  }, [validation])
  // The run of this revision, else the newest one seen before the last change (marked as such).
  const previous = usePreviousCheck(graphId, draft)
  const run = followed.run.data ?? previous ?? undefined
  const results = useMemo(() => resultsById(run ?? null), [run])
  const [search] = useSearchParams()
  const highlighted = search.get("test")
  const entry = search.get("entry")
  const diagnosis = useDiagnosisHost({ graphId, draft })

  useEffect(() => {
    if (!highlighted) return

    document
      .querySelector(`[data-scenario-id="${CSS.escape(highlighted)}"]`)
      ?.scrollIntoView({ block: "center" })
  }, [highlighted])
  // One context per draft and host, so the report reads its results only when they change.
  const context = useMemo(
    () => ({
      diagnosisContext: { spec },
      diagnosisHost: diagnosis.host,
      scenarios: loaded,
      nameOf: diagnosis.nameOf,
      linkOf: (path: string) =>
        `${routes.draft(graphId)}?focus=${encodeURIComponent(path.split("/").pop() ?? path)}`,
    }),
    [spec, diagnosis.host, loaded, diagnosis.nameOf, graphId],
  )
  // The run requested on this page, so its results open when it starts.
  const [requestedHere, setRequestedHere] = useState<string | null>(null)

  // The list as the author browses it: searched, filtered by the last results, in order.
  const [query, setQuery] = useState("")
  const [filter, setFilter] = useState<TestFilter>("all")
  const [importing, setImporting] = useState(false)
  const customers = world.options?.customers
  const rows = useMemo(
    () =>
      scenarios.map((scenario, index) => {
        const id = scenarioId(scenario, index)
        const named = asObject(scenario).title
        const title = typeof named === "string" ? named : ""
        const summary = scenarioSummary(scenario, { customers: customers ?? [], spec })
        // Forms cannot show part of it: the test opens as JSON.
        const json = jsonFallbacks(scenario).length > 0

        return { id, title, summary, text: `${title} ${summary}`, json }
      }),
    [scenarios, customers, spec],
  )
  const shown = useMemo(
    () => new Set(filterTests({ tests: rows, results, query, filter })),
    [rows, results, query, filter],
  )
  const counts = useMemo(
    () =>
      resultCounts(
        rows.map((r) => r.id),
        results,
      ),
    [rows, results],
  )
  const busy = request.isPending || save.isPending || (run !== undefined && !isTerminal(run.status))
  const filters: FilterTab[] = [
    { value: "all", label: "All", count: rows.length },
    { value: "failed", label: "Failed", count: counts.failed },
    { value: "passed", label: "Passed", count: counts.passed },
    { value: "not-run", label: "Not run", count: counts.notRun },
  ]
  const conflict = isApiError(save.error) && save.error.status === 409
  const resultsStale = run !== undefined && !isCurrent(run, draft.draft.revision)
  const saveNow = !dirty && !draftDirty

  const deleteTest = (index: number) => {
    const name = textOf(asObject(scenarios[index]).title) || "Untitled test"
    const next = removeAt(scenarios, index)

    cards.removed(index)
    setScenarios(next)
    setDeleting(null)

    // Saved at once when nothing else is waiting to be saved; otherwise with the rest.
    if (saveNow) save.mutate({ scenarios: next }, { onSuccess: () => setDeleted(name) })
  }
  const runValidation = () =>
    validate.mutate(scenarios, {
      onSuccess: (result) => setValidation(result),
    })
  const diagnosticsFor = (index: number) => byIndex.get(index) ?? NO_DIAGNOSTICS
  const runTests = async (only?: string) => {
    setPaused(false)

    if (dirty || draftDirty) {
      try {
        await save.mutateAsync({ scenarios })
      } catch {
        return
      }
    }

    request.mutate(only ? { kind: "GATE", scenario_ids: [only] } : undefined, {
      onSuccess: (started) => setRequestedHere(started.check_id),
    })
  }
  const exportTests = () =>
    downloadText({
      filename: `${graphId}.tests.yaml`,
      text: testsYaml(graphId, scenarios),
      type: "application/yaml",
    })

  return (
    <div className="scenarios-page [position:static] flex flex-col gap-4 overflow-visible">
      <div className={cn(card, "flex flex-col gap-4 px-5 pt-5 pb-4")}>
        <div className="flex flex-wrap items-start justify-between gap-6">
          <div className="flex max-w-[560px] flex-col gap-1.5">
            <h1 className="m-0 flex items-center gap-2 text-lg leading-lg font-semibold tracking-snug text-text">
              Tests{" "}
              <HelpLink
                to={helpRef.topic({ topic: TOPICS.tasks, anchor: "test" })}
                label="testing"
                testId="help-scenarios"
              />
            </h1>
            <p className="m-0 text-sm leading-sm text-text-secondary">
              Each test replays a conversation and checks how it goes. Make one from a test chat
              with “Save as test”. Going live needs them all to pass.
            </p>
          </div>
          <dl
            className="m-0 flex shrink-0 overflow-hidden rounded-lg border border-border"
            aria-label="Test results"
          >
            <Stat label="Tests" value={rows.length} />
            <Stat label="Passed" value={counts.passed} tone="passed" />
            <Stat label="Failed" value={counts.failed} tone="failed" />
            <Stat label="Not run" value={counts.notRun} />
          </dl>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            data-testid="run-tests"
            disabled={busy || scenarios.length === 0}
            title={
              draftDirty
                ? "Saves your changes first: tests run on the saved draft"
                : "Run every test on your saved changes. Going live needs them all to pass."
            }
            onClick={() => void runTests()}
          >
            <PlayIcon weight="fill" aria-hidden="true" className="size-3!" />
            {draftDirty ? "Save and run tests" : "Run tests"}
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              cards.added()
              // A test made by hand starts on a channel customers use, not the test console.
              setScenarios([
                ...scenarios,
                newScenario({
                  existing: scenarios,
                  spec,
                  channel: authorChannels(world.channels)[0],
                }),
              ])
            }}
          >
            Add a test
          </Button>
          <Button
            variant="outline"
            size="sm"
            aria-expanded={importing}
            onClick={() => setImporting((v) => !v)}
          >
            Import…
          </Button>
          <Button
            variant="outline"
            size="sm"
            data-testid="export-tests"
            disabled={scenarios.length === 0}
            title="Download these tests as tests.yaml, to keep or to import elsewhere"
            onClick={exportTests}
          >
            Export
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={validate.isPending}
            title="Look for mistakes in the tests themselves (a missing name, an unknown step) without running them"
            onClick={runValidation}
          >
            Check for mistakes
          </Button>
          <span
            className="ml-auto text-sm leading-[18px] text-text-tertiary"
            data-testid="scenarios-status"
            title={`revision ${draft.draft.revision}`}
          >
            {statusLine({
              dirty,
              tests: loaded.length,
              current: run !== undefined && isCurrent(run, draft.draft.revision),
            })}
          </span>
        </div>
      </div>
      <DiagnosisFeedback feedback={diagnosis.feedback} />
      {draft.draft.kind === "SUBGRAPH" && <SubgraphNote graphId={graphId} />}
      {!world.options?.configured && !world.loading && (
        <p className={hint} data-testid="no-preview-options">
          The lists of test customers and system updates are not available on this server (test
          chats are not set up), so type them for now.
        </p>
      )}
      {importing && (
        <ImportTests
          scenarios={scenarios}
          onImport={(next, added) => {
            cards.added(added)

            setScenarios(next)
            setImporting(false)
          }}
        />
      )}
      {/* Only when there is something to keep: the save and undo of the tests' changes. */}
      {dirty && (
        <output className="[position:sticky] top-2 z-10 flex flex-wrap items-center gap-2.5 rounded-lg border border-warning-border bg-warning-bg py-2.5 pr-3 pl-4">
          <span aria-hidden="true" className="size-2 shrink-0 rounded-full bg-warning" />
          <span className="flex-1 text-sm leading-[18px] font-medium text-warning-text">
            You have unsaved changes to your tests.
          </span>
          <Button
            size="sm"
            data-testid="scenarios-save"
            disabled={save.isPending}
            onClick={() => save.mutate({ scenarios })}
          >
            {save.isPending ? "Saving…" : "Save tests"}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            className="text-warning-text hover:bg-warning-border/40 hover:text-warning-text"
            title="Throw away the changes to your tests since they were last saved"
            onClick={() => {
              cards.reset()
              setScenarios(loaded)
            }}
          >
            Undo unsaved changes
          </Button>
        </output>
      )}
      {save.isError &&
        (conflict ? (
          <div className={note.danger} role="alert">
            <span className="flex-1">
              Someone saved this draft after you loaded it, so your scenarios were not saved.
            </span>{" "}
            <Button variant="outline" size="sm" onClick={() => void reload()}>
              Reload the draft
            </Button>
          </div>
        ) : (
          <ErrorAlert error={save.error} title="Could not save the scenarios" />
        ))}
      {validate.isError && <ErrorAlert error={validate.error} title="Could not check the tests" />}
      {deleted && (
        <output className={note.success} data-testid="test-deleted">
          <span className="flex-1">Deleted ‘{deleted}’.</span>{" "}
          <Button
            variant="link"
            size="sm"
            className="text-success-text"
            onClick={() => setDeleted(null)}
          >
            Dismiss
          </Button>
        </output>
      )}
      {validation && (
        <div
          className="flex flex-col gap-2 empty:hidden"
          data-testid="scenarios-validation"
          data-valid={validation.valid}
        >
          {validation.valid ? <p className={note.success}>✓ The tests are complete.</p> : null}
          <Diagnostics items={general} />
        </div>
      )}
      {request.isError && <ErrorAlert error={request.error} title="Could not run the tests" />}

      <section
        className={cn(card, "tests-list overflow-visible")}
        aria-label="Your tests"
        id="tests-list"
      >
        <div className="flex flex-wrap items-center gap-3 border-b border-border px-3 py-2.5">
          <InputGroup className="w-[280px]">
            <InputGroupAddon>
              <MagnifyingGlassIcon aria-hidden="true" />
            </InputGroupAddon>
            <InputGroupInput
              type="search"
              placeholder="Find a test…"
              aria-label="Find a test"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </InputGroup>
          <ToggleGroup
            variant="segmented"
            aria-label="Show"
            value={[filter]}
            onValueChange={(next) => {
              const picked = filters.find((f) => next.includes(f.value))

              if (picked) setFilter(picked.value)
            }}
          >
            {filters.map((f) => (
              <ToggleGroupItem
                key={f.value}
                value={f.value}
                data-testid={`tests-filter-${f.value}`}
              >
                {f.label}{" "}
                <span
                  className={cn(
                    "font-regular text-text-tertiary tabular-nums",
                    f.value === "failed" && f.count > 0 && "font-medium text-danger-text",
                  )}
                >
                  {f.count}
                </span>
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
        </div>
        <ScenarioWorldProvider value={world}>
          {rows.length === 0 && (
            <p className="m-0 px-4 py-5 text-sm leading-sm text-text-tertiary">
              No tests yet. Open a test chat and press “Save as test”, or add one here.
            </p>
          )}
          {rows.length > 0 && shown.size === 0 && (
            <p
              className="m-0 px-4 py-5 text-sm leading-sm text-text-tertiary"
              data-testid="tests-none-shown"
            >
              No test matches.{" "}
              <Button
                variant="link"
                size="sm"
                onClick={() => {
                  setQuery("")
                  setFilter("all")
                }}
              >
                Show all tests
              </Button>
            </p>
          )}
          {scenarios.map((scenario, index) =>
            shown.has(index) ? (
              <ScenarioSlot
                key={cards.keys[index]}
                id={defined(rows[index], "rows[index]").id}
                generated={isGenerated(scenario)}
                title={defined(rows[index], "rows[index]").title}
                summary={defined(rows[index], "rows[index]").summary}
                highlighted={highlighted === defined(rows[index], "rows[index]").id}
                onDelete={() => setDeleting(index)}
                confirming={deleting === index}
                onConfirm={() => deleteTest(index)}
                result={results.get(defined(rows[index], "rows[index]").id) ?? null}
                resultStale={resultsStale}
                onRun={() => void runTests(defined(rows[index], "rows[index]").id)}
                running={busy}
                onDuplicate={() => {
                  cards.inserted(index + 1)
                  setScenarios(duplicateAt(scenarios, index))
                }}
                onMove={(by: -1 | 1) => {
                  cards.moved(index, by)
                  setScenarios(moveTest({ tests: scenarios, index, by }))
                }}
                first={index === 0}
                last={index === scenarios.length - 1}
                onCancel={() => setDeleting(null)}
                savesNow={saveNow}
                // A test added here opens for editing; saved ones show as one line.
                open={index >= loaded.length || defined(rows[index], "rows[index]").json}
                json={defined(rows[index], "rows[index]").json}
              >
                <ScenarioEditor
                  focusEntry={
                    highlighted === defined(rows[index], "rows[index]").id
                      ? entryParam(entry)
                      : undefined
                  }
                  scenario={scenario}
                  spec={spec}
                  index={index}
                  others={scenarios.filter((_, i) => i !== index)}
                  diagnostics={diagnosticsFor(index)}
                  onChange={(next) =>
                    setScenarios(replaceAt({ items: scenarios, index, value: next }))
                  }
                  onRemove={() => setDeleting(index)}
                />
              </ScenarioSlot>
            ) : null,
          )}
        </ScenarioWorldProvider>
      </section>

      <Section
        id="tests-results"
        title="Last run"
        help={
          <HelpLink
            to={helpRef.topic({ topic: TOPICS.tasks, anchor: "test" })}
            label="test results"
            testId="help-check"
          />
        }
        forceOpen={!run}
        meta={lastRunWords({ run, results, stale: resultsStale })}
        // Closed until wanted (a long run's details would bury the page); a new run opens it.
        openOn={requestedHere ?? null}
      >
        {followed.run.isError && (
          <ErrorAlert error={followed.run.error} title="Could not read the results" />
        )}
        {run ? (
          <CheckRunView
            run={run}
            context={context}
            stale={resultsStale}
            following={{
              paused,
              onCancel: () => setPaused(true),
              onResume: () => {
                setPaused(false)
                void followed.run.refetch()
              },
            }}
          />
        ) : (
          <p className="m-0 text-sm leading-sm text-text-tertiary" data-testid="no-check">
            The tests have not run on your latest changes yet.
          </p>
        )}
      </Section>
    </div>
  )
}

/** One tab of the filter: the tests it shows, its name and how many it holds. */
interface FilterTab {
  value: TestFilter
  label: string
  count: number
}

interface StatusLineInput {
  dirty: boolean
  tests: number
  current: boolean
}

/** The header's status: unsaved changes, else how many tests and whether they ran since. */
function statusLine({ dirty, tests, current }: StatusLineInput): string {
  if (dirty) return "Unsaved changes"

  const results = current ? "results below" : "not run since your last change"

  return `${tests} test${tests === 1 ? "" : "s"} · ${results}`
}

interface LastRunWordsInput {
  run: { status: string } | undefined
  results: ReadonlyMap<string, TestResult>
  stale: boolean
}

/** The last run in a few words, for its section's header ("2 passed, 8 did not"). */
function lastRunWords({ run, results, stale }: LastRunWordsInput): string {
  if (!run) return "not run yet"

  if (!isTerminal(run.status)) return "running…"

  const all = [...results.values()]
  const passed = all.filter((r) => r === "passed").length
  const failed = all.length - passed
  const words = failed === 0 ? `${passed} passed` : `${passed} passed, ${failed} did not`

  return `${words}${stale ? " · before your last change" : ""}`
}
