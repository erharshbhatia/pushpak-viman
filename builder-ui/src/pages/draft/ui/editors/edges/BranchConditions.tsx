/**
 * A BRANCH routed by conditions: "If … go to …" rows, reorderable, and "Otherwise go to …",
 * stored as the guarded `next` list. Conditions without a step yet are kept for the author.
 */
import { ArrowDownIcon, ArrowUpIcon, XIcon } from "@phosphor-icons/react"
import { useState } from "react"

import type { OutgoingLabel } from "@/entities/flow"
import { PlainDiagnostic } from "@/entities/flow"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import { Button } from "@/shared/ui/button"

import {
  draftRoutes,
  keepDraftRoutes,
  NEXT,
  readConditionRoutes,
  writeConditionRoutes,
  type ConditionRoute,
  type DraftRoute,
} from "../../../model/editors/edges/branch-model"
import { useEditorEnv } from "../../../model/editors/env"
import * as look from "../../../model/editors/look"
import type { RoutingEditorProps } from "../../../model/editors/types"
import { diagnosticsUnder } from "../../../model/graph/session"
import { ConditionField } from "./ConditionField"
import { CountPreset } from "./CountPreset"
import { EdgesEditor, TargetSelect } from "./EdgesEditor"

interface Row extends ConditionRoute {
  key: number
}

function nextKey(labels: readonly OutgoingLabel[]): string {
  return JSON.stringify(labels.find((g) => g.label === NEXT) ?? null)
}

let lastRowKey = 0

function rowKey(): number {
  return ++lastRowKey
}

function rowsOf(labels: readonly OutgoingLabel[], drafts: readonly DraftRoute[]): Row[] {
  const { routes } = readConditionRoutes(labels)
  const rows: Row[] = []

  for (const r of routes) rows.push({ ...r, key: rowKey() })

  // Unfinished conditions (no step yet) come back after the stored ones.
  for (const d of drafts) rows.push({ when: d.when, to: "", key: rowKey() })

  // A BRANCH opens with one empty "If … go to …" row.
  return rows.length > 0 ? rows : [{ when: "", to: "", key: rowKey() }]
}

/** The conditions mode: if rows in order, then where to go otherwise. */
export function ConditionsView({ nodeId, labels, onEdges, targets }: RoutingEditorProps) {
  const env = useEditorEnv()
  const current = nextKey(labels)
  // `source` is the stored `next` the rows stand for: what was read, or what the rows wrote.
  const [state, setState] = useState(() => ({
    rows: rowsOf(labels, draftRoutes({ graphId: env.graphId, nodeId })),
    source: current,
  }))

  if (state.source !== current) {
    // `next` changed elsewhere (the canvas, undo): read the rows again.
    setState({
      rows: rowsOf(labels, draftRoutes({ graphId: env.graphId, nodeId })),
      source: current,
    })
  }

  const rows = state.rows
  const setRows = (next: Row[]) => setState((s) => ({ ...s, rows: next }))
  const read = readConditionRoutes(labels)

  if (read.irregular) {
    const next = labels.filter((g) => g.label === NEXT)

    return (
      <div data-testid="branch-irregular">
        <div className={look.note.warning}>
          The stored branches can’t be shown as if / otherwise ({read.irregular}); they are shown as
          stored.
        </div>
        <EdgesEditor
          nodeId={nodeId}
          labels={next}
          allowed={[{ label: NEXT, required: true, common: false }]}
          prefixes={[]}
          targets={targets}
          onChange={(edited) => {
            // Put `next` back where it was, so edge order in the saved document stays stable.
            const at = labels.findIndex((g) => g.label === NEXT)
            const others = labels.filter((g) => g.label !== NEXT)

            onEdges([...others.slice(0, at), ...edited, ...others.slice(at)])
          }}
        />
      </div>
    )
  }

  const commit = (nextRows: Row[], otherwise: string) => {
    const out = writeConditionRoutes({ labels, routes: nextRows, otherwise })
    const key = nextKey(out)

    keepDraftRoutes({
      graphId: env.graphId,
      nodeId,
      routes: nextRows.flatMap((r) => (r.to === "" ? [{ when: r.when }] : [])),
    })
    setState({ rows: nextRows, source: key })

    if (key !== current || out.length !== labels.length) onEdges(out)
  }
  const edit = (index: number, change: Partial<ConditionRoute>) =>
    commit(
      rows.map((r, i) => (i === index ? { ...r, ...change } : r)),
      read.otherwise,
    )
  const move = (index: number, delta: -1 | 1) => {
    const to = index + delta

    if (to < 0 || to >= rows.length) return

    const next = [...rows]
    const [moved] = next.splice(index, 1)

    if (moved) next.splice(to, 0, moved)

    commit(next, read.otherwise)
  }
  const storedRoutes = rows.filter((r) => r.to !== "")

  return (
    <div className="branch-conditions" data-testid="branch-conditions">
      <ol className="branch-routes">
        {rows.map((row, index) => {
          const storedAt = storedRoutes.indexOf(row)
          const path = `edges.next[${storedAt < 0 ? index : storedAt}].when`
          const found = storedAt < 0 ? [] : diagnosticsUnder(env.diagnostics, path)

          return (
            <li key={row.key} className="branch-route" data-testid={`branch-route-${index}`}>
              <div className="branch-route-head">
                {index === 0 ? "If" : "Else if"}{" "}
                {index === 0 && (
                  <HelpLink
                    to={helpRef.topic({ topic: TOPICS.edges, anchor: "conditions" })}
                    label="conditions"
                    testId="help-branch-conditions"
                  />
                )}
              </div>
              <ConditionField
                id={`branch-${nodeId}-when-${row.key}`}
                value={row.when}
                onChange={(when) => edit(index, { when })}
                yamlPath={`nodes.${nodeId}.${path}`}
                lead="if"
                testId={`branch-when-${index}`}
              />
              <div className="branch-goto">
                <span>go to</span>
                <TargetSelect
                  label={`condition ${index + 1} target`}
                  context={`condition ${index + 1}`}
                  value={row.to}
                  targets={targets}
                  testId={`branch-route-${index}-target`}
                  onChange={(to) => edit(index, { to })}
                />
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label={`Move condition ${index + 1} up`}
                  disabled={index === 0}
                  onClick={() => move(index, -1)}
                >
                  <ArrowUpIcon aria-hidden="true" />
                </Button>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label={`Move condition ${index + 1} down`}
                  disabled={index === rows.length - 1}
                  onClick={() => move(index, 1)}
                >
                  <ArrowDownIcon aria-hidden="true" />
                </Button>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  aria-label={`Remove condition ${index + 1}`}
                  data-testid={`branch-route-${index}-remove`}
                  onClick={() =>
                    commit(
                      rows.filter((_, i) => i !== index),
                      read.otherwise,
                    )
                  }
                >
                  <XIcon aria-hidden="true" />
                </Button>
              </div>
              {row.to === "" && row.when.trim() !== "" && (
                <div className={look.note.warning} data-testid={`branch-route-${index}-unfinished`}>
                  Not finished: pick where to go. The condition is kept for you until then.
                </div>
              )}
              {row.to === "" && row.when.trim() === "" && (
                <div className="text-text-tertiary">Pick a condition and where to go.</div>
              )}
              {row.to !== "" && row.when.trim() === "" && (
                <div className={look.note.warning}>
                  This condition is empty: finish it, or remove the row.
                </div>
              )}
              {found.map((d) => (
                <div
                  key={`${d.code}:${d.yaml_path}:${d.message}`}
                  className={`check ${d.severity === "error" ? "error" : "warn"}`}
                >
                  <PlainDiagnostic d={d} />
                </div>
              ))}
            </li>
          )
        })}
      </ol>
      <Button
        variant="outline"
        size="sm"
        data-testid="branch-add-condition"
        onClick={() => setRows([...rows, { when: "", to: "", key: rowKey() }])}
      >
        + another condition
      </Button>
      {rows.every((r) => r.when.trim() === "" && r.to === "") && (
        <CountPreset
          onPick={(conditions) =>
            commit(
              conditions.map((when) => ({ when, to: "", key: rowKey() })),
              read.otherwise,
            )
          }
        />
      )}
      <div className="branch-goto branch-otherwise" data-testid="branch-otherwise">
        <span>Otherwise go to</span>
        <TargetSelect
          label="otherwise target"
          value={read.otherwise}
          targets={targets}
          testId="branch-otherwise-target"
          onChange={(to) => commit(rows, to)}
        />
      </div>
      {read.otherwise === "" && (
        <div className={look.note.danger} data-testid="branch-otherwise-missing">
          Pick where to go otherwise (when no condition holds).
        </div>
      )}
    </div>
  )
}
