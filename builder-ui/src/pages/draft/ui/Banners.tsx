/**
 * The draft editor's banners, under its header: a refused save or
 * discard (the conflict: merge what can be merged, or reload, or overwrite; a stale save is
 * never applied silently), a save merged with someone else's, a newer revision saved elsewhere,
 * a failed call, and fields that do not read.
 */
import {
  CheckCircleIcon,
  WarningCircleIcon,
  WarningIcon,
  XIcon,
  type Icon,
} from "@phosphor-icons/react"
import type { ReactNode } from "react"

import { useSpecNodeNames } from "@/entities/flow"
import { Alert, AlertDescription } from "@/shared/ui/alert"
import { Button } from "@/shared/ui/button"

import { describeConflict } from "../model/merge"
import type { DraftSession } from "../model/session"

/** Who saved: a name, or "someone else" for the local default actor. */
function who(actor: string): string {
  return actor && actor !== "local" ? actor : "someone else"
}

type Tone = "danger" | "warning" | "success"

const ICON = {
  danger: WarningCircleIcon,
  warning: WarningIcon,
  success: CheckCircleIcon,
} as const satisfies Record<Tone, Icon>

/**
 * One banner: an icon, the sentence, and its actions on the right. `alert` announces it at
 * once; `status` (a save merged with someone else's) waits its turn, as an `<output>`.
 */
function Banner({
  tone,
  live,
  testId,
  actions,
  children,
}: {
  tone: Tone
  live?: "alert" | "status"
  testId: string
  actions?: ReactNode
  children: ReactNode
}) {
  const Glyph = ICON[tone]
  const banner = (
    <Alert
      variant={tone}
      bordered
      role={live === "alert" ? "alert" : undefined}
      data-testid={live === "status" ? undefined : testId}
      className="items-center py-2.5 pr-3 *:[svg]:row-span-1 *:[svg]:mt-0"
    >
      <Glyph weight="fill" aria-hidden="true" />
      <AlertDescription className="text-sm leading-sm">{children}</AlertDescription>
      {actions ? (
        <div className="col-start-3 flex flex-wrap items-center justify-end gap-1.5">{actions}</div>
      ) : null}
    </Alert>
  )

  if (live !== "status") return banner

  return (
    <output className="block" data-testid={testId}>
      {banner}
    </output>
  )
}

/** The × that closes a banner. */
function Dismiss({ onClick }: { onClick: () => void }) {
  return (
    <Button
      variant="ghost"
      size="icon-xs"
      aria-label="Dismiss"
      className="text-current"
      onClick={onClick}
    >
      <XIcon aria-hidden="true" />
    </Button>
  )
}

/** The banners for the open draft, each shown only while it applies. */
export function Banners({ session }: { session: DraftSession }) {
  const { conflict, error } = session
  const names = useSpecNodeNames(session.working.spec)

  return (
    <div className="flex flex-col gap-2 px-7 pt-3 empty:hidden">
      {conflict ? <ConflictBanner session={session} names={names} /> : null}
      {!conflict && session.merged ? (
        <Banner
          tone="success"
          live="status"
          testId="merged"
          actions={<Dismiss onClick={session.dismissMerged} />}
        >
          Saved. {who(session.merged.by)} had also saved changes; both changes are kept.
        </Banner>
      ) : null}
      {!conflict && session.newerElsewhere !== null ? (
        <Banner
          tone="warning"
          testId="newer-elsewhere"
          actions={
            <Button variant="outline" size="sm" onClick={() => void session.reload()}>
              Reload it
            </Button>
          }
        >
          Revision {session.newerElsewhere} of this draft was saved elsewhere. Saving now will be
          refused.
        </Banner>
      ) : null}
      {error ? (
        <Banner
          tone="danger"
          live="alert"
          testId="draft-error"
          actions={<Dismiss onClick={session.dismissError} />}
        >
          <span className="font-mono text-xs">{error.code}</span>: {error.detail}
        </Banner>
      ) : null}
      {session.problems.length > 0 ? (
        <Banner tone="danger" testId="problems">
          Not saved while these fields do not read: {session.problems.join("; ")}
        </Banner>
      ) : null}
    </div>
  )
}

/** A save or discard the server refused: what changed, and the ways out. */
function ConflictBanner({
  session,
  names,
}: {
  session: DraftSession
  names: ReadonlyMap<string, string>
}) {
  const conflict = session.conflict

  if (!conflict) return null

  if (!conflict.latest)
    return (
      <Banner
        tone="danger"
        live="alert"
        testId="conflict"
        actions={
          <Button variant="outline" size="sm" onClick={() => void session.reload()}>
            Close it
          </Button>
        }
      >
        <strong className="font-semibold">The draft no longer exists</strong> (discarded or put live
        elsewhere).
      </Banner>
    )

  const by = who(conflict.latest.draft.updated_by)

  if (conflict.merge && conflict.merge.conflicts.length > 0)
    return (
      <Banner
        tone="danger"
        live="alert"
        testId="conflict"
        actions={
          <>
            <Button size="sm" onClick={() => void session.resolve("mine")}>
              Keep mine for these
            </Button>
            <Button variant="outline" size="sm" onClick={() => void session.resolve("theirs")}>
              Keep theirs for these
            </Button>
            <Button variant="outline" size="sm" onClick={() => void session.reload()}>
              Reload theirs (drop all my changes)
            </Button>
          </>
        }
      >
        <strong className="font-semibold">
          Not saved yet: you and {by} changed the same thing.
        </strong>{" "}
        Both changed {conflict.merge.conflicts.map((c) => describeConflict(c, names)).join(", ")}.
        Everything else is merged.
      </Banner>
    )

  return (
    <Banner
      tone="danger"
      live="alert"
      testId="conflict"
      actions={
        <>
          <Button variant="outline" size="sm" onClick={() => void session.reload()}>
            Reload theirs (drop my changes)
          </Button>
          {conflict.action === "save" ? (
            <Button
              variant="outline"
              size="sm"
              className="border-danger-border text-danger-text hover:bg-danger-bg"
              onClick={() => void session.overwrite()}
            >
              Overwrite with mine
            </Button>
          ) : null}
        </>
      }
    >
      <strong className="font-semibold">
        {conflict.action === "save" ? "Not saved" : "Not discarded"}: the draft changed since you
        loaded it.
      </strong>{" "}
      {/* No revisions or codes: who saved it and when. */}
      {by} saved it at {new Date(conflict.latest.draft.updated_at).toLocaleString()}, after you
      opened it.
    </Banner>
  )
}
