/**
 * The diagnosis host's feedback (`model/tests/use-diagnosis-host.ts`): the saved-fix confirmation
 * with "Re-run this test", and a fix that could not be saved with "Reload the draft".
 */
import { focusDiagnosisConfirmation, note } from "@/features/check-run"
import { defined } from "@/shared/lib/defined"
import { Button } from "@/shared/ui/button"

import type { DiagnosisFeedback as Feedback } from "../../model/tests/use-diagnosis-host"

/** The saved-fix confirmation and the failed-fix alert, each shown while it has something to say. */
export function DiagnosisFeedback({ feedback }: { feedback: Feedback }) {
  const { saved, failure } = feedback

  return (
    <>
      {saved && (
        <output
          key={saved.key}
          ref={focusDiagnosisConfirmation}
          tabIndex={-1}
          className={note.success}
        >
          <span className="flex-1">{saved.message}</span>{" "}
          {saved.host && (
            <Button
              variant="outline"
              size="sm"
              disabled={!!saved.host.disabledReason}
              title={saved.host.disabledReason}
              onClick={() =>
                void defined(saved.host?.rerun, "savedHost.rerun")().catch(() => undefined)
              }
            >
              Re-run this test
            </Button>
          )}
        </output>
      )}
      {failure && (
        <div role="alert" className={note.danger}>
          <span className="flex-1">{failure.message}</span>
          <Button variant="outline" size="sm" onClick={failure.reload}>
            Reload the draft
          </Button>
        </div>
      )}
    </>
  )
}
