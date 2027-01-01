import { PlugsConnectedIcon } from "@phosphor-icons/react"
import { useState, type ReactNode } from "react"
import { Link } from "react-router-dom"

import { graphTitle, humanizeId as humanize } from "@/entities/flow"
import type { Connection, GraphOverview, ToolOut } from "@/shared/api/builder/dto"
import { connectorAnchor } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import { Badge } from "@/shared/ui/badge"
import { Button } from "@/shared/ui/button"

import {
  credentialsLabel,
  environmentLabel,
  groupOperations,
  isInEngine,
  usedBy,
  type UseLink,
} from "../model/connections"
import { DeveloperDetails } from "./DeveloperDetails"
import { OperationList, SHOWN_AT_FIRST } from "./OperationList"
import { ProbeButton } from "./ProbeButton"

/** Badge tone by environment: a real system stands out, a copy is marked, built in is quiet. */
function environmentTone(label: string): "warning" | "brand" | "neutral" {
  if (label === "Real system") return "brand"

  return label === "Test copy" || label === "Testing system" ? "warning" : "neutral"
}

interface PluralInput {
  count: number
  one: string
  many: string
}

function plural({ count, one, many }: PluralInput): string {
  return `${count} ${count === 1 ? one : many}`
}

/** One installed connector: what it is, what it does, who uses it. */
export function ConnectionCard({
  connection,
  tools,
  graphs,
  selected,
}: {
  connection: Connection
  tools: ReadonlyMap<string, ToolOut>
  graphs: readonly GraphOverview[]
  selected: boolean
}) {
  const { reads, writes } = groupOperations(connection.operations)
  const uses = usedBy(connection)
  const anchor = connectorAnchor(connection.id)
  const environment = environmentLabel(connection)
  const nameOf = (graphId: string) => {
    const found = graphs.find((g) => g.graph_id === graphId)

    return found ? graphTitle(found) : humanize(graphId)
  }

  return (
    <section
      id={anchor}
      data-testid={`connection-${connection.id}`}
      aria-labelledby={`${anchor}-title`}
      className={cn(
        "flex scroll-mt-6 flex-col overflow-hidden rounded-lg border bg-surface",
        selected ? "selected border-primary ring-3 ring-blue-100" : "border-border",
      )}
    >
      <header className="flex flex-wrap items-center gap-3.5 px-5 py-4.5">
        <span className="flex size-[38px] shrink-0 items-center justify-center rounded-md bg-subtle text-text-secondary">
          <PlugsConnectedIcon aria-hidden="true" className="size-5" />
        </span>
        <div className="flex min-w-0 flex-1 flex-col gap-0.5">
          <div className="flex flex-wrap items-center gap-2">
            <h2
              id={`${anchor}-title`}
              title={connection.id}
              className="text-md leading-md font-semibold text-text"
            >
              {connection.title}
            </h2>
            <Badge
              variant={environmentTone(environment)}
              data-testid={`connection-${connection.id}-env`}
            >
              {environment}
            </Badge>
          </div>
          <p className="text-sm leading-[18px] text-text-tertiary">
            {plural({ count: reads.length, one: "look-up", many: "look-ups" })} ·{" "}
            {plural({ count: writes.length, one: "change", many: "changes" })}
          </p>
        </div>
        <ProbeButton connection={connection} />
      </header>

      <dl className="grid border-y border-border bg-gray-25 md:grid-cols-3">
        <Fact label="Address">
          <span
            data-testid={`connection-${connection.id}-endpoint`}
            className={cn(connection.endpoint && "font-mono")}
          >
            {connection.endpoint ??
              (isInEngine(connection) ? "Part of this system" : "Not reported")}
          </span>
        </Fact>
        <Fact label="Sign-in details">
          <span
            data-testid={`connection-${connection.id}-credentials`}
            className={cn(
              connection.credentials_configured === true && "font-medium text-success-text",
              connection.credentials_configured === false && "font-medium text-danger-text",
            )}
          >
            {credentialsLabel(connection)}
          </span>
        </Fact>
        <Fact label="Used by">{useSummary(uses)}</Fact>
      </dl>

      <div className="flex flex-col border-b border-border md:flex-row md:divide-x md:divide-border">
        <OperationList
          title="Looks up"
          operations={reads}
          connectionId={connection.id}
          tools={tools}
        />
        <OperationList
          title="Changes"
          operations={writes}
          connectionId={connection.id}
          tools={tools}
        />
      </div>

      <UsedBy connectionId={connection.id} uses={uses} nameOf={nameOf} />

      <div className="border-t border-border bg-gray-25 px-5 py-3">
        <DeveloperDetails summary="For developers: id, code, hooks and the types it adds">
          <p>
            Id <code>{connection.id}</code> · code <code>{connection.module}</code>
            {connection.extension_hooks.length > 0 ? (
              <> · hooks {connection.extension_hooks.join(", ")}</>
            ) : null}
          </p>
          <p>
            Types it contributes:{" "}
            {connection.types.length === 0
              ? "none"
              : connection.types.map((name, i) => (
                  <span key={name}>
                    {i > 0 ? ", " : ""}
                    <code>{name}</code>
                  </span>
                ))}
          </p>
        </DeveloperDetails>
      </div>
    </section>
  )
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5 border-border px-5 py-3 not-last:border-b md:not-last:border-r md:not-last:border-b-0">
      <dt className="text-xs leading-xs font-medium text-text-tertiary">{label}</dt>
      <dd className="text-sm leading-[20px] text-text">{children}</dd>
    </div>
  )
}

/** "12 versions · 1 draft · 5 live", leaving out the parts that are zero. */
function useSummary(uses: readonly UseLink[]): string {
  if (uses.length === 0) return "No workflow yet"

  const versions = uses.filter((use) => use.key.startsWith("v:")).length
  const drafts = uses.length - versions
  const live = uses.filter((use) => use.active).length
  const parts = [
    versions ? plural({ count: versions, one: "version", many: "versions" }) : "",
    drafts ? plural({ count: drafts, one: "draft", many: "drafts" }) : "",
    live ? `${live} live` : "",
  ]

  return parts.filter(Boolean).join(" · ")
}

/** Every version and draft that uses the connector, linked to its canvas and to each card. */
function UsedBy({
  connectionId,
  uses,
  nameOf,
}: {
  connectionId: string
  uses: readonly UseLink[]
  nameOf: (graphId: string) => string
}) {
  const [all, setAll] = useState(false)
  const shown = all ? uses : uses.slice(0, SHOWN_AT_FIRST)

  return (
    <section
      className="flex flex-col px-5 pt-4 pb-3"
      data-testid={`connection-${connectionId}-used`}
    >
      <h3 className="flex items-baseline gap-1.5 pb-2">
        <span className="text-base leading-sm font-semibold text-text">Used by</span>
        <span className="text-sm leading-[18px] text-text-tertiary">{uses.length}</span>
      </h3>
      {uses.length === 0 ? (
        <p className="text-sm leading-sm text-text-tertiary">No workflow uses it yet.</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[640px] text-left">
            <thead>
              <tr className="bg-gray-25 text-xs leading-xs font-medium text-text-tertiary">
                <th scope="col" className="w-[280px] rounded-l-sm px-3 py-2 font-medium">
                  Workflow
                </th>
                <th scope="col" className="w-[160px] px-3 py-2 font-medium">
                  Version
                </th>
                <th scope="col" className="rounded-r-sm px-3 py-2 font-medium">
                  Cards that use it
                </th>
              </tr>
            </thead>
            <tbody className="text-sm leading-[20px]">
              {shown.map((use) => (
                <tr key={use.key} className="border-b border-border">
                  <td className="px-3 py-2.5 align-top">
                    <Link
                      to={use.href}
                      data-testid={`used-${connectionId}-${use.key}`}
                      title={use.label}
                      className="font-medium text-primary hover:underline"
                    >
                      {nameOf(use.graphId)}
                    </Link>
                  </td>
                  <td className="px-3 py-2.5 align-top">
                    <span className="inline-flex flex-wrap items-center gap-1.5 text-gray-700">
                      {use.which.charAt(0).toUpperCase() + use.which.slice(1)}
                      {use.active ? (
                        <Badge variant="success" className="h-5 px-1.5 text-[11px]">
                          Live
                        </Badge>
                      ) : null}
                      {use.status === "RETIRED" ? (
                        <Badge variant="muted" className="h-5 px-1.5 text-[11px]">
                          Retired
                        </Badge>
                      ) : null}
                    </span>
                  </td>
                  <td className="px-3 py-2.5 align-top text-text-secondary">
                    {use.nodes.length === 0
                      ? "—"
                      : use.nodes.map((node, i) => (
                          <span key={node.id}>
                            {i > 0 ? ", " : ""}
                            <Link
                              to={node.href}
                              data-testid={`used-${connectionId}-${use.key}-node-${node.id}`}
                              data-node={node.id}
                              className="text-primary hover:underline"
                            >
                              {humanize(node.id)}
                            </Link>
                          </span>
                        ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {uses.length > SHOWN_AT_FIRST ? (
        <Button variant="link" size="sm" className="mt-2.5 ml-3 w-fit" onClick={() => setAll(!all)}>
          {all ? "Show fewer" : `Show all ${uses.length}`}
        </Button>
      ) : null}
    </section>
  )
}
