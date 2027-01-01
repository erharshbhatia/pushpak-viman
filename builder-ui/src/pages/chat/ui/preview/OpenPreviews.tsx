import { graphTitleFor as graphTitle } from "@/entities/flow"
import { customerOfWorld, describedCustomers, type DescribedCustomer } from "@/entities/scenario"
import type { GraphOverview, PreviewOptions, PreviewSession } from "@/shared/api/builder/dto"
import { useNow } from "@/shared/hooks/use-now"
import { Button } from "@/shared/ui/button"

import { useEndPreview, usePreviewList } from "../../api/preview-queries"
import {
  servesTarget,
  previewSessionLabel,
  targetOfSession,
  type PreviewChatTarget,
} from "../../model/preview-target"
import { isConnected } from "../../model/test-chat-mode"
import { timeLeft, timeSince } from "../../model/time-words"
import { PreviewRefusal } from "./PreviewRefusal"

/** Who an open test chat talks as: the connected backend, or its test customer by name. */
function openWho(session: PreviewSession, who: DescribedCustomer | null): string {
  if (isConnected(session)) return "Connected backend test · real backend calls"

  return `with ${who ? who.name : "the default test customer"}`
}

/** Open test chats (they outlive the page): continue one of this target, or close any. */
export function OpenPreviews({
  target,
  graphs,
  options,
  onResume,
}: {
  target: PreviewChatTarget
  graphs: readonly GraphOverview[]
  options: PreviewOptions
  onResume: (previewId: string, target: PreviewChatTarget) => void
}) {
  const list = usePreviewList()
  const end = useEndPreview()
  const now = useNow(15_000)

  if (list.isError)
    return <PreviewRefusal error={list.error} title="Could not list the open test chats" />

  const items = list.data?.items ?? []

  if (items.length === 0) return null

  const sorted = items.toSorted(
    (a, b) => Number(servesTarget(b, target)) - Number(servesTarget(a, target)),
  )
  const customers = describedCustomers(options, {})

  return (
    <div
      className="flex flex-col gap-2 rounded-md border border-border bg-gray-25 px-4 py-3"
      data-testid="preview-open-list"
    >
      <h3 className="text-sm leading-[18px] font-semibold text-text">Your open test chats</h3>
      <ul className="flex flex-col gap-2.5">
        {sorted.map((s) => {
          const who = customerOfWorld(customers, s.world)

          return (
            <li
              key={s.preview_id}
              data-testid="preview-open-item"
              title={previewSessionLabel(s)}
              className="flex items-center gap-3 border-t border-border pt-2.5 text-sm leading-sm first:border-t-0 first:pt-0"
            >
              <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                <strong className="font-semibold text-text">
                  ‘{graphTitle(graphs, s.target.graph_id)}’
                  {s.target.kind === "version" ? ` (version ${s.target.version ?? "?"})` : ""}
                </strong>{" "}
                <span className="text-text-tertiary">
                  {openWho(s, who)}, started {timeSince(s.created_at, now)}
                  {s.stale ? " · your draft changed since" : ""} · closes{" "}
                  {timeLeft(s.expires_at, now)} if idle
                </span>
              </span>{" "}
              <span className="flex shrink-0 items-center gap-1.5">
                <Button
                  variant={servesTarget(s, target) ? "default" : "outline"}
                  size="sm"
                  onClick={() => onResume(s.preview_id, targetOfSession(s))}
                >
                  Continue
                </Button>{" "}
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={end.isPending}
                  onClick={() => end.mutate(s.preview_id)}
                >
                  Close
                </Button>
              </span>
            </li>
          )
        })}
      </ul>
      {end.isError && <PreviewRefusal error={end.error} title="Could not close the test chat" />}
    </div>
  )
}
