import { useState } from "react"

import { NOTE_MAX } from "@/entities/release"
import { firstPhrase } from "@/entities/scenario"
import type { JsonObject } from "@/shared/lib/json"
import { Button } from "@/shared/ui/button"
import { Label } from "@/shared/ui/label"
import { Textarea } from "@/shared/ui/textarea"

import { audienceText } from "../../model/go-live"

/** What GoLiveForm needs from the panel: the confirmation's words and the publish action. */
export interface GoLiveFormProps {
  isRoot: boolean
  title: string
  spec: JsonObject
  pending: boolean
  onGoLive: (live: boolean, note: string) => void
}

/**
 * The "What changed?" note and the go-live buttons with their confirmation. The note's
 * keystrokes stay in here so typing does not re-render the gate checklist above it.
 */
export function GoLiveForm({ isRoot, title, spec, pending, onGoLive }: GoLiveFormProps) {
  const [note, setNote] = useState("")
  const [confirming, setConfirming] = useState<"live" | "ready" | null>(null)

  return (
    <>
      <Label className="flex-col items-stretch gap-1.5 border-t border-border pt-4">
        <span>
          What changed?{" "}
          <span className="font-regular text-text-tertiary">
            (a short note for the version history)
          </span>
        </span>
        <Textarea
          className="min-h-0 max-w-[640px] font-regular"
          aria-label="What changed"
          rows={2}
          maxLength={NOTE_MAX}
          value={note}
          placeholder="e.g. Clearer message when a ticket is opened"
          onChange={(e) => setNote(e.target.value)}
        />
      </Label>
      {confirming === null ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            data-testid="go-live"
            disabled={pending || !note.trim()}
            title={note.trim() ? undefined : "Write what changed first"}
            onClick={() => setConfirming("live")}
          >
            {isRoot ? "Go live…" : "Make available…"}
          </Button>
          {isRoot && (
            <Button
              variant="outline"
              size="sm"
              data-testid="save-ready"
              disabled={pending || !note.trim()}
              onClick={() => setConfirming("ready")}
            >
              Save as a ready version (not live)…
            </Button>
          )}
        </div>
      ) : (
        <div
          className="flex flex-col gap-1.5 rounded-lg border border-primary-border bg-primary-subtle px-4 py-3.5 text-sm leading-sm text-gray-700 [&>strong]:text-base [&>strong]:font-semibold [&>strong]:text-text"
          role="alertdialog"
          aria-label="Confirm"
          data-testid="go-live-confirm"
        >
          {confirming === "live" && isRoot ? (
            <>
              <strong>Make ‘{title}’ live?</strong>
              <span>{audienceText(firstPhrase(spec))}</span>
              <span className="text-text-secondary">
                Anyone already in a conversation finishes on the version they started. You can undo
                this from the workflow’s page.
              </span>
            </>
          ) : null}
          {confirming === "live" && !isRoot ? (
            <>
              <strong>Make this version of ‘{title}’ available to other workflows?</strong>
              <span className="text-text-secondary">
                Workflows that use it keep their current version until they are changed.
              </span>
            </>
          ) : null}
          {confirming === "ready" ? (
            <>
              <strong>Save a ready version of ‘{title}’ without going live?</strong>
              <span className="text-text-secondary">
                Customers keep getting the live version. You can make it live later.
              </span>
            </>
          ) : null}
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              data-testid="go-live-confirm-yes"
              disabled={pending}
              onClick={() => onGoLive(confirming === "live", note)}
            >
              {confirmLabel({ pending, live: confirming === "live", isRoot })}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              className="bg-transparent"
              disabled={pending}
              onClick={() => setConfirming(null)}
            >
              Cancel
            </Button>
          </div>
        </div>
      )}
    </>
  )
}

interface ConfirmLabelInput {
  pending: boolean
  live: boolean
  isRoot: boolean
}

/** The confirmation's yes button: working, else what saying yes does. */
function confirmLabel({ pending, live, isRoot }: ConfirmLabelInput): string {
  if (pending) return "Working…"

  if (!live) return "Yes, save it"

  return isRoot ? "Yes, go live" : "Yes, make it available"
}
