/**
 * What is wrong with a message, in plain words and with a fix where there is one: a detail nothing
 * saves yet is offered "Remember ‹name›" on the spot
 * (it is declared, so the message can be written; a step can save into it later) instead of
 * "not declared (Settings → Context)". No rule codes.
 */

import { pathName, undeclaredPaths, plainDiagnostic } from "@/entities/flow"
import type { Diagnostic } from "@/shared/api/builder/dto"
import { Button } from "@/shared/ui/button"

import { useEditorEnv } from "../../../model/editors/env"
import * as look from "../../../model/editors/look"

const UNDECLARED = /reads undeclared ctx\.|is not declared/

/** A message's findings in plain words, with a way to remember a missing detail. */
export function MessageProblems({
  text,
  locals,
  diagnostics,
  testId,
  onRemember,
}: {
  text: string
  locals: readonly string[]
  diagnostics: readonly Diagnostic[]
  testId: string
  onRemember: (slot: string) => void
}) {
  const env = useEditorEnv()
  const missing = undeclaredPaths(text, env.spec).filter(
    (path) => path.startsWith("ctx.") && !locals.includes(path.split(".")[0] ?? ""),
  )
  const others = diagnostics.filter((d) => !(missing.length > 0 && UNDECLARED.test(d.message)))
  // Never point at a settings section the author cannot find.
  const sentences = [
    ...new Set(
      others.map((d) =>
        plainDiagnostic({ d })
          .sentence.replace(
            /, which is not declared \(Settings → Context\)/,
            ", which nothing saves yet",
          )
          .replace(
            / is not declared — add it under Settings → Context/,
            " is not saved anywhere yet",
          ),
      ),
    ),
  ]

  return (
    <div className={look.note.danger} data-testid={testId} data-check="invalid">
      {missing.map((path) => {
        const slot = path.slice("ctx.".length)
        const name = pathName({ path, spec: env.spec, types: env.catalog.types })

        return (
          <div key={path} className="message-fix" data-testid={`${testId}-missing`}>
            <span>This message uses “{name}”, which nothing saves yet.</span>
            <Button
              variant="outline"
              size="sm"
              data-testid={`${testId}-remember`}
              onClick={() => onRemember(slot)}
            >
              Remember “{name}”
            </Button>
          </div>
        )
      })}
      {sentences.map((sentence) => (
        <div key={sentence}>{sentence}</div>
      ))}
    </div>
  )
}
