import { useMemo, useState } from "react"
import { Link, useSearchParams } from "react-router-dom"

import { rootCanvasNode, suggestionPath } from "@/entities/flow"
import {
  CheckRunView,
  DiagnosisCard,
  useFollowedCheck,
  useRequestExplore,
} from "@/features/check-run"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import type { DraftWithEtag, GenerateRequest, Suggestion } from "@/shared/api/builder/dto"
import { isApiError } from "@/shared/api/builder/errors"
import { usePaths, useSuggestions } from "@/shared/api/builder/queries"
import { routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import { isOneOf } from "@/shared/lib/guards"
import { asObject, canonical, type JsonObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { Checkbox } from "@/shared/ui/checkbox"
import { ErrorAlert } from "@/shared/ui/error-details"
import { Input } from "@/shared/ui/input"
import { OptionSelect } from "@/shared/ui/option-select"

import { useSuggestionMutations } from "../../api/suggestion-queries"
import { useDraftPart, useDraftPatchSave, useReloadDraft } from "../../model/settings/draft-save"
import { editedSuggestion, generateRequest, groupSuggestions } from "../../model/tests/suggestions"
import { entryParam } from "../../model/tests/test-list"
import { useDiagnosisHost } from "../../model/tests/use-diagnosis-host"
import { ScenarioWorldProvider, useScenarioWorld } from "../../model/tests/world"
import { DiagnosisFeedback } from "./DiagnosisFeedback"
import { ScenarioEditor } from "./ScenarioEditor"

/** The ways to cover the select offers. */
const CRITERIA = ["EDGES", "SIMPLE_PATHS"] as const

/** No suggestions yet: one empty list, so what is derived from it is not redone every render. */
const NO_SUGGESTIONS: Suggestion[] = []

/** Tests suggested from the routes of the workflow, to add, edit or dismiss. */
export function SuggestedTests({
  graphId,
  draft,
  embedded = false,
}: {
  graphId: string
  draft: DraftWithEtag
  /** Inside the Tests tab's section, which names it: no heading of its own. */
  embedded?: boolean
}) {
  const [settings, setSettings] = useState<GenerateRequest>(() => generateRequest())
  const list = useSuggestions({ graphId, status: undefined, revision: draft.draft.revision })
  const paths = usePaths({
    graphId,
    settings: {
      criterion: settings.criterion ?? "EDGES",
      k: settings.k ?? 1,
      max_paths: settings.max_paths ?? 50,
    },
    revision: draft.draft.revision,
  })
  const { generate, accept, dismiss } = useSuggestionMutations(graphId, draft)
  const otherPaths = usePaths({
    graphId,
    settings: {
      criterion: settings.criterion === "EDGES" ? "SIMPLE_PATHS" : "EDGES",
      k: settings.k,
      max_paths: 1000,
    },
    revision: draft.draft.revision,
  })
  const availablePaths = useMemo(
    () => [...(paths.data?.paths ?? []), ...(otherPaths.data?.paths ?? [])],
    [paths.data, otherPaths.data],
  )
  const [editing, setEditing] = useState<{
    suggestion: Suggestion
    scenario: JsonObject
    saved?: boolean
    entry?: number | null
  } | null>(null)
  const part = useDraftPart({ graphId, draft, part: "scenarios" })
  const spec = useDraftPart({ graphId, draft, part: "spec" }).value
  const save = useDraftPatchSave(graphId, draft)
  const reload = useReloadDraft(graphId)
  const world = useScenarioWorld({ graphId, kind: draft.draft.kind, spec })
  const explore = useRequestExplore(graphId, draft)
  const followed = useFollowedCheck({ graphId, draft, paused: false, kind: "EXPLORE" })
  const run = followed.run.data
  const items = list.data ?? NO_SUGGESTIONS
  const [search] = useSearchParams()
  const editId = search.get("editSuggestion")
  const editEntry = search.get("entry")
  const [seenEdit, setSeenEdit] = useState("")

  if (editId && list.data && seenEdit !== `${editId}:${editEntry}`) {
    setSeenEdit(`${editId}:${editEntry}`)
    const suggestion = list.data.find((s) => s.id === editId)

    if (suggestion)
      setEditing({
        suggestion,
        scenario: asObject(suggestion.scenario),
        entry: entryParam(editEntry),
      })
  }

  const diagnosis = useDiagnosisHost({
    graphId,
    draft,
    editSuggestion: (id, entry) => {
      const suggestion = items.find((s) => s.id === id)

      if (suggestion) setEditing({ suggestion, scenario: asObject(suggestion.scenario), entry })
    },
  })
  const groups = useMemo(
    () =>
      groupSuggestions({
        suggestions: items,
        paths: availablePaths,
        context: { spec, nameOf: diagnosis.nameOf },
      }),
    [items, availablePaths, spec, diagnosis.nameOf],
  )
  const newIds = items.flatMap((s) => (s.status === "NEW" ? [s.id] : []))
  const pending = generate.isPending || accept.isPending || dismiss.isPending || save.isPending
  const error = accept.error ?? dismiss.error ?? generate.error ?? save.error
  const conflict = isApiError(error) && error.status === 409
  const missingRevision = isApiError(error) && error.status === 428
  const addEdited = async () => {
    if (!editing) return

    if (editing.saved) {
      await dismiss.mutateAsync(editing.suggestion.id)
      setEditing(null)

      return
    }

    if (canonical(editing.scenario) === canonical(editing.suggestion.scenario)) {
      await accept.mutateAsync(editing.suggestion.id)
    } else {
      await save.mutateAsync({
        scenarios: [
          ...part.value,
          editedSuggestion({
            suggestion: editing.suggestion,
            scenario: editing.scenario,
            existing: part.value,
          }),
        ],
      })
      setEditing({ ...editing, saved: true })
      await dismiss.mutateAsync(editing.suggestion.id)
    }

    setEditing(null)
  }

  return (
    <section className={cn(!embedded && "page", "suggested-tests")} aria-label="Suggested tests">
      {!embedded && (
        <h2>
          Suggested tests{" "}
          <HelpLink
            to={helpRef.topic({ topic: TOPICS.scenarios, anchor: "suggestions" })}
            label="suggested tests"
          />
        </h2>
      )}
      <DiagnosisFeedback feedback={diagnosis.feedback} />
      <p className="settings-help">
        Find ways through this workflow, then choose which tests to keep. Running suggestions does
        not affect publishing.
      </p>
      <form
        className="settings-row"
        onSubmit={(event) => {
          event.preventDefault()
          generate.mutate(generateRequest(settings))
        }}
      >
        <label>
          Ways to cover{" "}
          <OptionSelect
            className="w-full font-regular"
            value={settings.criterion ?? "EDGES"}
            options={[
              { value: "EDGES", label: "Every way out of a step" },
              { value: "SIMPLE_PATHS", label: "Whole routes" },
            ]}
            onValueChange={(criterion) => {
              // Only the two options above can be picked.
              if (isOneOf(CRITERIA, criterion)) setSettings({ ...settings, criterion })
            }}
          />
        </label>
        <label>
          Loop count{" "}
          <Input
            className="font-regular"
            type="number"
            min={0}
            max={10}
            required
            value={settings.k}
            onChange={(event) => setSettings({ ...settings, k: Number(event.target.value) })}
          />
        </label>
        <label>
          Max tests{" "}
          <Input
            className="font-regular"
            type="number"
            min={1}
            required
            value={settings.max_paths}
            max={1000}
            onChange={(event) =>
              setSettings({ ...settings, max_paths: Number(event.target.value) })
            }
          />
        </label>
        <label>
          <Checkbox
            checked={settings.use_model ?? false}
            onCheckedChange={(on) => setSettings({ ...settings, use_model: on })}
          />{" "}
          Use the model
        </label>
        <Button variant="outline" size="sm" type="submit" disabled={pending || part.draftDirty}>
          {generate.isPending ? "Generating…" : "Generate tests"}
        </Button>
      </form>
      {part.draftDirty && (
        <p className="settings-help">
          Save your changes before generating, accepting or running suggestions.
        </p>
      )}
      {paths.data && (
        <p className="text-text-tertiary">
          {paths.data.paths.length} planned routes
          {paths.data.truncated ? " (more routes were left out)" : ""}
        </p>
      )}
      {paths.isError && <ErrorAlert error={paths.error} title="Could not plan routes" />}
      {list.isError && <ErrorAlert error={list.error} title="Could not load suggestions" />}
      {list.isPending && <p>Loading suggested tests…</p>}
      {list.isSuccess && !items.length && (
        <p>No suggested tests yet. Generate some to get started.</p>
      )}
      {conflict || missingRevision ? (
        <p role="alert">
          {missingRevision
            ? "The draft revision is missing. Reload before adding this suggestion."
            : "This draft changed. Your suggestion was not added."}{" "}
          <Button
            variant="outline"
            size="sm"
            onClick={() => void reload().then(() => accept.reset())}
          >
            Reload the draft
          </Button>
        </p>
      ) : (
        error && <ErrorAlert error={error} title="Could not update suggested tests" />
      )}
      {groups.map((group) => (
        <div key={group.status}>
          <h3>{group.heading}</h3>
          <ul className="suggestion-list">
            {group.rows.map((row) => (
              <li key={row.id} className="settings-card">
                <strong>{row.title}</strong>{" "}
                {row.drivers.map((driver) => (
                  <span className="badge" key={driver}>
                    {driver}
                  </span>
                ))}
                {row.badge && <span className="badge">{row.badge}</span>}
                {row.diagnosis ? (
                  <DiagnosisCard
                    diagnosis={row.diagnosis}
                    host={diagnosis.host({ suggestionId: row.id })}
                  />
                ) : (
                  row.reason && <p>{row.reason}</p>
                )}
                <div className="settings-row">
                  {row.suggestion.status === "NEW" && (
                    <>
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={pending || part.draftDirty}
                        onClick={() => accept.mutate(row.id)}
                      >
                        Accept
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={pending}
                        onClick={() =>
                          setEditing({
                            suggestion: row.suggestion,
                            scenario: asObject(row.suggestion.scenario),
                          })
                        }
                      >
                        Edit
                      </Button>
                    </>
                  )}
                  {(row.suggestion.status === "NEW" || row.suggestion.status === "UNDRIVABLE") && (
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={pending}
                      onClick={() => dismiss.mutate(row.id)}
                    >
                      Dismiss
                    </Button>
                  )}
                  <Link
                    to={`${routes.draft(graphId)}?suggestion=${encodeURIComponent(row.id)}&focus=${encodeURIComponent(rootCanvasNode(suggestionPath(row.suggestion, availablePaths).nodes[0] ?? "", spec))}`}
                  >
                    Show on canvas
                  </Link>
                </div>
              </li>
            ))}
          </ul>
        </div>
      ))}
      {editing && (
        <div className="settings-panel" aria-label="Edit suggested test">
          {editing.saved && (
            <p>
              The edited test was saved. Retry setting the suggestion aside; this will not add
              another test.
            </p>
          )}
          <fieldset disabled={pending || editing.saved}>
            <ScenarioWorldProvider value={world}>
              <ScenarioEditor
                focusEntry={editing.entry}
                scenario={editing.scenario}
                index={part.value.length}
                others={part.value}
                diagnostics={[]}
                onChange={(scenario) => setEditing({ ...editing, scenario })}
                onRemove={() => setEditing(null)}
              />
            </ScenarioWorldProvider>
          </fieldset>
          <Button
            variant="outline"
            size="sm"
            disabled={pending || part.draftDirty}
            onClick={() => void addEdited().catch(() => undefined)}
          >
            {editing.saved ? "Retry dismissing suggestion" : "Save suggested test"}
          </Button>
          <Button variant="outline" size="sm" onClick={() => setEditing(null)}>
            Cancel
          </Button>
        </div>
      )}
      <Button
        variant="outline"
        size="sm"
        disabled={explore.isPending || part.draftDirty || newIds.length === 0}
        onClick={() => explore.mutate(newIds)}
      >
        Run suggested tests
      </Button>
      {explore.isError && <ErrorAlert error={explore.error} title="Could not run suggestions" />}
      {followed.id.isError && (
        <ErrorAlert error={followed.id.error} title="Could not find the exploration run" />
      )}
      {followed.run.isError && (
        <ErrorAlert error={followed.run.error} title="Could not read the exploration run" />
      )}
      {run && (
        <CheckRunView
          run={run}
          context={{
            diagnosisContext: { spec, paths: availablePaths },
            diagnosisHost: diagnosis.host,
            scenarios: draft.draft.scenarios,
            nameOf: diagnosis.nameOf,
            linkOf: (node) =>
              `${routes.draft(graphId)}?focus=${encodeURIComponent(rootCanvasNode(node, spec))}`,
          }}
        />
      )}
    </section>
  )
}
