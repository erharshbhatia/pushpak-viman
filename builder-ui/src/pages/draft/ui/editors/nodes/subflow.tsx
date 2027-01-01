/**
 * SUBGRAPH in plain words: "Ready-made flow" picked by its title,
 * always its latest published version (no version picker; an older pin says "a newer version
 * is available → Use it"); helpers internal to one other flow are hidden (a flow whose
 * interface marks it internal, or a subgraph only one other root graph uses), with "show all".
 * "Give it" lists its inputs in plain words, filled in by themselves; "It gives back" lists
 * its outputs, saved automatically each under its own name.
 */
import { QueryClientContext, useQueries, type UseQueryResult } from "@tanstack/react-query"
import { useContext, useState } from "react"

import { textOf, humanise } from "@/entities/flow"
import { useApi } from "@/shared/api/builder/api-context"
import type { GraphVersion, SubgraphOut } from "@/shared/api/builder/dto"
import { useGraphs, versionQuery } from "@/shared/api/builder/queries"
import { asObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { Checkbox } from "@/shared/ui/checkbox"
import { OptionSelect } from "@/shared/ui/option-select"

import { autoFillInputs } from "../../../model/editors/autofill/auto-inputs"
import { useNodeWriter } from "../../../model/editors/autofill/use-auto-save"
import { useEditorEnv } from "../../../model/editors/env"
import { withOutputSlots } from "../../../model/editors/inline/model"
import * as look from "../../../model/editors/look"
import { flowsUsedBy, internalFlows } from "../../../model/editors/nodes/subflow-uses"
import type { FieldDef, NodeEditorProps } from "../../../model/editors/types"
import { useScope } from "../../values/FieldPicker"
import { FieldsForm } from "../FieldsForm"

/** A SUBGRAPH's ready-made flow, pinned to a version. */
export const FLOW_GRAPH: FieldDef = { kind: "subgraph", path: ["graph"], label: "Ready-made flow" }
/** The inputs a SUBGRAPH passes to its flow. */
export const FLOW_INPUT: FieldDef = {
  kind: "celMap",
  path: ["input"],
  label: "Give it",
  keyLabel: "input",
  keys: { from: "subgraphInputs", graphPath: ["graph"] },
}
/** Where a SUBGRAPH saves its flow's outputs. */
export const FLOW_SAVE_AS: FieldDef = {
  kind: "ctxPath",
  allowWholeContext: true,
  path: ["save_as"],
  label: "Saved as (advanced)",
  help: "ctx: each output is saved under its own name (the default); ctx.<name>: all in one value.",
  advanced: true,
}

const REF = /^([a-z][a-z0-9_]*)@([1-9][0-9]*)$/

/**
 * Root graphs using each subgraph id, from the root versions loaded so far. Module-level, so
 * the query results are combined again only when they change.
 */
function rootUses(
  results: readonly UseQueryResult<GraphVersion>[],
): ReadonlyMap<string, ReadonlySet<string>> {
  const uses = new Map<string, Set<string>>()

  for (const { data } of results) {
    if (!data) continue

    for (const id of flowsUsedBy(data.spec)) {
      const set = uses.get(id) ?? new Set<string>()

      set.add(data.graph_id)
      uses.set(id, set)
    }
  }

  return uses
}

/**
 * Root graphs using each subgraph id, from the latest version of every root graph (read once,
 * as the reason-code suggestions do).
 */
function useRootUses(enabled: boolean): ReadonlyMap<string, ReadonlySet<string>> {
  const api = useApi()
  const graphs = useGraphs()
  const roots = enabled
    ? (graphs.data ?? []).flatMap((g) => {
        if (g.kind !== "ROOT") return []

        const version = Math.max(0, ...g.versions.map((v) => v.version))

        return version > 0 ? [{ id: g.graph_id, version }] : []
      })
    : []

  return useQueries({
    queries: roots.map((g) => {
      const { queryKey, queryFn } = versionQuery({ api, graphId: g.id, version: g.version })

      return { queryKey, queryFn, staleTime: Infinity }
    }),
    combine: rootUses,
  })
}

function OnlineSubflowEditor(props: NodeEditorProps) {
  const uses = useRootUses(true)

  return <SubflowForm {...props} uses={uses} />
}

/** The SUBGRAPH editor: which flow, its inputs and where its outputs go. */
export function SubflowEditor(props: NodeEditorProps) {
  const online = useContext(QueryClientContext) !== undefined

  return online ? <OnlineSubflowEditor {...props} /> : <SubflowForm {...props} uses={new Map()} />
}

function SubflowForm({
  config,
  onChange,
  uses,
}: NodeEditorProps & { uses: ReadonlyMap<string, ReadonlySet<string>> }) {
  const env = useEditorEnv()
  const scope = useScope()
  const write = useNodeWriter(onChange)
  const [showAll, setShowAll] = useState(false)
  const text = typeof config.graph === "string" ? config.graph : ""
  const match = REF.exec(text)
  const graphId = match?.[1] ?? ""
  const latestOf = (id: string) =>
    Math.max(0, ...env.catalog.subgraphs.flatMap((s) => (s.graph_id === id ? [s.version] : [])))
  const pinned = env.catalog.subgraphs.find((s) => s.ref === text)
  const latest = graphId ? latestOf(graphId) : 0
  const hidden = internalFlows({ uses, subgraphs: env.catalog.subgraphs, graphId: env.graphId })
  const byId = new Map<string, SubgraphOut>()

  for (const s of env.catalog.subgraphs) {
    const seen = byId.get(s.graph_id)

    if (!seen || s.version > seen.version) byId.set(s.graph_id, s)
  }

  const offered = [...byId.values()]
    .filter((s) => showAll || !hidden.has(s.graph_id) || s.graph_id === graphId)
    .toSorted((a, b) => a.title.localeCompare(b.title))

  const pick = (id: string, keepInputs = false) => {
    const sub = env.catalog.subgraphs.find((s) => s.graph_id === id && s.version === latestOf(id))

    if (!sub) return

    const input = keepInputs
      ? asObject(config.input)
      : autoFillInputs({ inputs: sub.inputs, current: {}, scope, spec: env.spec })
    const saveAs =
      typeof config.save_as === "string" && config.save_as !== "" ? config.save_as : "ctx"

    write(
      { ...config, graph: sub.ref, input, save_as: saveAs },
      { spec: (spec) => (saveAs === "ctx" ? withOutputSlots(spec, sub.outputs) : spec) },
    )
  }

  return (
    <div className="subflow" data-testid="subflow">
      <div className="field">
        <label className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
          <span className="field-label">{FLOW_GRAPH.label}</span>
          <OptionSelect
            className="w-full font-regular"
            value={byId.has(graphId) ? graphId : ""}
            data-testid="field-graph"
            onValueChange={pick}
            options={[
              { value: "", label: "— pick a flow —" },
              ...offered.map((s) => ({
                value: s.graph_id,
                label: <span title={s.description ?? undefined}>{s.title}</span>,
              })),
            ]}
          />
        </label>
        {hidden.size > 0 && (
          <label className="inline-flex items-center gap-2 text-xs leading-xs text-text-tertiary">
            <Checkbox checked={showAll} onCheckedChange={setShowAll} /> show the helper flows of
            other flows too ({hidden.size})
          </label>
        )}
        {pinned?.description && (
          <div className="text-xs leading-xs text-text-tertiary">{pinned.description}</div>
        )}
        {match && latest > Number(match[2]) && (
          <div className={look.note.warning} data-testid="subflow-newer">
            Uses version {match[2]}; version {latest} is newer.{" "}
            <Button variant="link" size="sm" onClick={() => pick(graphId, true)}>
              Use it
            </Button>
          </div>
        )}
        {text && !match && <div className={look.note.danger}>{text} is not a published flow</div>}
        {match && !pinned && <div className={look.note.warning}>{text} is not published</div>}
      </div>
      {pinned && (
        <FieldsForm
          fields={[FLOW_INPUT]}
          scope={config}
          onChange={(next) => write(next)}
          base={[]}
        />
      )}
      {pinned && pinned.outputs.length > 0 && (
        <div className="field" data-testid="subflow-outputs">
          <span className="field-label">It gives back</span>{" "}
          <span>{pinned.outputs.map((o) => humanise(o.name)).join(", ")}</span>
          <div className="text-xs leading-xs text-text-tertiary">
            {config.save_as === "ctx" || config.save_as === undefined
              ? "Saved for later steps, each under its own name."
              : `Saved together as “${humanise(textOf(config.save_as).replace(/^ctx\.?/, "") || "everything")}”.`}
          </div>
        </div>
      )}
    </div>
  )
}
