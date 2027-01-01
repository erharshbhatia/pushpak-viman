/**
 * `/new`, in the console frame: start a new workflow on
 * one simple screen. The author gives a name (the title; the graph id is generated from it, unique
 * and never shown), says who starts it (customers, or other workflows), and picks blank, a
 * template or a copy. A blank workflow opens on an empty
 * canvas: the first card placed is the start. Importing a document is for developers, in a
 * closed fold beside the form. Like the other Build pages, it opens with the sidebar as its
 * icon rail.
 */
import { CaretDownIcon, WarningIcon } from "@phosphor-icons/react"
import { useState } from "react"
import { Link, useNavigate } from "react-router-dom"

import { graphTitle, startedBy, workflowNamed } from "@/entities/flow"
import { phrasesFrom, type StartSource, useStartFrom } from "@/features/start-workflow"
import type { GraphKind } from "@/shared/api/builder/dto"
import { useGraphs } from "@/shared/api/builder/queries"
import { routes } from "@/shared/config/routes"
import { useSidebarRail } from "@/shared/hooks/use-sidebar-rail"
import { cn } from "@/shared/lib/cn"
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/shared/ui/breadcrumb"
import { Button } from "@/shared/ui/button"
import { ErrorAlert } from "@/shared/ui/error-details"
import { Input } from "@/shared/ui/input"
import { RadioGroup, RadioGroupItem } from "@/shared/ui/radio-group"
import { Textarea } from "@/shared/ui/textarea"

import { ImportForm } from "./ImportForm"
import { card, heading, hint, label, note } from "./look"
import { StartFromPicker } from "./StartFromPicker"

/** The New workflow page: the start form, with importing folded beside it. */
export function NewGraphPage() {
  useSidebarRail()

  return (
    <div className="flex flex-col gap-6 px-7 pt-5 pb-10">
      <div className="flex flex-col gap-2.5">
        <Breadcrumb>
          <BreadcrumbList>
            <BreadcrumbItem>
              <BreadcrumbLink render={<Link to={routes.library()} />}>Workflows</BreadcrumbLink>
            </BreadcrumbItem>
            <BreadcrumbSeparator />
            <BreadcrumbItem>
              <BreadcrumbPage>New workflow</BreadcrumbPage>
            </BreadcrumbItem>
          </BreadcrumbList>
        </Breadcrumb>
        <h1 className={heading}>New workflow</h1>
      </div>
      <div className="flex flex-wrap items-start gap-6">
        <NewGraphForm />
        <details
          className={cn(card, "group/import min-w-[360px] flex-1")}
          data-testid="import-section"
        >
          <summary className="flex cursor-pointer list-none items-center gap-2 px-4 py-3 text-sm leading-[18px] font-medium text-text-secondary select-none group-open/import:border-b group-open/import:border-border hover:text-text [&::-webkit-details-marker]:hidden">
            <CaretDownIcon
              aria-hidden="true"
              className="size-3 -rotate-90 text-text-tertiary transition-transform duration-120 ease-out group-open/import:rotate-0"
            />
            Import a graph document (for developers)
          </summary>
          <ImportForm />
        </details>
      </div>
    </div>
  )
}

const KINDS: readonly GraphKind[] = ["ROOT", "SUBGRAPH"]

/** What each starter means, after its bold name. */
const STARTER_MEANING = {
  ROOT: "a message or a menu choice starts it",
  SUBGRAPH: "a reusable part other workflows use",
} as const satisfies Record<GraphKind, string>

function NewGraphForm() {
  const graphs = useGraphs()
  const startFrom = useStartFrom()
  const navigate = useNavigate()
  const [name, setName] = useState("")
  const [description, setDescription] = useState("")
  const [phrases, setPhrases] = useState("")
  const [kind, setKind] = useState<GraphKind>("ROOT")
  const [source, setSource] = useState<{ value: StartSource; ready: boolean }>({
    value: { from: "blank" },
    ready: true,
  })
  const from = source.value
  const copied =
    from.from === "copy" ? graphs.data?.find((g) => g.graph_id === from.graphId) : undefined
  const chosen = copied?.kind ?? kind
  const clash = workflowNamed(name, graphs.data ?? [])
  // A copy keeps the original's phrases; a reusable part is never started by a customer.
  const asksPhrases = chosen === "ROOT" && from.from !== "copy"
  // A customer-started workflow needs one phrase to be tried or go live (V013),
  // so the screen asks for it rather than calling it optional.
  const phrasesMissing = asksPhrases && phrasesFrom(phrases).length === 0
  const ready = name.trim() !== "" && !phrasesMissing && source.ready && !startFrom.isPending

  return (
    <form
      className={cn(card, "flex w-full max-w-[720px] flex-col")}
      data-testid="new-graph"
      onSubmit={(e) => {
        e.preventDefault()

        if (!ready) return

        startFrom.mutate(
          {
            about: {
              name: name.trim(),
              description,
              phrases: asksPhrases ? phrasesFrom(phrases) : [],
            },
            kind: chosen,
            source: from,
          },
          { onSuccess: (saved) => void navigate(routes.draft(saved.draft.graph_id)) },
        )
      }}
    >
      <div className="flex flex-col gap-4 px-5 py-4.5">
        <div className="flex flex-col gap-1.5">
          <label className="flex flex-col gap-1.5" htmlFor="new-graph-name">
            <span className={label}>Name</span>
            <Input
              id="new-graph-name"
              className="font-regular"
              value={name}
              placeholder="e.g. Report a slow job"
              data-testid="new-graph-name"
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          {clash ? (
            <output className={note.warning} data-testid="new-graph-name-taken">
              <WarningIcon weight="fill" aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
              <span>
                A workflow called “{graphTitle(clash)}” already exists. You can still create this
                one, but a different name helps people tell them apart.
              </span>
            </output>
          ) : null}
        </div>
        <label className="flex flex-col gap-1.5" htmlFor="new-graph-purpose">
          <span className={label}>
            What does it do? <span className="font-regular text-text-tertiary">(optional)</span>
          </span>
          <Textarea
            id="new-graph-purpose"
            className="min-h-0 font-regular"
            rows={2}
            value={description}
            data-testid="new-graph-description"
            placeholder="e.g. Customer reports a slow job; we check it, open a ticket and share its number."
            onChange={(e) => setDescription(e.target.value)}
          />
        </label>
      </div>
      <div className="flex flex-col gap-4 border-t border-border px-5 py-4.5">
        <fieldset className="flex min-w-0 flex-col gap-2.5" data-testid="new-graph-starter">
          <legend className={cn(label, "mb-2.5")}>Who starts it?</legend>
          <RadioGroup
            className="flex flex-wrap gap-2.5"
            aria-label="Started by"
            value={chosen}
            disabled={copied !== undefined}
            onValueChange={(next) => {
              const picked = KINDS.find((k) => k === next)

              if (picked) setKind(picked)
            }}
          >
            {KINDS.map((k) => (
              <label
                key={k}
                className={cn(
                  "flex min-w-[240px] flex-1 cursor-pointer items-start gap-2.5 rounded-md border border-border p-3 text-sm leading-sm text-text-secondary",
                  "has-data-checked:border-primary has-data-checked:bg-primary-subtle",
                  "has-data-disabled:cursor-not-allowed has-data-disabled:opacity-70",
                )}
              >
                <RadioGroupItem
                  value={k}
                  className="mt-0.5"
                  data-testid={`new-graph-starter-${k === "ROOT" ? "customers" : "workflows"}`}
                />
                <span>
                  <strong className="font-semibold text-text">{startedBy(k)}</strong>:{" "}
                  {STARTER_MEANING[k]}
                </span>
              </label>
            ))}
          </RadioGroup>
          {copied ? (
            <span className={hint}>A copy is started the same way as {graphTitle(copied)}.</span>
          ) : null}
        </fieldset>
        {asksPhrases ? (
          <label className="flex flex-col gap-1.5">
            <span className={label}>
              What might a customer say to start it?{" "}
              <span className="font-regular text-text-tertiary">(at least one, one per line)</span>
            </span>
            <Textarea
              className="min-h-0 font-regular"
              rows={3}
              value={phrases}
              data-testid="new-graph-phrases"
              placeholder={"e.g. my job is slow\ntraining has slowed down since morning"}
              onChange={(e) => setPhrases(e.target.value)}
            />
            <span className={hint}>
              These teach the assistant when to start this workflow, and a test chat starts with
              one. You can add more later.
            </span>
          </label>
        ) : null}
      </div>
      <div className="border-t border-border px-5 py-4.5">
        <StartFromPicker
          graphs={graphs.data ?? []}
          onChange={(value, isReady) => setSource({ value, ready: isReady })}
        />
      </div>
      <div className="flex flex-col gap-3 rounded-b-lg border-t border-border bg-subtle px-5 py-3.5">
        <div className="flex items-center justify-end gap-3">
          {phrasesMissing && name.trim() !== "" ? (
            <p
              className="flex-1 text-sm leading-sm text-text-tertiary"
              data-testid="new-graph-needs-phrase"
            >
              Add at least one thing a customer might say to start it.
            </p>
          ) : null}
          <Button type="submit" data-testid="new-graph-create" disabled={!ready}>
            {startFrom.isPending ? "Creating…" : "Create"}
          </Button>
        </div>
        {startFrom.isError ? (
          <ErrorAlert error={startFrom.error} title="Could not create the workflow" />
        ) : null}
      </div>
    </form>
  )
}
