/** The draft editor's "Test chat" button, which saves a dirty working copy first. */
import { useEffect, useRef } from "react"
import { useNavigate } from "react-router-dom"

import { previewChatPath } from "@/shared/config/routes"
import { Button } from "@/shared/ui/button"

/**
 * The draft editor's chat action: the saved revision is what a preview runs, so a dirty working
 * copy is saved first ("Save and open test chat"); a refused save stays in the editor.
 */
export function DraftChatButton({
  graphId,
  revision,
  dirty,
  busy,
  hasUnsavedChanges,
  save,
  className,
}: {
  graphId: string
  /** The saved revision the editor shows now. */
  revision: number
  dirty: boolean
  busy: boolean
  /** Read at click time: the canvas may hand over edits (an auto-layout) after the last render. */
  hasUnsavedChanges: () => boolean
  save: () => Promise<boolean>
  /** Extra classes from the caller (the console draft editor's header). */
  className?: string
}) {
  const navigate = useNavigate()
  const to = previewChatPath({ kind: "draft", graphId })
  // After a save, leave only once the editor holds the new revision: its leave guard compares
  // against the saved copy, which it adopts in the commit after the save answers.
  const leaveAfter = useRef<number | null>(null)

  useEffect(() => {
    if (leaveAfter.current === null || revision <= leaveAfter.current) return undefined

    leaveAfter.current = null
    const timer = window.setTimeout(() => void navigate(to), 0)

    return () => window.clearTimeout(timer)
  }, [revision, navigate, to])
  const go = async () => {
    if (!hasUnsavedChanges()) {
      void navigate(to)

      return
    }

    leaveAfter.current = revision
    const saved = await save()

    if (!saved) leaveAfter.current = null
  }

  return (
    <Button
      variant="outline"
      size="sm"
      className={className}
      data-testid="draft-chat"
      disabled={busy}
      title={
        dirty
          ? "A test chat runs your saved changes: this saves them first, then opens the test chat"
          : "Chat with your saved changes as a test customer, on test systems"
      }
      onClick={() => void go()}
    >
      {dirty ? "Save and open test chat" : "Test chat"}
    </Button>
  )
}
