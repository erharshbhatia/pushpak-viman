/**
 * "What happened" in one conversation of a test chat:
 * where the workflow is or how it ended, then every step it went through in plain words — its
 * name (inside which subgraph), what it did ("asked the customer", "waiting", "done",
 * "failed") and why when it failed (`reason` on a visit, when the API has it) — and the
 * systems it called, all against test systems. Each step opens on the canvas, focused.
 *
 * The raw report (`rengine traversal show`: visits, tool calls, decisions, model calls, ids)
 * sits under "Engineering details".
 */
import { XIcon } from "@phosphor-icons/react"
import { Link } from "react-router-dom"

import {
  useToolsByName,
  graphTitleFor as graphTitle,
  humanize,
  nodeName,
  refGraphId,
  storyNodeNameIn as nodeNameIn,
  useNodeVocabulary,
} from "@/entities/flow"
import type { GraphOverview, PreviewSession, PreviewTraversal } from "@/shared/api/builder/dto"
import { cn } from "@/shared/lib/cn"
import type { JsonObject } from "@/shared/lib/json"
import { textKeys } from "@/shared/lib/text-keys"
import { Badge } from "@/shared/ui/badge"
import { Button } from "@/shared/ui/button"

import { usePreviewTraversal } from "../../api/preview-queries"
import { time } from "../../lib/clock-time"
import { exitWords, reasonLabel } from "../../model/business-refusal"
import { canvasPath, worldRefLink } from "../../model/graph-links"
import { isConnected } from "../../model/test-chat-mode"
import { callWords, traversalWords, visitReason, visitWords } from "../../model/traversal-words"
import {
  card,
  error as errorText,
  facts,
  foldSummary,
  link as linkClass,
  muted,
} from "../chat-look"
import { PreviewRefusal } from "./PreviewRefusal"

interface NameOfInput {
  graph: string
  nodeId: string
}

/** "What happened" in one conversation: its state, every step in words, and the systems it called. */
export function TraversalDrawer({
  previewId,
  traversalId,
  session,
  graphs,
  spec,
  onClose,
}: {
  previewId: string
  traversalId: string
  session: PreviewSession | null
  graphs: readonly GraphOverview[]
  /** The target's spec (its own steps' names). */
  spec: JsonObject | null
  onClose: () => void
}) {
  const report = usePreviewTraversal({ previewId, traversalId })
  const vocabulary = useNodeVocabulary()
  const tools = useToolsByName()
  /** A business reason's label for the system the node called. */
  const labelFor = (nodeId: string) => (code: string) => {
    const call = report.data?.tool_calls.find((t) => t.node_id === nodeId)

    return reasonLabel(code, call ? tools.get(call.tool) : undefined)
  }
  const root = session?.installed_as ?? null
  const nameOf = ({ graph, nodeId }: NameOfInput) => {
    const own = graph === root || graph === session?.world.harness
    const name = own ? nodeNameIn({ spec, id: nodeId, vocabulary }) : nodeName(nodeId)

    return own ? name : `${name} (inside ${graphTitle(graphs, refGraphId(graph))})`
  }

  return (
    <aside
      className={cn(
        card,
        "flex max-h-[85vh] w-full flex-col gap-3 overflow-y-auto px-4 py-3.5 text-sm leading-sm xl:w-[400px] xl:shrink-0",
      )}
      aria-label="What happened"
      data-testid="traversal-drawer"
    >
      <div className="flex items-center gap-2">
        <h2 className="flex-1 text-md leading-md font-semibold text-text">What happened</h2>
        <Button
          variant="outline"
          size="sm"
          onClick={() => void report.refetch()}
          disabled={report.isFetching}
        >
          {report.isFetching ? "Reading…" : "Refresh"}
        </Button>
        <Button variant="ghost" size="icon-sm" aria-label="Close what happened" onClick={onClose}>
          <XIcon aria-hidden="true" />
        </Button>
      </div>
      {report.isError && (
        <PreviewRefusal error={report.error} title="Could not read what happened" />
      )}
      {report.isPending && <p className={muted}>Reading…</p>}
      {report.data && (
        <>
          <p data-testid="traversal-status" className="text-text">
            <strong className="font-semibold">
              {traversalWords({
                status: report.data.traversal.status,
                outcome: report.data.traversal.outcome,
              })}
            </strong>
          </p>
          <ol
            className="flex list-decimal flex-col gap-1 pl-5 marker:text-text-tertiary [&_a]:font-medium [&_a]:text-primary [&_a:hover]:underline"
            data-testid="traversal-steps"
          >
            {report.data.visits.map((v) => {
              const reason = v.status === "FAILED" ? visitReason(v, report.data) : null
              const exit =
                v.status !== "YIELDED" && v.status !== "WAITING"
                  ? exitWords(v.edge_label, labelFor(v.node_id))
                  : null

              return (
                <li
                  key={v.seq}
                  className={v.status === "FAILED" ? "text-danger-text" : "text-text"}
                  data-status={v.status}
                >
                  <NodeLink
                    session={session}
                    graph={v.graph}
                    nodeId={v.node_id}
                    testId="traversal-step-link"
                  >
                    {nameOf({ graph: v.graph, nodeId: v.node_id })}
                  </NodeLink>{" "}
                  <span className={muted}>— {visitWords(v.status)}</span>
                  {exit ? <span className={muted}> ({exit})</span> : null}
                  {reason && <div className={errorText}>Why: {reason}</div>}
                </li>
              )
            })}
          </ol>
          <h3 className="text-sm leading-[18px] font-semibold text-text">
            Systems called ({report.data.tool_calls.length})
          </h3>
          {report.data.tool_calls.length === 0 ? (
            <p className={muted}>None.</p>
          ) : (
            <ul className="flex flex-col gap-1" data-testid="traversal-systems">
              {textKeys(report.data.tool_calls, (t) => `${t.at}:${t.tool}`).map(([key, t]) => (
                <li key={key} className="text-text">
                  {tools.get(t.tool)?.title ?? humanize(t.tool)}{" "}
                  <Badge variant="warning">
                    {isConnected(session) ? "connected backend" : "test system"}
                  </Badge>{" "}
                  <span className={muted}>
                    — {callWords({ call: t, report: report.data, label: labelFor(t.node_id) })}
                  </span>
                </li>
              ))}
            </ul>
          )}
          <details data-testid="traversal-details">
            <summary className={foldSummary}>Engineering details</summary>
            <EngineeringReport report={report.data} session={session} traversalId={traversalId} />
          </details>
        </>
      )}
    </aside>
  )
}

/** The engineering tables: small, monospace ids, a line under each row. */
const table =
  "mt-2 w-full border-collapse text-left text-xs leading-xs [&_code]:font-mono [&_td]:border-b [&_td]:border-border [&_td]:px-1 [&_td]:py-0.5 [&_td]:align-top [&_td]:break-words [&_th]:border-b [&_th]:border-border [&_th]:px-1 [&_th]:py-0.5 [&_th]:font-medium [&_th]:whitespace-nowrap [&_th]:text-text-tertiary"

function EngineeringReport({
  report,
  session,
  traversalId,
}: {
  report: PreviewTraversal
  session: PreviewSession | null
  traversalId: string
}) {
  return (
    <>
      <dl className={cn(facts, "mt-2")}>
        <dt>traversal</dt>
        <dd>
          <code>{traversalId}</code>
        </dd>
        <dt>graph</dt>
        <dd>
          <code>{report.traversal.graph}</code>
        </dd>
        <dt>status</dt>
        <dd>{report.traversal.status}</dd>
        <dt>cursor</dt>
        <dd>
          <NodeLink
            session={session}
            graph={report.traversal.graph}
            nodeId={report.traversal.cursor}
          >
            <code>{report.traversal.cursor}</code>
          </NodeLink>
        </dd>
        <dt>outcome</dt>
        <dd>{report.traversal.outcome ?? "—"}</dd>
        {report.traversal.frames.length > 0 && (
          <>
            <dt>frames</dt>
            <dd>
              {report.traversal.frames.map((f) => (
                <div key={`${f.graph}:${f.cursor}`}>
                  <code>{f.graph}</code> at <code>{f.cursor}</code>
                </div>
              ))}
            </dd>
          </>
        )}
      </dl>
      <table className={table} data-testid="traversal-visits">
        <thead>
          <tr>
            <th>#</th>
            <th>node</th>
            <th>type</th>
            <th>status</th>
            <th>edge</th>
          </tr>
        </thead>
        <tbody>
          {report.visits.map((v) => (
            <tr key={v.seq}>
              <td>{v.seq}</td>
              <td style={{ paddingLeft: `${v.depth * 12}px` }}>
                <NodeLink
                  session={session}
                  graph={v.graph}
                  nodeId={v.node_id}
                  testId="traversal-node-link"
                >
                  <code>{v.node_id}</code>
                </NodeLink>
                {v.depth > 0 && <span className={muted}> in {v.graph}</span>}
              </td>
              <td>{v.node_type}</td>
              <td>{v.status}</td>
              <td>
                {v.edge_label ? (
                  <>
                    <code>{v.edge_label}</code>
                    {v.to_node_id ? <> → {v.to_node_id}</> : null}
                  </>
                ) : (
                  "—"
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {report.tool_calls.length > 0 && (
        <table className={table} data-testid="traversal-tools">
          <thead>
            <tr>
              <th>tool</th>
              <th>node</th>
              <th>class</th>
              <th>status</th>
              <th>outcome</th>
            </tr>
          </thead>
          <tbody>
            {textKeys(report.tool_calls, (t) => `${t.at}:${t.tool}`).map(([key, t]) => (
              <tr key={key}>
                <td>
                  <code>{t.tool}</code>{" "}
                  <Badge variant="warning">{isConnected(session) ? "backend" : "mock"}</Badge>
                </td>
                <td>
                  <code>{t.node_id}</code>
                </td>
                <td>{t.op_class}</td>
                <td>{t.status}</td>
                <td>
                  {t.outcome ?? "—"}
                  {t.latency_ms !== null && <span className={muted}> {t.latency_ms} ms</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {report.decisions.length > 0 && (
        <ul
          className="mt-2 flex flex-col gap-1.5 text-xs leading-xs"
          data-testid="traversal-decisions"
        >
          {textKeys(report.decisions, (d) => `${d.decided_at}:${d.node_id}`).map(([key, d]) => (
            <li key={key}>
              <code>{d.node_id}</code> · policy <code>{d.policy_id}</code> · rule{" "}
              <code>{d.matched_rule ?? "—"}</code>
              {d.is_unknown && <Badge variant="neutral">UNKNOWN</Badge>}
              <pre className="mt-1 font-mono text-[11px] leading-[14px] break-words whitespace-pre-wrap text-text-secondary">
                {JSON.stringify(d.outcome)}
              </pre>
            </li>
          ))}
        </ul>
      )}
      {report.model_calls.length > 0 && (
        <table className={table} data-testid="traversal-models">
          <thead>
            <tr>
              <th>at</th>
              <th>purpose</th>
              <th>tier / model</th>
              <th>latency</th>
              <th>stop</th>
            </tr>
          </thead>
          <tbody>
            {textKeys(report.model_calls, (m) => `${m.at}:${m.purpose}`).map(([key, m]) => (
              <tr key={key}>
                <td>{time(m.at)}</td>
                <td>{m.purpose}</td>
                <td>
                  {m.tier} / <code>{m.model}</code>
                </td>
                <td>{m.latency_ms} ms</td>
                <td>{m.stop_reason}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}

/** A node of a world graph, linked to its canvas (focused) when the graph is a stored one. */
function NodeLink({
  graph,
  nodeId,
  session,
  testId,
  children,
}: {
  graph: string
  nodeId: string
  session: PreviewSession | null
  testId?: string
  children: React.ReactNode
}) {
  const link = worldRefLink(graph, session)

  return link ? (
    <Link
      to={canvasPath(link, nodeId)}
      className={linkClass}
      data-testid={testId}
      data-node={nodeId}
    >
      {children}
    </Link>
  ) : (
    <span data-node={nodeId}>{children}</span>
  )
}
