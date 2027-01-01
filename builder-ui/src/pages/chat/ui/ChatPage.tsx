/**
 * `/chat?target=…`: talk to a workflow as a customer would, with a trace of every turn. The target
 * is any stored version or a draft, in a preview session on mock systems, or the live workflows
 * (`target=orchestrator`). `&preview=<id>` names the running preview (a reload resumes it); `&go=1`
 * starts one at once with the defaults ("Chat with this"). Like the canvas pages, it opens with the sidebar as its icon rail.
 */
import { useMemo } from "react"
import { Link, useSearchParams } from "react-router-dom"

import { HelpLink, helpRef, TOPICS } from "@/features/help"
import { PreviewChat, type PreviewPlace } from "@/pages/chat/ui/preview/PreviewChat"
import { TargetPicker } from "@/pages/chat/ui/TargetPicker"
import { useGraphs } from "@/shared/api/builder/queries"
import {
  defaultTestTarget,
  ORCHESTRATOR,
  parseTarget,
  targetQuery,
  type ChatTarget,
} from "@/shared/config/chat-target"
import { routes } from "@/shared/config/routes"
import { useSidebarRail } from "@/shared/hooks/use-sidebar-rail"
import { ErrorAlert } from "@/shared/ui/error-details"
import { PageDescription, PageHeader, PageHeading, PageTitle } from "@/shared/ui/page-header"

import { isPreviewTarget } from "../model/preview-target"
import { LiveChat } from "./LiveChat"

export function ChatPage() {
  const [params, setParams] = useSearchParams()
  const graphs = useGraphs()

  useSidebarRail()

  // Nothing complete chosen: a test chat with the named workflow, else the first live one. Backend tests require Start.
  const named = params.get("graph")
  const fallback = useMemo(() => {
    const all = graphs.data ?? []

    return defaultTestTarget(all.filter((g) => g.graph_id === named)) ?? defaultTestTarget(all)
  }, [graphs.data, named])
  const asked = params.has("target") || params.has("graph") ? parseTarget(params) : null
  // A link that names a version or draft but not all of it opens the fallback, never the live chat.
  const live = params.get("target") === ORCHESTRATOR.kind
  const target = asked && isPreviewTarget(asked) ? asked : fallback
  const key = target ? targetQuery(target) : ""
  const previewId = params.get("preview")
  const autostart = params.get("go") === "1"

  const pick = (next: ChatTarget) =>
    setParams(new URLSearchParams(targetQuery(next)), { replace: true })
  const place = ({ target: next, previewId: id }: PreviewPlace) => {
    const query = new URLSearchParams(targetQuery(next))

    if (id) query.set("preview", id)

    setParams(query, { replace: true })
  }

  return (
    <>
      <PageHeader>
        <PageHeading>
          <div className="flex items-center gap-2">
            <PageTitle>Test chat</PageTitle>
            <HelpLink
              to={helpRef.topic({ topic: TOPICS.tasks, anchor: "try" })}
              label="test chats"
              testId="help-chat"
            />
          </div>
          <PageDescription className="max-w-[1100px] leading-sm" data-testid="chat-intro">
            Chat as a customer to try a workflow. The setup tells you whether it uses backend APIs
            or simulated systems. Backend tests start only when you press Start and do not publish
            your changes. You can also chat with the live workflows; see{" "}
            <Link to={routes.live()} className="font-medium text-primary hover:underline">
              Live workflows
            </Link>{" "}
            for what customers can reach today.
          </PageDescription>
        </PageHeading>
      </PageHeader>
      {live || target ? (
        <TargetPicker
          target={live ? ORCHESTRATOR : (target ?? ORCHESTRATOR)}
          graphs={graphs.data ?? []}
          ready={graphs.isSuccess}
          onChange={pick}
        />
      ) : null}
      {graphs.isError ? (
        <ErrorAlert error={graphs.error} title="Could not list the graphs (links in the trace)" />
      ) : null}
      {live ? <LiveChat graphs={graphs.data ?? []} /> : null}
      {live || target ? null : (
        <p className="text-sm leading-sm text-text-secondary">Loading the workflows…</p>
      )}
      {target && !live ? (
        <PreviewChat
          key={key}
          target={target}
          graphs={graphs.data ?? []}
          previewId={previewId}
          autostart={autostart && !previewId}
          onPlace={place}
        />
      ) : null}
    </>
  )
}
