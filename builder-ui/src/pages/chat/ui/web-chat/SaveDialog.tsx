/**
 * Save & share: saves a chat under a name and gives its view-only link. Saving again moves the
 * link on to the latest message; the link itself never changes.
 */
import { useState, type FormEvent } from "react"

import { shortDate } from "@/entities/flow"
import { Button } from "@/shared/ui/button"
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/shared/ui/dialog"
import { ErrorAlert } from "@/shared/ui/error-details"
import { Field, FieldDescription, FieldLabel } from "@/shared/ui/field"
import { Input } from "@/shared/ui/input"

import type { SavedChat, SaveRequest } from "../../api/chat"
import { useSaveChat } from "../../api/history-queries"
import { isBehind, messageCount } from "../../model/history/words"
import { note } from "../chat-look"
import { ShareLink } from "./ShareLink"

/** The longest name the engine takes. */
export const MAX_NAME = 120

interface SaveFormProps {
  conversationId: string
  /** The chat's save, when it has one. */
  saved: SavedChat | null
  /** The messages the chat holds now. */
  messages: number
  onSaved?: (saved: SavedChat) => void
}

export function SaveDialog({
  open,
  onOpenChange,
  ...form
}: SaveFormProps & { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-[560px]">
        {/* Mounted only while the dialog shows, so each opening starts fresh. */}
        <SaveForm key={form.conversationId} {...form} />
      </DialogContent>
    </Dialog>
  )
}

function SaveForm({ conversationId, saved, messages, onSaved }: SaveFormProps) {
  const save = useSaveChat()
  const current = save.data ?? saved
  const [name, setName] = useState(saved?.name ?? "")

  const submit = (event: FormEvent) => {
    event.preventDefault()

    const request: SaveRequest = { conversation_id: conversationId }
    const typed = name.trim()

    // Left out, the chat keeps its name, or is named after what the customer last said.
    if (typed && typed !== current?.name) request.name = typed

    save.mutate(request, {
      onSuccess: (answer) => {
        setName(answer.name)
        onSaved?.(answer)
      },
    })
  }

  return (
    <form onSubmit={submit} className="contents">
      <DialogHeader>
        <DialogTitle>Save &amp; share</DialogTitle>
        <DialogDescription>
          The chat is kept under Live web chat with a view-only link. The link shows the words up to
          the last save, not how the replies were decided. It opens only on this computer, because
          there is no sign-in.
        </DialogDescription>
      </DialogHeader>
      <DialogBody>
        <Field>
          <FieldLabel htmlFor="saved-chat-name">Name</FieldLabel>
          <Input
            id="saved-chat-name"
            autoComplete="off"
            maxLength={MAX_NAME}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          {current ? null : (
            <FieldDescription>
              Leave it empty to name the chat after the customer’s last message.
            </FieldDescription>
          )}
        </Field>
        {save.isError && <ErrorAlert error={save.error} title="Could not save the chat" />}
        {current && (
          <>
            <output
              data-testid="save-state"
              className={isBehind({ saved: current, messages }) ? note.warning : note.success}
            >
              Saved {shortDate(current.updated_at)}: the link shows {messageCount(current.messages)}
              {isBehind({ saved: current, messages })
                ? `, and the chat now has ${messages}. Save again to include the new ones.`
                : "."}
            </output>
            <ShareLink token={current.share_token} />
          </>
        )}
      </DialogBody>
      <DialogFooter>
        <DialogClose render={<Button variant="outline" />}>Close</DialogClose>
        <Button type="submit" loading={save.isPending}>
          {current ? "Save again" : "Save"}
        </Button>
      </DialogFooter>
    </form>
  )
}
