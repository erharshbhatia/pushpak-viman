/**
 * The editor environment's provider, given once by the node editor panel so every widget can
 * reach the environment (`model/editors/env.ts`) without prop chains, and the live checkers.
 */
import { useEffect, useMemo, useState, type ReactNode } from "react"

import type { Diagnostic, FieldCheck } from "@/shared/api/builder/dto"
import { useLatest } from "@/shared/hooks/use-latest"

import { EnvContext } from "../../model/editors/env"
import type { EditorEnv } from "../../model/editors/types"
import { usedValues } from "../../model/graph/used-values"
import { ValueSuggestions } from "../conditions/value-suggestions"

/** Gives the step editor's widgets the edited node's environment and used values. */
export function EditorEnvProvider({ env, children }: { env: EditorEnv; children: ReactNode }) {
  const suggestions = useMemo(() => usedValues(env.spec), [env.spec])

  return (
    <EnvContext.Provider value={env}>
      <ValueSuggestions.Provider value={suggestions}>{children}</ValueSuggestions.Provider>
    </EnvContext.Provider>
  )
}

/** Where a live check stands: idle, checking, its answer, or why it could not run. */
export type CheckState =
  | { status: "idle" }
  | { status: "checking" }
  | { status: "ok"; diagnostics: Diagnostic[] }
  | { status: "invalid"; diagnostics: Diagnostic[] }
  | { status: "unavailable"; message: string }

/** How long typing must pause before a live check runs. */
export const CHECK_DEBOUNCE_MS = 400

/**
 * Run `check` (debounced) whenever `key` changes; `null` means nothing to check. Only the
 * latest answer is kept, so a slow answer for old text never overwrites a newer one.
 */
export function useLiveCheck(key: string | null, check: () => Promise<FieldCheck>): CheckState {
  // The answer is stored with the key it was for; an answer for another key reads as pending.
  const [answer, setAnswer] = useState<{ key: string; state: CheckState } | null>(null)
  const latest = useLatest(check)

  useEffect(() => {
    if (key === null) return undefined

    let cancelled = false
    const timer = setTimeout(() => {
      latest.current().then(
        (found) => {
          if (cancelled) return undefined

          const state: CheckState = {
            status: found.valid ? "ok" : "invalid",
            diagnostics: found.diagnostics,
          }

          setAnswer({ key, state })

          return undefined
        },
        (error: unknown) => {
          if (cancelled) return

          setAnswer({
            key,
            state: {
              status: "unavailable",
              message: error instanceof Error ? error.message : String(error),
            },
          })
        },
      )
    }, CHECK_DEBOUNCE_MS)

    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [key, latest])

  if (key === null) return { status: "idle" }

  return answer?.key === key ? answer.state : { status: "checking" }
}
