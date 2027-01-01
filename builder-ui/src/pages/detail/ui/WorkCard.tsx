/**
 * The top card: pick your changes or a version, then chat with it, open it, or run all its
 * tests. With no changes in progress it offers to start them from the picked version.
 */
import {
  GitDiffIcon,
  ListChecksIcon,
  PencilSimpleIcon,
  PlayIcon,
  UserIcon,
} from "@phosphor-icons/react"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { useId } from "react"
import { Link, useNavigate } from "react-router-dom"

import { personName } from "@/entities/flow"
import { PickedVersionTests } from "@/features/check-run"
import { useApi } from "@/shared/api/builder/api-context"
import type { GraphKind, GraphOverview, VersionSummary } from "@/shared/api/builder/dto"
import { unwrap } from "@/shared/api/builder/http"
import { queryKeys, useDraftList } from "@/shared/api/builder/queries"
import { ORCHESTRATOR } from "@/shared/config/chat-target"
import { previewChatPath, routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import { Button, buttonVariants } from "@/shared/ui/button"
import { OptionSelect, type SelectOption } from "@/shared/ui/option-select"

import { formatTime } from "../model/format"
import { workLabel, type Work } from "../model/work"
import { Failure } from "./notices"

/** Tertiary: a blue text link with an icon. One filled button per card, one outlined per strip. */
const tertiary = cn(buttonVariants({ variant: "link", size: "sm" }), "gap-1.5")

export function WorkCard({
  graph,
  versions,
  work,
  onChoose,
}: {
  graph: GraphOverview
  versions: VersionSummary[]
  work: Work | null
  onChoose: (work: Work) => void
}) {
  const drafts = useDraftList()
  const pickId = useId()

  const graphId = graph.graph_id
  const draft = drafts.data?.find((d) => d.graph_id === graphId)
  const workOptions: SelectOption[] = versions.map((v) => ({
    value: String(v.version),
    label: workLabel(graph, v),
  }))

  if (graph.draft_revision !== null)
    workOptions.unshift({ value: "draft", label: "Your changes (not live yet)" })

  return (
    <section
      className="overflow-hidden rounded-lg border border-border bg-surface"
      data-testid="draft-section"
      aria-label="Work with"
    >
      <div className="flex flex-wrap items-center gap-3 px-5 pt-4 pb-3.5">
        <label htmlFor={pickId} className="text-sm leading-[18px] font-medium text-text">
          Work with
        </label>
        <OptionSelect
          id={pickId}
          data-testid="work-target"
          className="w-[260px]"
          value={work === null ? "" : String(work)}
          options={workOptions}
          onValueChange={(next) => onChoose(next === "draft" ? "draft" : Number(next))}
          disabled={work === null}
        />
        {work !== null ? <WorkActions graphId={graphId} work={work} /> : null}
      </div>

      <div className="flex flex-col gap-3 px-5 pb-4 empty:hidden">
        {drafts.isError ? <Failure error={drafts.error} title="Could not list the drafts" /> : null}
        {work === "draft" && draft ? (
          <p className="m-0 text-sm leading-sm text-text-secondary">
            {draft.base_version !== null
              ? `Changes to version ${draft.base_version}`
              : "Not live yet"}
            , last saved {formatTime(draft.updated_at)}
            {personName(draft.updated_by) ? ` by ${personName(draft.updated_by)}` : ""}.
          </p>
        ) : null}
        {typeof work === "number" ? (
          <VersionNote
            graph={graph}
            version={work}
            canStart={drafts.data !== undefined && !draft}
          />
        ) : null}
        {work === null && versions.length === 0 && !draft && drafts.data ? (
          <p className="text-sm leading-sm text-text-tertiary">No versions and no changes yet.</p>
        ) : null}
      </div>

      {work === "draft" ? (
        <DraftRunTests graphId={graphId} baseVersion={draft?.base_version ?? null} />
      ) : null}
      {typeof work === "number" ? (
        <div className="border-t border-border bg-gray-25 px-5 py-3">
          <PickedVersionTests graphId={graphId} version={work}>
            <Link
              to={routes.versionTests(graphId, work)}
              className={tertiary}
              data-testid="work-see-tests"
            >
              <ListChecksIcon aria-hidden="true" />
              See all tests
            </Link>
          </PickedVersionTests>
        </div>
      ) : null}
    </section>
  )
}

/** Open what is picked (secondary), then Test chat: the card's one primary button, last. */
function WorkActions({ graphId, work }: { graphId: string; work: Work }) {
  return (
    <div className="ml-auto flex flex-wrap items-center gap-2">
      {work === "draft" ? (
        <Link className={cn(buttonVariants({ variant: "outline" }))} to={routes.draft(graphId)}>
          Open the draft
        </Link>
      ) : (
        <Link
          className={cn(buttonVariants({ variant: "outline" }))}
          to={routes.version(graphId, work)}
        >
          Open version {work}
        </Link>
      )}
      <Link
        className={cn(buttonVariants())}
        to={previewChatPath(
          work === "draft"
            ? { kind: "draft", graphId }
            : { kind: "version", graphId, version: work },
        )}
        title="A test chat on test systems: nothing reaches real customers or real systems."
        data-testid="work-chat"
      >
        Test chat
      </Link>
    </div>
  )
}

/**
 * Under a picked version: who talks to it in one sentence, then its tertiary links: the chat
 * customers get today (the live root version) and, with no changes in progress, "Start
 * changing version N".
 */
function VersionNote({
  graph,
  version,
  canStart,
}: {
  graph: GraphOverview
  version: number
  canStart: boolean
}) {
  const live = version === graph.active && graph.kind === "ROOT"

  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
      <p className="m-0 text-sm leading-sm text-text-secondary">
        {live
          ? "Customers talk to this version today."
          : "A test chat runs this version on test systems: nothing reaches real customers."}
        {canStart ? " No changes in progress." : ""}
      </p>
      {live ? (
        <Link
          to={routes.chat(ORCHESTRATOR)}
          title="Chat as a customer would today: only live workflows answer, on the real systems."
          className={tertiary}
          data-testid="work-customer-chat"
        >
          <UserIcon aria-hidden="true" />
          Chat as a customer would today
        </Link>
      ) : null}
      {canStart ? <StartChanging graph={graph} version={version} /> : null}
    </div>
  )
}

/** With no changes in progress: start them from the picked version. */
function StartChanging({ graph, version }: { graph: GraphOverview; version: number }) {
  const start = useStartDraft(graph.graph_id, graph.kind)

  return (
    <>
      <Button
        variant="link"
        size="sm"
        className="gap-1.5"
        data-testid="work-start-changes"
        disabled={start.isPending}
        title="There are no changes in progress: this starts them from this version and opens them."
        onClick={() => start.mutate(version)}
      >
        <PencilSimpleIcon aria-hidden="true" />
        Start changing version {version}
      </Button>
      {start.isError ? <Failure error={start.error} title="Could not start the draft" /> : null}
    </>
  )
}

/** "Run all tests" on your changes: starts the run and opens the Tests tab, which follows it. */
function DraftRunTests({ graphId, baseVersion }: { graphId: string; baseVersion: number | null }) {
  const api = useApi()
  const client = useQueryClient()
  const navigate = useNavigate()
  const run = useMutation({
    mutationFn: () => unwrap(api.requestCheck(graphId)),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: queryKeys.latestCheck(graphId) })
      void client.invalidateQueries({ queryKey: queryKeys.events(graphId) })
      void navigate(routes.draft(graphId, "scenarios"))
    },
  })

  return (
    <div className="flex flex-col gap-3 border-t border-border bg-gray-25 px-5 py-3">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
        <div className="flex min-w-0 flex-col gap-0.5">
          <p className="m-0 text-sm leading-sm font-semibold text-text">Tests</p>
          <p className="m-0 text-xs leading-xs text-text-tertiary">
            They run on your saved changes; the results open on the Tests tab.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-4">
          {baseVersion !== null ? (
            <Link to={routes.diff({ graphId, a: baseVersion, b: "draft" })} className={tertiary}>
              <GitDiffIcon aria-hidden="true" />
              See what changed since version {baseVersion}
            </Link>
          ) : null}
          <Link
            to={routes.draft(graphId, "scenarios")}
            data-testid="draft-tests-link"
            className={tertiary}
          >
            <ListChecksIcon aria-hidden="true" />
            See all tests
          </Link>
          <Button
            variant="outline"
            size="sm"
            data-testid="work-run-tests"
            disabled={run.isPending}
            onClick={() => run.mutate()}
          >
            <PlayIcon aria-hidden="true" />
            {run.isPending ? "Starting…" : "Run all tests"}
          </Button>
        </div>
      </div>
      {run.isError ? <Failure error={run.error} title="Could not run the tests" /> : null}
    </div>
  )
}

function useStartDraft(graphId: string, kind: GraphKind) {
  const api = useApi()
  const client = useQueryClient()
  const navigate = useNavigate()

  return useMutation({
    mutationFn: (fromVersion: number | null) =>
      unwrap(api.createDraft({ graphId, kind, fromVersion })),
    onSuccess: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: queryKeys.drafts }),
        client.invalidateQueries({ queryKey: queryKeys.graphs }),
      ])
      void navigate(routes.draft(graphId))
    },
  })
}
