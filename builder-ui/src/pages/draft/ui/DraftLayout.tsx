/**
 * `/graphs/:graphId/draft`, in the console frame. Loads
 * the draft and the catalog; with no draft, offers to start one (`NoDraft`). With one, it holds
 * the working session and shows the tabs (Canvas | Settings | Tests | Go live) under one header:
 * whether the changes are live and saved, Save (`If-Match`), Validate, Discard, the banners (a
 * stale save is never applied silently), the findings (each node finding opens that node), and
 * a guard against leaving with unsaved changes. A canvas page: the sidebar shows as its icon
 * rail. The tabs keep the builder's look (a `.builder-legacy` island) until they move over.
 */
import { useMemo, useState } from "react"
import { Outlet, useBlocker, useLocation, useNavigate } from "react-router-dom"

import { useCatalog, graphTitle, specHeader } from "@/entities/flow"
import type { BuilderCatalog } from "@/entities/flow"
import { DraftSaveContext } from "@/pages/draft/model/draft-session"
import type { DraftWithEtag } from "@/shared/api/builder/dto"
import { routes } from "@/shared/config/routes"
import { useEventListener } from "@/shared/hooks/use-event-listener"
import { useGraphId } from "@/shared/hooks/use-graph-id"
import { useHotkey } from "@/shared/hooks/use-hotkey"
import { useSidebarRail } from "@/shared/hooks/use-sidebar-rail"
import { ErrorAlert } from "@/shared/ui/error-details"
import { PageSkeleton } from "@/shared/ui/page-skeleton"

import { useDraft } from "../api/draft-queries"
import type { DraftContext } from "../model/context"
import { useDraftSession } from "../model/session"
import { Banners } from "./Banners"
import { DiscardDialog, LeaveGuard } from "./DraftDialogs"
import { EditorHeader } from "./EditorHeader"
import { NoDraft } from "./NoDraft"
import { ValidationPanel } from "./ValidationPanel"

/** The draft editor route: loads the draft and the catalog, then shows the editor or a start screen. */
export function DraftLayout() {
  const graphId = useGraphId()
  const draft = useDraft(graphId)
  const catalog = useCatalog()

  useSidebarRail()

  if (draft.isError)
    return (
      <div className="p-10">
        <ErrorAlert error={draft.error} title="Could not load the draft" />
      </div>
    )

  if (catalog.isError)
    return (
      <div className="p-10">
        <ErrorAlert error={catalog.error} title="Could not load the catalog" />
      </div>
    )

  if (draft.isPending || catalog.isPending)
    return (
      <div className="p-10">
        <PageSkeleton label="Loading the draft…" />
      </div>
    )

  if (draft.data === null) return <NoDraft graphId={graphId} />

  // A new draft generation (discarded and started again) is a new session.
  return (
    <DraftEditor
      key={`${graphId}@${draft.data.draft.created_at}`}
      graphId={graphId}
      loaded={draft.data}
      catalog={catalog.data}
    />
  )
}

function DraftEditor({
  graphId,
  loaded,
  catalog,
}: {
  graphId: string
  loaded: DraftWithEtag
  catalog: BuilderCatalog
}) {
  const session = useDraftSession(graphId, loaded)
  const navigate = useNavigate()
  const location = useLocation()
  const draftRoot = routes.draft(graphId)
  const [confirmDiscard, setConfirmDiscard] = useState(false)
  // Where the open tab puts its status line in the header (the canvas tab's "37 steps").
  const [statusSlot, setStatusSlot] = useState<HTMLElement | null>(null)

  // Leaving the draft editor (not switching tabs) with unsaved changes asks first.
  const blocker = useBlocker(
    ({ nextLocation }) =>
      !nextLocation.pathname.startsWith(draftRoot) && session.hasUnsavedChanges(),
  )

  useEventListener({
    target: "window",
    type: "beforeunload",
    handler: (event) => event.preventDefault(),
    enabled: session.dirty,
  })

  // Ctrl/Cmd+S saves.
  const { save } = session

  useHotkey({ key: "s", handler: () => void save() })

  // One object while nothing in it changed, so the tabs under the outlet don't redraw for nothing.
  const context = useMemo<DraftContext>(
    () => ({ graphId, draft: session.server, catalog, session, statusSlot }),
    [graphId, session, catalog, statusSlot],
  )
  const { draft } = session.server
  const title = graphTitle({
    graph_id: graphId,
    title: textOf(specHeader(session.working.spec).stored.title),
  })
  const openNode = (nodeId: string, field?: readonly (string | number)[]) => {
    session.requestFocus(nodeId, field)

    if (location.pathname !== draftRoot) void navigate(draftRoot)
  }
  const openSettings = () => void navigate(routes.draft(graphId, "settings"))

  return (
    <div className="flex h-svh min-h-0 flex-col">
      <EditorHeader
        graphId={graphId}
        title={title}
        draft={draft}
        session={session}
        onDiscard={() => setConfirmDiscard(true)}
        statusRef={setStatusSlot}
        verdict={
          session.validation ? (
            <ValidationPanel
              session={session}
              onOpenNode={openNode}
              onOpenSettings={openSettings}
            />
          ) : null
        }
      />
      <Banners session={session} />
      <div className="builder-legacy relative isolate min-h-0 flex-1 overflow-auto">
        <DraftSaveContext.Provider value={session}>
          <Outlet context={context} />
        </DraftSaveContext.Provider>
      </div>
      <DiscardDialog
        open={confirmDiscard}
        onClose={() => setConfirmDiscard(false)}
        onDiscard={() => {
          setConfirmDiscard(false)
          void session.discard()
        }}
      />
      <LeaveGuard
        open={blocker.state === "blocked"}
        onStay={() => blocker.reset?.()}
        onLeave={() => blocker.proceed?.()}
      />
    </div>
  )
}

function textOf(value: unknown): string {
  return typeof value === "string" ? value : ""
}
