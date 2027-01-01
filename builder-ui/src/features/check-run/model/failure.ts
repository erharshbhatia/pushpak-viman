/** One failure of a test, split into the entry, the check and its expected and actual values. */
import { defined } from "@/shared/lib/defined"

export interface Failure {
  entryIndex: number | null
  check: string | null
  expected: string | null
  actual: string | null
  raw: string
}

/** `script[1]: status: expected AWAITING_INPUT, got none` → its parts. */
export function parseFailure(raw: string): Failure {
  let rest = raw.trim()
  let entryIndex: number | null = null
  const at = /^script\[(\d+)\]:\s*/.exec(rest)

  if (at) {
    entryIndex = Number(at[1])
    rest = rest.slice(at[0].length)
  }

  const mismatch = /^([A-Za-z_][\w.]*): expected (.*), got (.*)$/s.exec(rest)

  if (mismatch)
    return {
      entryIndex,
      check: defined(mismatch[1], "mismatch[1]"),
      expected: defined(mismatch[2], "mismatch[2]"),
      actual: defined(mismatch[3], "mismatch[3]"),
      raw,
    }

  return { entryIndex, check: null, expected: null, actual: rest, raw }
}
