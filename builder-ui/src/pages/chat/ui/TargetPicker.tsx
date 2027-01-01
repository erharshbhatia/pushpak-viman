/**
 * Pick what the test chat talks to: any stored version of any graph — root or subgraph, active or
 * not, retired too — or a graph's draft, both in a preview session, or the live workflows.
 */

import { useId } from "react"

import { graphTitle, humanize } from "@/entities/flow"
import type { GraphOverview } from "@/shared/api/builder/dto"
import {
  defaultTestTarget,
  ORCHESTRATOR,
  TARGET_KIND_LABELS,
  TARGET_KINDS,
  type ChatTarget,
  type ChatTargetKind,
} from "@/shared/config/chat-target"
import { cn } from "@/shared/lib/cn"
import { isOneOf } from "@/shared/lib/guards"
import { OptionSelect, type SelectOption } from "@/shared/ui/option-select"

import { card } from "./chat-look"

const select = "text-sm"

/** The version a version target starts on: the live one, else the newest. */
const latest = (g: GraphOverview) => g.active ?? Math.max(...g.versions.map((v) => v.version))

/** Picks what the test chat talks to. */
export function TargetPicker({
  target,
  graphs,
  ready,
  onChange,
}: {
  target: ChatTarget
  /** Every graph, root and subgraph. */
  graphs: readonly GraphOverview[]
  /** The graph list has loaded. */
  ready: boolean
  onChange: (target: ChatTarget) => void
}) {
  const kindId = useId()

  // On the live workflows no graph is picked: choosing a test chat starts from the first live one.
  const graphId =
    target.kind === "orchestrator" ? (defaultTestTarget(graphs)?.graphId ?? "") : target.graphId
  const choices = target.kind === "draft" ? graphs.filter((g) => g.draft_revision !== null) : graphs
  const graph =
    graphs.find((g) => g.graph_id === graphId) ??
    choices.find((g) => g.kind === "ROOT") ??
    choices[0] ??
    null
  const versions = graph ? graph.versions.toSorted((a, b) => b.version - a.version) : []
  // Workflows by name; ids and revisions never show. A target's graph or version missing
  // from the lists still shows, first.
  const graphOptions: SelectOption[] = choices.map((g) => ({
    value: g.graph_id,
    label: (
      <span
        title={g.graph_id}
      >{`${graphTitle(g)}${g.kind === "SUBGRAPH" ? " (reusable part)" : ""}`}</span>
    ),
  }))

  if (!choices.some((g) => g.graph_id === graphId))
    graphOptions.unshift({ value: graphId, label: humanize(graphId) })

  const versionOptions: SelectOption[] = versions.map((v) => ({
    value: String(v.version),
    label: `version ${v.version}${graph?.active === v.version ? " (live)" : ""}${v.status === "RETIRED" ? " (retired)" : ""}`,
  }))

  if (target.kind === "version" && !versions.some((v) => v.version === target.version))
    versionOptions.unshift({ value: String(target.version), label: `version ${target.version}` })

  const pickKind = (kind: ChatTargetKind) => {
    if (kind === "orchestrator") onChange(ORCHESTRATOR)
    else if (kind === "version" && graph) {
      const version = latest(graph)

      if (Number.isFinite(version)) onChange({ kind, graphId: graph.graph_id, version })
    } else if (kind === "draft") {
      const withDraft =
        graph?.draft_revision !== null ? graph : graphs.find((g) => g.draft_revision !== null)
      const id = withDraft?.graph_id ?? graph?.graph_id

      if (id) onChange({ kind, graphId: id })
    }
  }
  const pickGraph = (id: string) => {
    const next = graphs.find((g) => g.graph_id === id)

    if (!next) return

    if (target.kind === "version") {
      const version = latest(next)

      if (Number.isFinite(version)) onChange({ kind: "version", graphId: id, version })
    } else if (target.kind === "draft") onChange({ kind: "draft", graphId: id })
  }

  return (
    <div
      className={cn(card, "flex flex-wrap items-center gap-2.5 px-4 py-3")}
      data-testid="chat-target"
    >
      <label
        htmlFor={kindId}
        className="flex items-center gap-2.5 text-sm leading-[18px] font-medium text-text-secondary"
      >
        Chat
        <OptionSelect
          id={kindId}
          aria-label="Chat target"
          // A version or draft target names a graph: wait for the list.
          disabled={!ready}
          value={target.kind}
          size="sm"
          className={cn("w-[300px]", select)}
          options={TARGET_KINDS.map((kind) => ({ value: kind, label: TARGET_KIND_LABELS[kind] }))}
          onValueChange={(kind) => {
            if (isOneOf(TARGET_KINDS, kind)) pickKind(kind)
          }}
        />
      </label>
      {target.kind !== "orchestrator" && (
        <OptionSelect
          aria-label="Graph"
          value={target.graphId}
          size="sm"
          className={cn("w-[280px]", select)}
          options={graphOptions}
          onValueChange={pickGraph}
        />
      )}
      {target.kind === "version" && (
        <OptionSelect
          aria-label="Version"
          value={String(target.version)}
          size="sm"
          className={cn("w-[180px]", select)}
          options={versionOptions}
          onValueChange={(next) => onChange({ ...target, version: Number(next) })}
        />
      )}
    </div>
  )
}
