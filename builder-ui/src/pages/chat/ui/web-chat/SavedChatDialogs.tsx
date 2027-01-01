/** Rename a saved chat, or delete it once the author agrees that its link stops working. */
import { useState, type FormEvent } from "react"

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
import {
  Dialog,
  DialogBody,
  DialogClose,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/shared/ui/dialog"
import { ErrorAlert } from "@/shared/ui/error-details"
import { Field, FieldLabel } from "@/shared/ui/field"
import { Input } from "@/shared/ui/input"

import type { SavedChat } from "../../api/chat"
import { useDeleteSavedChat, useRenameSavedChat } from "../../api/history-queries"
import { MAX_NAME } from "./SaveDialog"

/** The dialog open on a saved chat. */
export interface SavedChatAction {
  kind: "rename" | "delete"
  chat: SavedChat
}

export function SavedChatDialogs({
  action,
  onClose,
  onDeleted,
}: {
  action: SavedChatAction | null
  onClose: () => void
  onDeleted?: () => void
}) {
  // The last chat's words stay in a dialog while it fades out.
  const [shown, setShown] = useState(action)

  if (action && action !== shown) setShown(action)

  const chat = shown?.chat

  return (
    <>
      <Dialog open={action?.kind === "rename"} onOpenChange={(open) => !open && onClose()}>
        <DialogContent>{chat && <RenameForm chat={chat} onDone={onClose} />}</DialogContent>
      </Dialog>
      <AlertDialog open={action?.kind === "delete"} onOpenChange={(open) => !open && onClose()}>
        <AlertDialogContent>
          {chat && (
            <DeleteQuestion
              chat={chat}
              onDone={() => {
                onClose()
                onDeleted?.()
              }}
            />
          )}
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}

function RenameForm({ chat, onDone }: { chat: SavedChat; onDone: () => void }) {
  const rename = useRenameSavedChat()
  const [name, setName] = useState(chat.name)
  const typed = name.trim()

  const submit = (event: FormEvent) => {
    event.preventDefault()

    if (typed) rename.mutate({ id: chat.id, name: typed }, { onSuccess: onDone })
  }

  return (
    <form onSubmit={submit} className="contents">
      <DialogHeader>
        <DialogTitle>Rename the chat</DialogTitle>
      </DialogHeader>
      <DialogBody>
        <Field>
          <FieldLabel htmlFor="rename-saved-chat">Name</FieldLabel>
          <Input
            id="rename-saved-chat"
            autoComplete="off"
            maxLength={MAX_NAME}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        </Field>
        {rename.isError && <ErrorAlert error={rename.error} title="Could not rename the chat" />}
      </DialogBody>
      <DialogFooter>
        <DialogClose render={<Button variant="outline" />}>Cancel</DialogClose>
        <Button type="submit" disabled={!typed} loading={rename.isPending}>
          Rename
        </Button>
      </DialogFooter>
    </form>
  )
}

function DeleteQuestion({ chat, onDone }: { chat: SavedChat; onDone: () => void }) {
  const remove = useDeleteSavedChat()

  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle>Delete “{chat.name}”?</AlertDialogTitle>
        <AlertDialogDescription>
          Its link stops working for good. The conversation itself stays under Conversations.
        </AlertDialogDescription>
      </AlertDialogHeader>
      {remove.isError && <ErrorAlert error={remove.error} title="Could not delete the chat" />}
      <AlertDialogFooter>
        <AlertDialogCancel />
        <Button
          variant="destructive"
          loading={remove.isPending}
          onClick={() => remove.mutate(chat.id, { onSuccess: onDone })}
        >
          Delete
        </Button>
      </AlertDialogFooter>
    </>
  )
}
