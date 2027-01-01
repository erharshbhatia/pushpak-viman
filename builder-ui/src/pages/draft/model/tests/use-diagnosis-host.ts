import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useCallback, useState } from "react"
import { useNavigate, useSearchParams } from "react-router-dom"

import { nodeName, useSpecNodeNames } from "@/entities/flow"
import { fixtureBase } from "@/entities/scenario"
import {
  applyExpectation,
  diagnosisCanvasLink,
  diagnosisSavedMessage,
  removeExpectation,
} from "@/features/check-run"
import type { DiagnosisHost, DiagnosisSubject } from "@/features/check-run"
import { useApi } from "@/shared/api/builder/api-context"
import type { Fix } from "@/shared/api/builder/diagnosis"
import type { CheckRequest, DraftWithEtag, Suggestion } from "@/shared/api/builder/dto"
import { isApiError } from "@/shared/api/builder/errors"
import { unwrap } from "@/shared/api/builder/http"
import { queryKeys, useSuggestions } from "@/shared/api/builder/queries"
import { routes } from "@/shared/config/routes"
import { defined } from "@/shared/lib/defined"
import { asObject } from "@/shared/lib/json"

import { useDraftPart, useDraftPatchSave, useReloadDraft } from "../settings/draft-save"

/** Whether a re-run can name the saved test it runs; when off, re-running a test runs them all. */
export const GATE_SCENARIO_SUBSETS_SUPPORTED = true

/** No suggestions yet: one empty list, so the host is not rebuilt on every render. */
const NO_SUGGESTIONS: Suggestion[] = []

/** The run a diagnosis offers again: the suggestion or the test it is about, else every test. */
export function diagnosisRerunRequest(subject: DiagnosisSubject): {
  body: Partial<CheckRequest>
  label: string
} {
  if (subject.suggestionId && !subject.scenarioId)
    return {
      body: { kind: "EXPLORE", suggestion_ids: [subject.suggestionId] },
      label: "Re-run this test",
    }

  if (GATE_SCENARIO_SUBSETS_SUPPORTED && subject.scenarioId)
    return { body: { kind: "GATE", scenario_ids: [subject.scenarioId] }, label: "Re-run this test" }

  return { body: { kind: "GATE" }, label: "Run all tests again" }
}

interface DisabledReasonOfInput {
  draftDirty: boolean
  busy: boolean
}

/** Why the host's actions are off: other unsaved changes first, then an action in progress. */
function disabledReasonOf({ draftDirty, busy }: DisabledReasonOfInput): string | undefined {
  if (draftDirty) return "Save your other changes first."

  return busy ? "An action is already in progress." : undefined
}

/** The saved-fix confirmation: its message, and the saved test's host for "Re-run this test". */
export interface SavedFix {
  /** The draft revision it was saved in: a new save shows (and focuses) a new confirmation. */
  key: DraftWithEtag["draft"]["revision"]
  message: string
  host: DiagnosisHost | null
}

/** A fix that could not be saved: why, and the reload that starts again from the draft. */
export interface FailedFix {
  message: string
  reload: () => void
}

/** What the host's feedback shows (`ui/tests/DiagnosisFeedback.tsx`); null parts are not shown. */
export interface DiagnosisFeedback {
  saved: SavedFix | null
  failure: FailedFix | null
}

interface UseDiagnosisHostInput {
  graphId: string
  draft: DraftWithEtag
  editSuggestion?: (id: string, entry: number | null | undefined) => void
}

/** What a run's diagnoses act through on the Tests tab: apply a fix, re-run, open the canvas. */
export function useDiagnosisHost({ graphId, draft, editSuggestion }: UseDiagnosisHostInput) {
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const api = useApi()
  const client = useQueryClient()
  const part = useDraftPart({ graphId, draft, part: "scenarios" })
  const spec = useDraftPart({ graphId, draft, part: "spec" }).value
  const names = useSpecNodeNames(spec)
  const nameOf = useCallback((node: string) => names.get(node) ?? nodeName(node), [names])
  const suggestions =
    useSuggestions({ graphId, status: undefined, revision: draft.draft.revision }).data ??
    NO_SUGGESTIONS
  const save = useDraftPatchSave(graphId, draft)
  const reload = useReloadDraft(graphId)
  const [error, setError] = useState<unknown>(null)
  const rerun = useMutation({
    mutationFn: (subject: DiagnosisSubject) =>
      unwrap(api.requestCheck(graphId, diagnosisRerunRequest(subject).body)),
    onSuccess: async (run) => {
      const key = [
        ...(run.kind === "EXPLORE"
          ? queryKeys.latestExplore(graphId)
          : queryKeys.latestCheck(graphId)),
        draft.draft.created_at,
        run.draft_revision,
      ]

      await client.cancelQueries({ queryKey: key })
      client.setQueryData(queryKeys.check(run.check_id), run)
      client.setQueryData(key, run.check_id)
      void client.invalidateQueries({ queryKey: queryKeys.events(graphId) })
      void navigate(
        `${routes.draft(graphId, "scenarios")}?report=${run.kind === "EXPLORE" ? "explore" : "gate"}`,
      )
    },
  })
  // What the host reads, as values that keep their identity from one render to the next.
  const { value: scenarios, draftDirty } = part
  const { isPending: saving, mutateAsync: saveScenarios } = save
  const { isPending: rerunning, mutateAsync: requestRerun } = rerun
  const host = useCallback(
    (subject: DiagnosisSubject): DiagnosisHost => {
      const index = scenarios.findIndex(
        (item) =>
          (subject.scenarioId && asObject(item).id === subject.scenarioId) ||
          (subject.pathId && asObject(asObject(item).generated).path_id === subject.pathId),
      )
      const scenario = scenarios[index]
      const savedId = asObject(scenario).id
      const scenarioId = subject.scenarioId ?? (typeof savedId === "string" ? savedId : undefined)
      const suggestion = subject.suggestionId
        ? suggestions.find((s) => s.id === subject.suggestionId)
        : suggestions.find(
            (s) =>
              (subject.pathId && s.path_id === subject.pathId) ||
              (scenarioId && asObject(s.scenario).id === scenarioId) ||
              (asObject(asObject(s.scenario).generated).path_id &&
                asObject(asObject(s.scenario).generated).path_id ===
                  asObject(asObject(scenario).generated).path_id),
          )
      const resolved: DiagnosisSubject = {
        ...subject,
        scenarioId: index >= 0 ? scenarioId : undefined,
      }

      if (suggestion) resolved.suggestionId = suggestion.id

      const apply = (fix: Fix) => {
        const check = fix.target.check

        if (scenario === undefined || !check) return null

        const suggested = Object.hasOwn(fix.target, "suggested_value")
        const entry = fix.target.entry_index ?? null

        if (fix.target.remove_check === true)
          return suggested ? null : removeExpectation({ scenario, entryIndex: entry, check })

        return suggested
          ? applyExpectation({
              scenario,
              entryIndex: entry,
              check,
              suggestedValue: fix.target.suggested_value ?? null,
            })
          : null
      }
      const unavailable = (fix: Fix) => {
        if (index < 0) return "Add this test to the draft before updating its expectation."

        if (apply(fix)) return null

        return fix.target.remove_check === true
          ? "This check could not be uniquely found. Edit the test instead."
          : "This actual value cannot safely replace this check. Edit the test instead."
      }

      return {
        nameOf,
        canvasLink: (diagnosis, fix) => diagnosisCanvasLink({ graphId, spec, diagnosis, fix }),
        disabledReason: disabledReasonOf({ draftDirty, busy: saving || rerunning }),
        editTest:
          index < 0 && !suggestion
            ? undefined
            : (fix) => {
                if (index < 0 && suggestion) {
                  if (editSuggestion) editSuggestion(suggestion.id, fix.target.entry_index)
                  else
                    void navigate(
                      `${routes.draft(graphId, "scenarios")}?${new URLSearchParams({ editSuggestion: suggestion.id, entry: fix.target.entry_index == null ? "assert" : String(fix.target.entry_index) })}`,
                    )

                  return
                }

                void navigate(
                  `${routes.draft(graphId, "scenarios")}?${new URLSearchParams({ test: defined(scenarioId, "scenarioId"), entry: fix.target.entry_index == null ? "assert" : String(fix.target.entry_index) })}`,
                )
              },
        expectationDisabled: unavailable,
        updateExpectation: async (fix) => {
          const next = apply(fix)

          if (!next) throw new Error("Unsafe expectation")

          try {
            await saveScenarios({
              scenarios: scenarios.map((item, i) => (i === index ? next : item)),
            })
            void navigate(
              `${routes.draft(graphId, "scenarios")}?${new URLSearchParams({ test: defined(scenarioId, "scenarioId"), fixSaved: fix.target.remove_check === true ? "removed" : "expectation" })}`,
            )
          } catch (e) {
            setError(e)

            throw e
          }
        },
        editCustomer: (fix) => {
          const base =
            fix.target.fixture ??
            fixtureBase(asObject(scenario ?? suggestion?.scenario).fixture) ??
            ""
          const query = new URLSearchParams({
            customer: base,
            customerMode: fix.action === "CREATE_TEST_DATA" ? "create" : "edit",
            customerBase: base,
            customerId:
              typeof fix.target.suggested_value === "string"
                ? fix.target.suggested_value
                : `${graphId}_test_customer`,
            customerNote: fix.detail,
            customerCovers: graphId,
          })

          void navigate(`${routes.draft(graphId, "scenarios")}?${query}`)
        },
        rerunLabel: diagnosisRerunRequest(resolved).label,
        dismiss:
          suggestion && suggestion.status !== "ACCEPTED" && suggestion.status !== "DISMISSED"
            ? async () => {
                await unwrap(api.dismissSuggestion(suggestion.id))
                await client.invalidateQueries({ queryKey: queryKeys.suggestions(graphId) })
              }
            : undefined,
        rerun: async () => {
          try {
            return await requestRerun(resolved)
          } catch (e) {
            setError(e)

            throw e
          }
        },
      }
    },
    [
      api,
      client,
      draftDirty,
      editSuggestion,
      graphId,
      nameOf,
      navigate,
      requestRerun,
      rerunning,
      saveScenarios,
      saving,
      scenarios,
      spec,
      suggestions,
    ],
  )
  const savedId = params.get("test")
  const savedHost =
    savedId && part.value.some((item) => asObject(item).id === savedId)
      ? host({ scenarioId: savedId })
      : null
  const fixSaved = params.get("fixSaved")
  const feedback: DiagnosisFeedback = {
    saved:
      !editSuggestion && ["expectation", "removed"].includes(fixSaved ?? "")
        ? {
            key: draft.draft.revision,
            message: diagnosisSavedMessage(fixSaved === "removed"),
            host: savedHost,
          }
        : null,
    failure: error
      ? {
          message:
            isApiError(error) && error.status === 409
              ? "This draft changed. Your fix was not saved."
              : "Could not complete the fix. Try again.",
          reload: () =>
            void reload().then(() => {
              save.reset()
              setError(null)

              return undefined
            }),
        }
      : null,
  }

  return { host, feedback, nameOf }
}
