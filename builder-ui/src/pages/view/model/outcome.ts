/** A test's result in the version's last run, as the Tests page marks it. Pure. */
import { lookup } from "@/shared/lib/guards"

export type Outcome = "passed" | "failed" | "error" | "not-run"

const BY_STATUS = {
  PASSED: "passed",
  FAILED: "failed",
  ERROR: "error",
} as const satisfies Record<string, Outcome>

/** `status` from the run's report, or undefined when the run did not include the test. */
export function outcomeOf(status: string | undefined): Outcome {
  if (status === undefined) return "not-run"

  return lookup(BY_STATUS, status) ?? "error"
}
