/** The validation verdict in words. Pure. */
import { countWords } from "@/entities/flow"

interface ValidationVerdictInput {
  errors: number
  warnings: number
}

/**
 * The verdict in words: no environment, version or revision
 * ("Invalid for local as …@1 (revision 3)"), only how many things need fixing, counted the
 * way every group heading and the canvas badge count them.
 */
export function validationVerdict({ errors, warnings }: ValidationVerdictInput): string {
  if (errors === 0)
    return warnings === 0
      ? "✓ Ready: nothing to fix"
      : `✓ Ready · ${countWords({ errors, warnings })}`

  return `✗ ${countWords({ errors, warnings })}`
}
