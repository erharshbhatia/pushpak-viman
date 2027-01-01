/**
 * "Save as test": one click from a test chat of a draft adds a test to the
 * draft — the customer, the start, every turn (says and taps), the system updates and clock
 * jumps, and the ending taken from where the chat is now
 * (`features/test-from-chat/model/from-chat.ts`). The author only names it. The draft is saved with
 * `If-Match` (a refused save is shown, never forced) and the Scenarios tab opens with the new test,
 * ready to run.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query"
import { useState } from "react"
import { Link } from "react-router-dom"

import { reconcileRecording, type Recording } from "@/entities/scenario"
import { scenarioFromChat } from "@/features/test-from-chat"
import { useApi } from "@/shared/api/builder/api-context"
import type { PreviewSession, PreviewTraversal } from "@/shared/api/builder/dto"
import type { ApiError } from "@/shared/api/builder/errors"
import { queryKeys, toolsQuery } from "@/shared/api/builder/queries"
import { draftTestPath, routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import { focusOnMount } from "@/shared/lib/focus-on-mount"
import { Button } from "@/shared/ui/button"
import { ErrorAlert } from "@/shared/ui/error-details"
import { Input } from "@/shared/ui/input"
import { Label } from "@/shared/ui/label"

import type { ChatMessage } from "../../api/chat"
import {
  endingOf,
  openingTexts,
  stepTitle,
  suggestedName,
  whatItChecks,
} from "../../model/save-as-test"
import { isConnected } from "../../model/test-chat-mode"
import { error as errorText, link, note } from "../chat-look"

/** "Save as test" beside a test chat: names the test, says what it checks, and adds it to the draft. */
export function SaveAsTest({
  graphId,
  version,
  hasDraft,
  names,
  session,
  recording,
  messages,
  report,
}: {
  graphId: string
  /** The version this chat runs, or null for the draft. */
  version: number | null
  /** The workflow has a draft: tests are saved there. */
  hasDraft: boolean
  /** Its steps by the names the chat shows ("Ask: Restart it now?"). */
  names?: ReadonlyMap<string, string>
  session: PreviewSession
  recording: Recording
  messages: readonly ChatMessage[]
  report: PreviewTraversal | null
}) {
  const api = useApi()
  const client = useQueryClient()
  const [naming, setNaming] = useState(false)
  const [name, setName] = useState("")
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [saved, setSaved] = useState<{ id: string; name: string } | null>(null)
  // The tools' declared status updates name the record an update is about.
  const tools = useQuery({
    ...toolsQuery(api),
    staleTime: Infinity,
    enabled: !isConnected(session),
  })
  const reconciled = reconcileRecording(recording, messages)
  const testLink = (id: string) => draftTestPath({ graphId, testId: id })
  const plan = whatItChecks({
    actions: reconciled.recording.actions,
    ending: endingOf(report),
    nameOf: (id) => stepTitle({ report, nodeId: id, names }),
    standalone: session.world.harness !== null,
  })

  const save = async () => {
    if (isConnected(session)) return

    setBusy(true)
    setProblem(null)
    setError(null)
    const loaded = await api.getDraft(graphId)

    if (!loaded.ok) {
      setBusy(false)

      if (loaded.error.isNotFound)
        return setProblem("The draft is gone (published or discarded): start a new one first.")

      return setError(loaded.error)
    }

    const { draft, etag } = loaded.data
    const fixtures = await api.listFixtures()

    if (!fixtures.ok) {
      setBusy(false)

      return setError(fixtures.error)
    }

    const built = scenarioFromChat({
      name,
      existing: draft.scenarios,
      channel: session.world.channel,
      fixture:
        session.world.fixture && fixtures.data.some((f) => f.id === session.world.fixture)
          ? { ref: session.world.fixture }
          : session.world.fixture,
      userKey: session.world.fixture ? session.world.user_key : null,
      opening: openingTexts(messages),
      actions: reconciled.recording.actions,
      ending: endingOf(report),
      spec: draft.spec,
      tools: tools.data ?? [],
      standalone: session.world.harness !== null,
      inputs: reconciled.recording.start.inputs,
    })

    if (!built.ok) {
      setBusy(false)

      return setProblem(built.reason)
    }

    const written = await api.saveDraft({
      graphId,
      etag,
      body: {
        spec: draft.spec,
        layout: draft.layout,
        scenarios: [...draft.scenarios, built.scenario],
      },
    })

    setBusy(false)

    if (!written.ok) return setError(written.error)

    client.setQueryData(queryKeys.draft(graphId), written.data)
    void client.invalidateQueries({ queryKey: queryKeys.graphs })
    // The chat stays open: the author may go on and save another test (the link opens this one).
    setSaved({
      id: typeof built.scenario.id === "string" ? built.scenario.id : "",
      name: name.trim(),
    })
    setNaming(false)
  }

  if (isConnected(session)) return null

  if (!hasDraft)
    return (
      <p
        className="text-sm leading-[18px] text-text-tertiary"
        data-testid="save-as-test-needs-draft"
      >
        Tests are kept with your changes to a workflow. To keep this chat as a test,{" "}
        <Link to={routes.graph(graphId)} className={link}>
          start changing it
        </Link>{" "}
        first.
      </p>
    )

  if (!naming)
    return (
      <>
        {saved && (
          <output
            className="text-sm leading-[18px] text-success-text"
            data-testid="save-as-test-saved"
          >
            Saved ‘{saved.name}’ to your tests.{" "}
            <Link to={testLink(saved.id)} className={link}>
              Open it
            </Link>
          </output>
        )}
        <Button
          size="sm"
          data-testid="save-as-test"
          onClick={() => {
            setName(suggestedName(report, names))
            setNaming(true)
          }}
        >
          Save as test
        </Button>
      </>
    )

  return (
    <form
      className="flex basis-full flex-wrap items-center gap-2 rounded-md border border-border bg-surface px-3 py-2.5"
      data-testid="save-as-test-form"
      onSubmit={(e) => {
        e.preventDefault()
        void save()
      }}
    >
      <Label className="items-center gap-2 leading-[18px]">
        Name the test
        <Input
          aria-label="Test name"
          ref={focusOnMount}
          value={name}
          onChange={(e) => setName(e.target.value)}
          className="w-[min(100%,36ch)] font-regular"
        />
      </Label>
      <div
        className="basis-full text-sm leading-sm text-text-tertiary"
        data-testid="save-as-test-plan"
      >
        It replays {plan.replays}
        {plan.checks.length > 0 ? <>, then checks that {plan.checks.join(", and ")}.</> : "."}
        {version !== null &&
          " It is saved with your changes to this workflow, not to this version (which cannot change)."}
      </div>
      <Button type="submit" size="sm" disabled={busy || !name.trim()}>
        {busy ? "Saving…" : "Save test"}
      </Button>
      <Button variant="outline" size="sm" onClick={() => setNaming(false)} disabled={busy}>
        Cancel
      </Button>
      {reconciled.missingSystem && (
        <output className={cn(note.warning, "basis-full")} data-testid="save-as-test-partial">
          Part of this chat happened in another tab or before the page was reloaded: its messages
          are in the test, but the system updates and time jumps made there are not. Check the test
          before you rely on it, or chat again in one tab.
        </output>
      )}
      {problem && (
        <span className={errorText} role="alert">
          {problem}
        </span>
      )}
      {error && (
        <div className="basis-full">
          <ErrorAlert error={error} title="The test was not saved" />
        </div>
      )}
    </form>
  )
}
