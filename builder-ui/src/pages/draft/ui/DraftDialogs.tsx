/**
 * The draft editor's two questions: discard the draft, and leave
 * the editor with unsaved changes. Escape or a click outside keeps things as they are.
 */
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

/** "Discard this draft?": its edits are deleted; live versions stay. */
export function DiscardDialog({
  open,
  onClose,
  onDiscard,
}: {
  open: boolean
  onClose: () => void
  onDiscard: () => void
}) {
  return (
    <AlertDialog
      open={open}
      onOpenChange={(next) => {
        if (!next) onClose()
      }}
    >
      <AlertDialogContent data-testid="discard-confirm">
        <AlertDialogHeader>
          <AlertDialogTitle>Discard draft</AlertDialogTitle>
          <AlertDialogDescription>
            Discard this draft? Its edits are deleted; live versions are not touched.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel size="sm">Cancel</AlertDialogCancel>
          <Button variant="destructive" size="sm" onClick={onDiscard}>
            Discard
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

/** Leaving the editor with unsaved changes asks first; Stay is the safe answer. */
export function LeaveGuard({
  open,
  onStay,
  onLeave,
}: {
  open: boolean
  onStay: () => void
  onLeave: () => void
}) {
  return (
    <AlertDialog
      open={open}
      onOpenChange={(next) => {
        if (!next) onStay()
      }}
    >
      <AlertDialogContent data-testid="leave-guard">
        <AlertDialogHeader>
          <AlertDialogTitle>Unsaved changes</AlertDialogTitle>
          <AlertDialogDescription>
            This draft has unsaved changes. Leave without saving?
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <Button
            variant="outline"
            size="sm"
            className="border-danger-border text-danger-text hover:bg-danger-bg"
            onClick={onLeave}
          >
            Leave without saving
          </Button>
          <Button size="sm" onClick={onStay}>
            Stay
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
