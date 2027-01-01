/**
 * The draft editor's header: where it sits (Workflows / workflow
 * / Your changes), the workflow's name (never its id; the id is a tooltip),
 * whether its changes are live yet, whether they are saved, the actions (Discard draft, Test
 * chat, Run validation, Save draft), and the tabs with the last validation's verdict at the end.
 */
import { CheckIcon } from "@phosphor-icons/react"
import type { ReactNode } from "react"
import { Link, NavLink } from "react-router-dom"

import type { DraftWithEtag } from "@/shared/api/builder/dto"
import { DRAFT_TABS, routes } from "@/shared/config/routes"
import { cn } from "@/shared/lib/cn"
import { shortcutKeys } from "@/shared/lib/shortcut-keys"
import { Badge } from "@/shared/ui/badge"
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/shared/ui/breadcrumb"
import { Button } from "@/shared/ui/button"
import { Kbd } from "@/shared/ui/kbd"

import type { DraftSession } from "../model/session"
import { DRAFT_TAB_LABELS } from "../model/tab-labels"
import { DraftChatButton } from "./DraftChatButton"
import { heading } from "./look"

/** The save shortcut as this machine writes it. */
const SAVE_KEYS = shortcutKeys("S")

/** The header over the draft editor: crumbs, name, badges, actions and the tab row. */
export function EditorHeader({
  graphId,
  title,
  draft,
  session,
  onDiscard,
  verdict,
  statusRef,
}: {
  graphId: string
  /** The workflow's name as the working copy has it. */
  title: string
  draft: DraftWithEtag["draft"]
  session: DraftSession
  /** Asks before discarding. */
  onDiscard: () => void
  /** The last validation run's pill and findings, when there is one. */
  verdict: ReactNode
  /** The spot beside the badges where the open tab shows its status line. */
  statusRef: (element: HTMLElement | null) => void
}) {
  const busy = session.busy !== null

  return (
    <header className="relative z-30 shrink-0 border-b border-border bg-surface">
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3 px-7 pt-5 pb-3.5">
        <div className="flex min-w-0 flex-col gap-2.5">
          <Breadcrumb aria-label="Breadcrumbs">
            <BreadcrumbList>
              <BreadcrumbItem>
                <BreadcrumbLink render={<Link to={routes.library()} />}>Workflows</BreadcrumbLink>
              </BreadcrumbItem>
              <BreadcrumbSeparator />
              <BreadcrumbItem>
                <BreadcrumbLink
                  render={<Link to={routes.graph(graphId)} />}
                  title={`Id: ${graphId}`}
                  data-testid="crumb-graph"
                >
                  {title}
                </BreadcrumbLink>
              </BreadcrumbItem>
              <BreadcrumbSeparator />
              <BreadcrumbItem>
                <BreadcrumbPage>Your changes</BreadcrumbPage>
              </BreadcrumbItem>
            </BreadcrumbList>
          </Breadcrumb>
          <div className="flex flex-wrap items-center gap-2.5">
            <div
              className="flex flex-wrap items-center gap-2.5"
              data-testid="draft-status"
              data-revision={draft.revision}
              data-base-version={draft.base_version ?? ""}
              title={`Id: ${graphId} · revision ${draft.revision}`}
            >
              <h1 className={heading}>{title}</h1>
              {draft.base_version === null ? (
                <Badge variant="brand">Not live yet</Badge>
              ) : (
                <Badge variant="warning">Changes not published yet</Badge>
              )}
            </div>
            <SavedBadge dirty={session.dirty} />
            <span
              ref={statusRef}
              className="text-sm leading-[18px] text-text-tertiary empty:hidden"
            />
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Button
            variant="ghost"
            size="sm"
            className="text-danger-text hover:bg-danger-bg hover:text-danger-text"
            disabled={busy}
            onClick={onDiscard}
          >
            Discard draft
          </Button>
          <span aria-hidden="true" className="h-5 w-px bg-border" />
          <DraftChatButton
            graphId={graphId}
            revision={draft.revision}
            dirty={session.dirty}
            busy={busy || session.problems.length > 0}
            hasUnsavedChanges={session.hasUnsavedChanges}
            save={session.save}
          />
          <Button
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() => void session.validate()}
          >
            {session.busy === "validating" ? "Validating…" : "Run validation"}
          </Button>
          <Button
            size="sm"
            data-testid="save-draft"
            disabled={!session.dirty || busy || session.problems.length > 0}
            onClick={() => void session.save()}
          >
            {session.busy === "saving" ? "Saving…" : "Save draft"}
            <Kbd
              aria-hidden="true"
              className="border-current/30 bg-transparent text-current opacity-80"
            >
              {SAVE_KEYS}
            </Kbd>
          </Button>
        </div>
      </div>
      <div className="flex items-end gap-1 px-5">
        <nav className="flex items-end gap-1" aria-label="Draft editor">
          {DRAFT_TABS.map((tab) => (
            <NavLink
              key={tab}
              to={routes.draft(graphId, tab)}
              end
              className={({ isActive }) =>
                cn(
                  "flex h-9.5 items-center border-b-2 px-2.5 text-sm leading-[18px]",
                  isActive
                    ? "border-primary font-semibold text-text"
                    : "border-transparent font-medium text-text-secondary hover:text-text",
                )
              }
            >
              {DRAFT_TAB_LABELS[tab]}
            </NavLink>
          ))}
        </nav>
        <span className="flex-1" />
        {verdict}
      </div>
    </header>
  )
}

function SavedBadge({ dirty }: { dirty: boolean }) {
  return dirty ? (
    <Badge variant="warning" data-testid="dirty-state">
      <span className="text-warning">●</span> Unsaved changes
    </Badge>
  ) : (
    <Badge variant="neutral" data-testid="dirty-state">
      <CheckIcon aria-hidden="true" className="text-success" />
      Saved
    </Badge>
  )
}
