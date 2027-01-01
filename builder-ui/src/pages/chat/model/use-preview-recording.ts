/**
 * What the author does in a running test chat, as the customer or the world (`recording.ts`):
 * kept per preview so "Replay this chat on the new version" and "Save as test" can re-send it.
 */
import { useCallback, useState } from "react"

import {
  buttonIdOf,
  loadRecording,
  recordedStartOf,
  saveRecording,
  withAction,
  type RecordedAction,
  type Recording,
} from "@/entities/scenario"
import type { PreviewCreate } from "@/shared/api/builder/dto"

import type { TurnInput } from "../api/transport"

/** A recording with nothing done yet: the start this chat was opened with, else the defaults. */
function freshRecording(request: PreviewCreate | undefined): Recording {
  return {
    start: request
      ? recordedStartOf(request)
      : { channel: "web", fixture: null, userKey: null, intent: null },
    actions: [],
  }
}

interface UsePreviewRecordingInput {
  previewId: string
  request: PreviewCreate | undefined
  canRecord: boolean
}

/** A running test chat's recording, with the handlers that add to it (nothing when it cannot record). */
export function usePreviewRecording({ previewId, request, canRecord }: UsePreviewRecordingInput) {
  const [recording, setRecording] = useState<Recording>(
    () => loadRecording(previewId) ?? freshRecording(request),
  )
  const record = useCallback(
    (action: RecordedAction) => {
      if (!canRecord) return

      setRecording((before) => {
        const next = withAction(before, action)

        saveRecording(previewId, next)

        return next
      })
    },
    [previewId, canRecord],
  )
  const onSent = useCallback(
    (input: TurnInput, shown: string) =>
      record(
        input.button !== undefined
          ? { kind: "taps", button: buttonIdOf(input.button), label: shown }
          : { kind: "says", text: input.text },
      ),
    [record],
  )
  const onNewConversation = useCallback(() => {
    if (!canRecord) return

    setRecording((before) => {
      const next = { start: { ...before.start, intent: null }, actions: [] }

      saveRecording(previewId, next)

      return next
    })
  }, [previewId, canRecord])

  return { recording, record, onSent, onNewConversation }
}
