/**
 * `/connections`, in plain words, in the console frame: the systems workflows can
 * use, read only. One card per installed connector: which system (test copy / real), its
 * address host, whether sign-in details are set (never their value), a "check it answers"
 * probe, what it looks up and changes by the catalog's plain titles, and the workflows that use
 * it by name. Ids, op classes, types and hooks sit under "For developers".
 * `/connections#connector-<id>` scrolls to one card and marks it (the tool picker links there).
 */
import { InfoIcon, PlugsConnectedIcon, WarningCircleIcon } from "@phosphor-icons/react"
import { useQuery } from "@tanstack/react-query"
import { useEffect, useMemo } from "react"
import { useLocation } from "react-router-dom"

import { HelpLink, helpRef, TOPICS } from "@/features/help"
import { useApi } from "@/shared/api/builder/api-context"
import type { Connections, ToolOut } from "@/shared/api/builder/dto"
import { toolsQuery, useGraphs } from "@/shared/api/builder/queries"
import { connectorAnchor } from "@/shared/config/routes"
import { useSidebarRail } from "@/shared/hooks/use-sidebar-rail"
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@/shared/ui/empty"
import { ErrorDetails } from "@/shared/ui/error-details"
import { PageDescription, PageHeader, PageHeading, PageTitle } from "@/shared/ui/page-header"
import { Skeleton } from "@/shared/ui/skeleton"

import { connectionsQuery } from "../api/connections-queries"
import { ConnectionCard } from "./ConnectionCard"
import { DeveloperDetails } from "./DeveloperDetails"

/** Tool titles and input labels by tool name (the catalog), shared with the editors' cache. */
function useToolWords(): ReadonlyMap<string, ToolOut> {
  const api = useApi()
  const tools = useQuery({ ...toolsQuery(api), staleTime: Infinity })

  return useMemo(() => new Map((tools.data ?? []).map((t) => [t.name, t])), [tools.data])
}

export function ConnectionsPage() {
  useSidebarRail()

  const api = useApi()
  const query = useQuery(connectionsQuery(api))

  return (
    <>
      <PageHeader>
        <PageHeading>
          <PageTitle className="flex items-center gap-2">
            Connections{" "}
            <HelpLink to={helpRef.topic({ topic: TOPICS.connections })} label="connections" />
          </PageTitle>
          <PageDescription className="max-w-[720px]" data-testid="connections-intro">
            The systems your workflows can use, and what each one can do. The builder adds a system
            to a workflow when you use one of its actions on a card.
          </PageDescription>
        </PageHeading>
      </PageHeader>
      <div
        role="note"
        className="flex items-center gap-2.5 rounded-md border border-primary-border bg-blue-25 px-3.5 py-2.5"
      >
        <InfoIcon aria-hidden="true" className="size-4 shrink-0 text-primary" />
        <p className="text-sm leading-sm text-gray-700" data-testid="connections-config-note">
          Systems are set up by your administrator on the server; changing them here comes later.
        </p>
      </div>
      {query.isPending ? <LoadingCard /> : null}
      {query.isError ? <LoadError error={query.error} /> : null}
      {query.data ? <ConnectionList data={query.data} /> : null}
    </>
  )
}

function ConnectionList({ data }: { data: Connections }) {
  const { hash } = useLocation()
  const tools = useToolWords()
  const graphs = useGraphs()

  useEffect(() => {
    if (!hash || data.connectors.length === 0) return

    document.getElementById(decodeURIComponent(hash.slice(1)))?.scrollIntoView({ block: "start" })
  }, [hash, data])

  return (
    <>
      {data.connectors.length === 0 ? <NoConnections /> : null}
      {data.connectors.map((connection) => (
        <ConnectionCard
          key={connection.id}
          connection={connection}
          tools={tools}
          graphs={graphs.data ?? []}
          selected={hash === `#${connectorAnchor(connection.id)}`}
        />
      ))}
      <DeveloperDetails data-testid="connections-developers">
        <p>
          This server runs tools for the <strong className="font-medium">{data.target}</strong>{" "}
          environment (operations not ready there are refused). Extension hooks loaded:{" "}
          {data.extension_hooks.length ? data.extension_hooks.join(", ") : "none"}.
        </p>
      </DeveloperDetails>
    </>
  )
}

/** Connections · states: a card's outline while the list loads. */
function LoadingCard() {
  return (
    <div
      aria-busy="true"
      aria-label="Loading the connections"
      className="flex items-center gap-3.5 rounded-lg border border-border bg-surface px-5 py-4.5"
    >
      <Skeleton className="size-[38px] rounded-md" />
      <div className="flex flex-1 flex-col gap-2">
        <Skeleton className="h-3 w-40" />
        <Skeleton className="h-2.5 w-28" />
      </div>
      <Skeleton className="h-8 w-30 rounded-md" />
    </div>
  )
}

function LoadError({ error }: { error: unknown }) {
  return (
    <div role="alert" className="rounded-lg border border-border bg-surface">
      <Empty className="py-9">
        <EmptyHeader className="gap-1.5">
          <EmptyMedia variant="danger">
            <WarningCircleIcon />
          </EmptyMedia>
          <EmptyTitle className="pt-1.5 text-md leading-md">
            Couldn't list the connections
          </EmptyTitle>
          <EmptyDescription>
            <ErrorDetails error={error} />
          </EmptyDescription>
        </EmptyHeader>
      </Empty>
    </div>
  )
}

function NoConnections() {
  return (
    <div className="rounded-lg border border-border bg-surface">
      <Empty className="py-9">
        <EmptyHeader className="gap-1.5">
          <EmptyMedia variant="icon">
            <PlugsConnectedIcon />
          </EmptyMedia>
          <EmptyTitle className="pt-1.5 text-md leading-md">No system is connected</EmptyTitle>
          <EmptyDescription>Your administrator sets systems up on the server.</EmptyDescription>
        </EmptyHeader>
      </Empty>
    </div>
  )
}
