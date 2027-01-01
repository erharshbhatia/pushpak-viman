/**
 * The confirmations behind the version actions, with the builder's wording: make a version live
 * (or undo the go-live), retire a version (who still uses it, then a box to tick), and take the
 * workflow offline (nothing is deleted).
 */
import type { UseMutationResult } from "@tanstack/react-query"
import { useState } from "react"

import { graphTitleFor as graphTitle } from "@/entities/flow"
import { useRetire } from "@/entities/release"
import type { Activated, Deactivated, GraphOverview } from "@/shared/api/builder/dto"
import { useGraphs, useVersionCallers, useVersionUsage } from "@/shared/api/builder/queries"
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/shared/ui/alert-dialog"
import { Button } from "@/shared/ui/button"
import { Checkbox } from "@/shared/ui/checkbox"

import { Done, Refusal } from "./notices"

/** A version to make live; `undo` when it goes back from the live one. */
export interface Activation {
  version: number
  undo: boolean
}

/** Closes when the dialog asks to, unless a call is still running. */
function closeUnless(busy: boolean, onClose: () => void) {
  return (open: boolean) => {
    if (!open && !busy) onClose()
  }
}

export function ActivateDialog({
  activation,
  title,
  activate,
  onClose,
}: {
  activation: Activation
  title: string
  activate: UseMutationResult<Activated, Error, number>
  onClose: () => void
}) {
  const { version, undo } = activation

  return (
    <AlertDialog open onOpenChange={closeUnless(activate.isPending, onClose)}>
      <AlertDialogContent data-testid="activate-confirm">
        <AlertDialogHeader>
          <AlertDialogTitle className="text-md leading-md">
            {undo
              ? `Undo the go-live: make version ${version} live again?`
              : `Make version ${version} of ‘${title}’ live?`}
          </AlertDialogTitle>
          <AlertDialogDescription>
            Customers who start a new conversation get version {version}. Anyone already in a
            conversation finishes on the version they started.
          </AlertDialogDescription>
        </AlertDialogHeader>
        {activate.isError ? (
          <Refusal error={activate.error} title="Could not make it live" />
        ) : null}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={activate.isPending} />
          <Button
            data-testid="activate-confirm-yes"
            disabled={activate.isPending}
            onClick={() => activate.mutate(version, { onSuccess: onClose })}
          >
            {undo ? "Yes, undo" : "Yes, make it live"}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

export function TakeOfflineDialog({
  graph,
  title,
  offline,
  onClose,
}: {
  graph: GraphOverview
  title: string
  offline: UseMutationResult<Deactivated, Error, void>
  onClose: () => void
}) {
  return (
    <AlertDialog open onOpenChange={closeUnless(offline.isPending, onClose)}>
      <AlertDialogContent aria-label="Take offline" data-testid="offline-dialog">
        <AlertDialogHeader>
          <AlertDialogTitle className="text-md leading-md">
            Take ‘{title}’ offline?
          </AlertDialogTitle>
          <AlertDialogDescription>
            Customers will no longer be offered this workflow. Anyone already in a conversation
            finishes on version {graph.active}. Nothing is deleted: make a version live to bring it
            back.
          </AlertDialogDescription>
        </AlertDialogHeader>
        {offline.isError ? (
          <Refusal error={offline.error} title="Could not take it offline" />
        ) : null}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={offline.isPending} />
          <Button
            variant="destructive"
            data-testid="offline-confirm-yes"
            disabled={offline.isPending}
            onClick={() => offline.mutate(undefined, { onSuccess: onClose })}
          >
            Yes, take it offline
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

export function RetireDialog({
  graph,
  title,
  version,
  onClose,
}: {
  graph: GraphOverview
  title: string
  version: number
  onClose: () => void
}) {
  const graphs = useGraphs()
  const usage = useVersionUsage(graph.graph_id, version)
  const callers = useVersionCallers({
    graphId: graph.graph_id,
    version,
    enabled: graph.kind === "SUBGRAPH",
  })
  const retire = useRetire(graph.graph_id)
  const [confirmed, setConfirmed] = useState(false)

  const live = (callers.data?.callers ?? []).filter((c) => c.is_active)
  const open = usage.data?.open_traversals ?? 0

  return (
    <AlertDialog open onOpenChange={closeUnless(retire.isPending, onClose)}>
      <AlertDialogContent aria-label={`Retire version ${version}`} data-testid="retire-dialog">
        {/* After retiring, only the result stays. */}
        {retire.isSuccess ? (
          <>
            <AlertDialogTitle className="sr-only">Version {version} is retired</AlertDialogTitle>
            <Done testId="retire-result">
              Version {version} is retired.
              {retire.data.open_traversals > 0
                ? ` ${retire.data.open_traversals} conversation(s) finish on it.`
                : ""}
            </Done>
            <AlertDialogFooter>
              <AlertDialogCancel>Close</AlertDialogCancel>
            </AlertDialogFooter>
          </>
        ) : (
          <>
            <AlertDialogHeader>
              <AlertDialogTitle className="text-md leading-md">
                Retire version {version} of ‘{title}’? It can never be used again.
              </AlertDialogTitle>
              {usage.isPending ? (
                <AlertDialogDescription>Checking who uses it…</AlertDialogDescription>
              ) : null}
              {usage.data ? (
                <AlertDialogDescription data-testid="retire-usage">
                  {usageWords(usage.data.is_active, open)}{" "}
                  <span className="text-text-tertiary">
                    (<span data-testid="open-traversals">{open}</span> open)
                  </span>
                </AlertDialogDescription>
              ) : null}
            </AlertDialogHeader>
            {usage.isError ? (
              <Refusal error={usage.error} title="Could not check who uses it" />
            ) : null}
            {live.length > 0 ? (
              <p
                className="rounded-md border border-warning-border bg-warning-bg px-3 py-2.5 text-sm leading-sm text-warning-text"
                role="alert"
                data-testid="retire-live-callers"
              >
                Live workflows use this version:{" "}
                {live.map((c) => graphTitle(graphs.data ?? [], c.graph_id)).join(", ")}. They keep
                working on it, but no new version of them can choose it.
              </p>
            ) : null}
            <label className="flex items-start gap-2.5 text-sm leading-sm text-text">
              <Checkbox
                className="mt-0.5"
                checked={confirmed}
                onCheckedChange={(checked) => setConfirmed(checked)}
              />
              <span>
                I understand version {version} can never be used again
                {live.length > 0 ? ", and live workflows use it" : ""}.
              </span>
            </label>
            {retire.isError ? <Refusal error={retire.error} title="Could not retire" /> : null}
            <AlertDialogFooter>
              <AlertDialogCancel disabled={retire.isPending} />
              <Button
                variant="destructive"
                disabled={!confirmed || !usage.data || retire.isPending}
                onClick={() => retire.mutate(version)}
              >
                Retire version {version}
              </Button>
            </AlertDialogFooter>
          </>
        )}
      </AlertDialogContent>
    </AlertDialog>
  )
}

function usageWords(isActive: boolean, open: number): string {
  if (isActive) return "It is the live version: make another version live first."

  if (open > 0)
    return `${open} customer conversation${open === 1 ? " is" : "s are"} still on it; they finish on it.`

  return "No customer is in a conversation on it."
}
