/**
 * The diff's "Details for developers": the counts, the selected card's change at field level,
 * then every node, edge and section change by id. Clicking a node or edge focuses its card.
 */
import { CaretRightIcon } from "@phosphor-icons/react"

import type {
  BranchChange,
  DiffCounts,
  EdgeDiff,
  FieldChange,
  GraphDiff,
  NodeDiff,
} from "@/entities/flow"
import { countEdges, countNodes, joinPath, pretty } from "@/entities/flow"
import { cn } from "@/shared/lib/cn"
import { asObject, type JsonObject, type JsonValue } from "@/shared/lib/json"
import { textKeys } from "@/shared/lib/text-keys"

import { KIND_LOOK } from "./look"

const listTitle =
  "pb-0.5 text-xs leading-xs font-medium tracking-[0.04em] text-text-tertiary uppercase"
const row = "flex flex-wrap items-baseline gap-x-2 font-mono text-xs leading-[18px]"
const idButton =
  "rounded-xs border-0 bg-transparent p-0 font-mono text-xs leading-[18px] text-primary hover:underline aria-[current=true]:font-semibold"

export function DeveloperDetails({
  diff,
  a,
  b,
  aLabel,
  bLabel,
  selected,
  onFocus,
}: {
  diff: GraphDiff
  a: JsonObject
  b: JsonObject
  aLabel: string
  bLabel: string
  selected: string | null
  onFocus: (nodeId: string) => void
}) {
  const selectedNode = selected ? diff.nodes.find((n) => n.id === selected) : undefined
  const selectedEdges = selected ? diff.edges.filter((e) => e.source === selected) : []

  return (
    <details data-testid="diff-details" className="group border-t border-border">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-5 py-3.5 text-sm leading-sm font-medium text-text-secondary hover:text-text [&::-webkit-details-marker]:hidden">
        <CaretRightIcon
          aria-hidden="true"
          className="size-3 text-text-tertiary transition-transform duration-120 ease-out group-open:rotate-90"
        />
        Details for developers
      </summary>
      <div className="flex flex-col gap-4 px-5 pb-5">
        <p
          className="font-mono text-xs leading-[18px] text-text-tertiary"
          data-testid="diff-counts"
        >
          Nodes {counts(countNodes(diff))} · edges {counts(countEdges(diff))} ·{" "}
          {diff.sections.length} section{diff.sections.length === 1 ? "" : "s"} changed
        </p>

        {selected && (selectedNode || selectedEdges.length > 0) ? (
          <section
            data-testid="selected-change"
            className="flex flex-col gap-1.5 rounded-md border border-primary-border bg-primary-subtle px-3 py-2.5 text-xs leading-[18px]"
          >
            <h3 className="font-mono font-semibold text-text">
              <code>{selected}</code>
            </h3>
            {selectedNode ? (
              <NodeDetail node={selectedNode} a={a} b={b} aLabel={aLabel} bLabel={bLabel} />
            ) : null}
            {selectedEdges.map((e) => (
              <EdgeItem key={e.label} edge={e} />
            ))}
          </section>
        ) : null}

        {diff.nodes.length > 0 ? (
          <section className="flex flex-col gap-1">
            <h3 className={listTitle}>Nodes</h3>
            <ul className="flex flex-col gap-1">
              {diff.nodes.map((n) => (
                <li key={n.id} className={row} data-testid="node-change">
                  <span className={cn("w-2.5 shrink-0", KIND_LOOK[n.kind].text)}>
                    {KIND_LOOK[n.kind].symbol}
                  </span>
                  <button
                    type="button"
                    className={idButton}
                    onClick={() => onFocus(n.id)}
                    aria-current={selected === n.id}
                  >
                    <code>{n.id}</code>
                  </button>
                  <span className="min-w-0 text-text-tertiary">{nodeSummary(n)}</span>
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        {diff.edges.length > 0 ? (
          <section className="flex flex-col gap-1">
            <h3 className={listTitle}>Edges</h3>
            <ul className="flex flex-col gap-1">
              {diff.edges.map((e) => (
                <li key={`${e.source}.${e.label}`} className={row} data-testid="edge-change">
                  <span className={cn("w-2.5 shrink-0", KIND_LOOK[e.kind].text)}>
                    {KIND_LOOK[e.kind].symbol}
                  </span>
                  <button type="button" className={idButton} onClick={() => onFocus(e.source)}>
                    <code>{e.source}</code>.<code>{e.label}</code>
                  </button>
                  <span className="min-w-0 text-text-tertiary">{edgeSummary(e)}</span>
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        {diff.sections.length > 0 ? (
          <section className="flex flex-col gap-1">
            <h3 className={listTitle}>Sections</h3>
            <ul className="flex flex-col gap-1">
              {diff.sections.map((s) => (
                <li key={s.section} className="flex flex-col gap-1" data-testid="section-change">
                  <span className={row}>
                    <span className={cn("w-2.5 shrink-0", KIND_LOOK[s.kind].text)}>
                      {KIND_LOOK[s.kind].symbol}
                    </span>
                    <code className="text-text">{s.section}</code>
                  </span>
                  <FieldList fields={s.fields} prefix={s.section} />
                </li>
              ))}
            </ul>
          </section>
        ) : null}
      </div>
    </details>
  )
}

/** An added or removed card's spec, or a changed card's type and fields. */
function NodeDetail({
  node,
  a,
  b,
  aLabel,
  bLabel,
}: {
  node: NodeDiff
  a: JsonObject
  b: JsonObject
  aLabel: string
  bLabel: string
}) {
  if (node.kind !== "changed") {
    const spec = asObject(asObject((node.kind === "added" ? b : a).nodes)[node.id])
    const where =
      node.kind === "added" ? `Added in ${bLabel}` : `Removed in ${bLabel} (shown as in ${aLabel})`

    return (
      <>
        <p className="text-text-secondary">
          {where}: {node.type}
        </p>
        <pre className="max-h-72 overflow-auto rounded-sm border border-border bg-surface px-2 py-1.5 font-mono text-xs leading-[18px] text-text">
          {pretty(spec)}
        </pre>
      </>
    )
  }

  return (
    <>
      {node.typeBefore ? (
        <p className="text-text-secondary">
          Type {node.typeBefore} → {node.type}
        </p>
      ) : null}
      {node.edgesOnly ? (
        <p className="text-text-tertiary">Only its edges changed.</p>
      ) : (
        <FieldList fields={node.fields} detailed />
      )}
    </>
  )
}

/** A changed edge of the selected card, with its branches. */
function EdgeItem({ edge }: { edge: EdgeDiff }) {
  return (
    <div className="flex flex-col gap-1">
      <span className={row}>
        <span className={cn("w-2.5 shrink-0", KIND_LOOK[edge.kind].text)}>
          {KIND_LOOK[edge.kind].symbol}
        </span>
        <code className="text-text">edges.{edge.label}</code>
        <span className="text-text-tertiary">{edgeSummary(edge)}</span>
      </span>
      {edge.branches.length > 0 ? (
        <ul className="flex flex-col gap-1 pl-4.5">
          {textKeys(edge.branches, branchSummary).map(([key, br]) => (
            <li key={key} className="flex flex-col gap-1">
              <span className={cn(row, KIND_LOOK[br.kind].text)}>{branchSummary(br)}</span>
              <FieldList fields={br.fields} detailed />
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}

function FieldList({
  fields,
  prefix = "",
  detailed = false,
}: {
  fields: FieldChange[]
  prefix?: string
  detailed?: boolean
}) {
  if (fields.length === 0) return null

  return (
    <ul className="flex flex-col gap-1 pl-4.5">
      {textKeys(fields, (f) => joinPath({ prefix, path: f.path })).map(([key, f]) => (
        <li key={key} className={row}>
          <span className={KIND_LOOK[f.kind].text}>{KIND_LOOK[f.kind].symbol}</span>
          <code className="text-text-secondary">
            {joinPath({ prefix, path: f.path }) || "(value)"}
          </code>
          {detailed || !isBig(f) ? <Values change={f} /> : null}
        </li>
      ))}
    </ul>
  )
}

function Values({ change }: { change: FieldChange }) {
  return (
    <span className="min-w-0 break-words">
      {change.before === undefined ? null : (
        <code className="text-danger-text line-through">{short(change.before)}</code>
      )}
      {change.before !== undefined && change.after !== undefined ? (
        <span className="text-text-tertiary"> → </span>
      ) : null}
      {change.after === undefined ? null : (
        <code className="text-success-text">{short(change.after)}</code>
      )}
    </span>
  )
}

function isBig(change: FieldChange): boolean {
  return short(change.before ?? null).length + short(change.after ?? null).length > 160
}

function short(value: JsonValue): string {
  const text = typeof value === "string" ? value : JSON.stringify(value)

  return text.length > 200 ? `${text.slice(0, 199)}…` : text
}

function counts(c: DiffCounts): string {
  return `+${c.added} −${c.removed} ~${c.changed}`
}

/** "SUBGRAPH → HANDOFF · graph, input", or "edges only". */
function nodeSummary(n: NodeDiff): string {
  const type = n.typeBefore ? `${n.typeBefore} → ${n.type}` : n.type

  if (n.kind !== "changed") return type

  const what = n.edgesOnly ? "edges only" : n.fields.map((f) => f.path || "(value)").join(", ")

  return `${type} · ${what}`
}

function edgeSummary(e: EdgeDiff): string {
  if (e.kind !== "changed") return targets(e.kind === "added" ? e.after : e.before)

  if (e.reordered && e.branches.length === 0) return "branches reordered"

  if (e.branches.length > 0) {
    const n = e.branches.length

    return `${n} branch${n === 1 ? "" : "es"} changed${e.reordered ? ", reordered" : ""}`
  }

  return `${targets(e.before)} → ${targets(e.after)}`
}

function branchWhere(br: BranchChange): string {
  if (br.kind === "added") return `[${br.indexB}]`

  if (br.kind === "removed") return `[${br.indexA}]`

  return `[${br.indexA}]→[${br.indexB}]`
}

function branchSummary(br: BranchChange): string {
  return `${KIND_LOOK[br.kind].symbol} ${branchWhere(br)} to ${br.to ?? "?"}`
}

function targets(value: JsonValue | undefined): string {
  if (typeof value === "string") return value

  if (Array.isArray(value))
    return value
      .map((e) => {
        const to = asObject(e).to

        return typeof to === "string" ? to : "?"
      })
      .join(" | ")

  return ""
}
