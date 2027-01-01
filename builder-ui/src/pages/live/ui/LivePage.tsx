/**
 * `/live`, in the console frame: what customers reach today,
 * in plain words. The live workflows by name, how
 * customers start each (what they say, the main menu), where; workflows that are not live in one
 * line; the main menu as customers see it; the reusable parts in use. Routing by request code sits
 * under "For developers" (mirroring engine/routing, `model/derive`). All from `/v1/builder`
 * (`listGraphs`, `getVersion`, `versionUsage`).
 */
import { useId, useMemo, useState, type ReactNode } from "react"
import { Link } from "react-router-dom"

import { authorChannels, channelLabel } from "@/entities/flow"
import { HelpLink, helpRef, TOPICS } from "@/features/help"
import type { GraphOverview } from "@/shared/api/builder/dto"
import { useGraphs } from "@/shared/api/builder/queries"
import { routes } from "@/shared/config/routes"
import { useSidebarRail } from "@/shared/hooks/use-sidebar-rail"
import { ErrorAlert } from "@/shared/ui/error-details"
import { Loading } from "@/shared/ui/loading"
import { OptionSelect } from "@/shared/ui/option-select"
import {
  PageActions,
  PageDescription,
  PageHeader,
  PageHeading,
  PageTitle,
} from "@/shared/ui/page-header"

import { deriveLive, liveChannels } from "../model/derive"
import { useLiveSpecs } from "../model/use-live-specs"
import { LiveTable } from "./LiveTable"
import { MenuCard } from "./MenuCard"
import { PartsTable } from "./PartsTable"
import { RoutingTable } from "./RoutingTable"

/** The channel the chat page uses. */
const DEFAULT_CHANNEL = "WEB"

export function LivePage() {
  useSidebarRail()

  const graphs = useGraphs()

  if (graphs.isPending)
    return (
      <>
        <Header picker={null} />
        <Loading label="Loading live workflows" />
      </>
    )

  if (graphs.isError)
    return (
      <>
        <Header picker={null} />
        <ErrorAlert error={graphs.error} title="Could not list the graphs" />
      </>
    )

  return <Live graphs={graphs.data} />
}

/** The title with its help, what the page shows, and the channel picker once there is one. */
function Header({ picker }: { picker: ReactNode }) {
  return (
    <PageHeader className="flex-nowrap items-start">
      <PageHeading className="flex-1">
        <div className="flex items-center gap-2">
          <PageTitle>Live workflows</PageTitle>
          <HelpLink
            to={helpRef.topic({ topic: TOPICS.tasks, anchor: "golive" })}
            label="going live"
            testId="help-live"
          />
        </div>
        <PageDescription className="max-w-[860px] leading-sm">
          What customers can reach today. A customer starts a workflow by saying what they want or
          by picking it from the main menu; only workflows with a live version are offered. Try it
          as a customer in{" "}
          <Link to={routes.chat()} className="font-medium text-primary hover:underline">
            Test chat
          </Link>
          .
        </PageDescription>
      </PageHeading>
      {picker ? <PageActions>{picker}</PageActions> : null}
    </PageHeader>
  )
}

function Live({ graphs }: { graphs: readonly GraphOverview[] }) {
  const { specs, pending, error } = useLiveSpecs(graphs)
  const [picked, setPicked] = useState<string | null>(null)
  const channelId = useId()
  // Test-only channels (the test console) are not where customers are.
  const declared = useMemo(() => authorChannels(liveChannels(graphs, specs)), [graphs, specs])
  const fallback =
    declared.includes(DEFAULT_CHANNEL) || declared.length === 0
      ? DEFAULT_CHANNEL
      : (declared[0] ?? DEFAULT_CHANNEL)
  const channel = picked ?? fallback
  const model = useMemo(() => deriveLive({ graphs, specs, channel }), [graphs, specs, channel])
  const live = model.roots.filter((r) => r.active !== null)
  const notLive = model.roots.filter((r) => r.active === null)
  const picker = (
    <label
      htmlFor={channelId}
      className="flex items-center gap-2.5 text-sm leading-[18px] font-medium text-text-secondary"
    >
      Where
      <OptionSelect
        id={channelId}
        aria-label="Channel"
        className="w-[180px]"
        value={channel}
        options={[...new Set([DEFAULT_CHANNEL, ...declared])].map((c) => ({
          value: c,
          label: channelLabel(c),
        }))}
        onValueChange={setPicked}
      />
    </label>
  )

  return (
    <>
      <Header picker={picker} />
      {error ? <ErrorAlert error={error} title="Could not load a version" /> : null}
      {pending ? <Loading /> : null}
      <LiveTable live={live} notLive={notLive} />
      <MenuCard model={model} channel={channel} />
      <PartsTable model={model} graphs={graphs} />
      <RoutingTable model={model} channel={channel} />
    </>
  )
}
